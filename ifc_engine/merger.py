"""Gộp base + layer thành working/export model (docs/architecture.md §6.4).

1. Mở base (không sửa file gốc), ghi ra ``output_path``.
2. Mỗi layer: ánh xạ ``IfcProject/IfcSite/IfcBuilding/IfcBuildingStorey`` theo GlobalId và context
   ``Model``/``Body`` sang thực thể của base; sao chép sâu phần tử, port, pset, quan hệ.
3. Dựng lại ``IfcRelReferencedInSpatialStructure`` tới ``IfcSpace`` của base từ ``Pset_MVP_Link``.
4. Kiểm tra: mọi GlobalId của base còn nguyên, không trùng GlobalId, mọi port được nối thuộc một
   phần tử (``IfcRelNests``).

Tham chiếu chéo layer (F028): thực thể có ``Description == EXTERNAL_REF`` là "cuống" của phần tử/port
đã gộp từ layer trước (cùng GlobalId) → ánh xạ sang thực thể đó, không sao chép; thiếu → ``MergeError``.
Màu (``IfcStyledItem``) trỏ ngược vào hình nên được sao chép sau phần tử, chỉ cho hình đã gộp.
Quan hệ sao chép thêm: ``IfcRelAggregates`` (trừ khung không gian), ``IfcRelAssignsToGroup``,
``IfcRelConnectsPorts``, ``IfcRelServicesBuildings``.
GlobalId tất định + thứ tự sao chép cố định → gộp lại cho cùng SHA-256.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.util.element

from contracts.artifacts import MergeReport
from ifc_engine.ids import deterministic_global_id
from ifc_engine.writers.common import EXTERNAL_REF

SPATIAL_SKELETON = ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey")
COPIED_RELATIONS = (
    "IfcRelNests",
    "IfcRelDefinesByProperties",
    "IfcRelContainedInSpatialStructure",
    "IfcRelAggregates",
    "IfcRelAssignsToGroup",
    "IfcRelConnectsPorts",
    "IfcRelServicesBuildings",
)


class MergeError(ValueError):
    code = "IFC_VALIDATION_FAILED"


def _context_map(base: Any, layer: Any) -> dict[int, Any]:
    """Context của layer → context tương ứng của base (tạo subcontext Body nếu base thiếu)."""
    base_model = next(
        c
        for c in base.by_type("IfcGeometricRepresentationContext")
        if not c.is_a("IfcGeometricRepresentationSubContext") and c.ContextType == "Model"
    )
    mapping: dict[int, Any] = {}
    for context in layer.by_type("IfcGeometricRepresentationContext"):
        if not context.is_a("IfcGeometricRepresentationSubContext"):
            mapping[context.id()] = base_model
            continue
        match = next(
            (
                c
                for c in base.by_type("IfcGeometricRepresentationSubContext")
                if c.ContextIdentifier == context.ContextIdentifier
                and c.TargetView == context.TargetView
            ),
            None,
        )
        if match is None:
            match = base.create_entity(
                "IfcGeometricRepresentationSubContext",
                ContextIdentifier=context.ContextIdentifier,
                ContextType=context.ContextType,
                ParentContext=base_model,
                TargetView=context.TargetView,
            )
        mapping[context.id()] = match
    return mapping


class _Copier:
    def __init__(self, base: Any, memo: dict[int, Any]):
        self.base, self.memo = base, memo

    def value(self, value: Any) -> Any:
        if isinstance(value, ifcopenshell.entity_instance):
            return self.copy(value)
        if isinstance(value, tuple):
            return tuple(self.value(v) for v in value)
        return value

    def copy(self, inst: Any) -> Any:
        key = inst.id()
        if key in self.memo:
            return self.memo[key]
        if key == 0:  # kiểu giá trị (IfcLabel, IfcReal...) không có id
            return self.base.create_entity(inst.is_a(), inst.wrappedValue)
        info = inst.get_info(recursive=False, include_identifier=False)
        kind = info.pop("type")
        created = self.base.create_entity(kind, **{k: self.value(v) for k, v in info.items()})
        self.memo[key] = created
        return created


def merge_layers(base_path: Path, layer_paths: list[Path], output_path: Path) -> MergeReport:
    base = ifcopenshell.open(str(base_path))
    base_ids = {e.GlobalId for e in base.by_type("IfcRoot")}
    first_system = max((e.id() for e in base), default=0) + 1
    counts: dict[str, int] = {}
    warnings: list[str] = []
    system_ids: list[str] = []
    for layer_path in layer_paths:
        layer = ifcopenshell.open(str(layer_path))
        memo: dict[int, Any] = {}
        for kind in SPATIAL_SKELETON:
            for element in layer.by_type(kind, include_subtypes=False):
                try:
                    memo[element.id()] = base.by_guid(element.GlobalId)
                except RuntimeError as error:
                    raise MergeError(
                        f"Khung {kind} {element.GlobalId} của layer không có trong base"
                    ) from error
        memo.update(_context_map(base, layer))
        for unit in layer.by_type("IfcUnitAssignment"):
            memo[unit.id()] = base.by_type("IfcProject")[0].UnitsInContext
        external: set[int] = set()
        for stub in layer.by_type("IfcRoot"):
            if getattr(stub, "Description", None) != EXTERNAL_REF:
                continue
            try:
                target = base.by_guid(stub.GlobalId)
            except RuntimeError as error:
                raise MergeError(
                    f"{stub.is_a()} {stub.GlobalId} tham chiếu chéo layer nhưng chưa có trong model "
                    "gộp (gộp thiếu layer hoặc sai thứ tự)"
                ) from error
            if stub.GlobalId in base_ids:
                raise MergeError(
                    f"Layer tham chiếu phần tử base {stub.GlobalId} như phần tử hệ thống"
                )
            memo[stub.id()] = target
            external.add(stub.id())
        copier = _Copier(base, memo)
        relations = sorted(
            (
                r
                for kind in COPIED_RELATIONS
                for r in layer.by_type(kind)
                if not (r.is_a("IfcRelAggregates") and r.RelatingObject.is_a() in SPATIAL_SKELETON)
            ),
            key=lambda r: r.GlobalId,
        )
        for relation in relations:
            copier.copy(relation)
        added = sorted(
            (e for e in layer.by_type("IfcElement") if e.id() not in external),
            key=lambda e: e.GlobalId,
        )
        for element in added:
            if element.GlobalId in base_ids:
                raise MergeError(f"GlobalId {element.GlobalId} của layer trùng phần tử base")
            merged = copier.copy(element)
            counts[merged.is_a()] = counts.get(merged.is_a(), 0) + 1
            system_ids.append(merged.GlobalId)
        for styled in sorted(layer.by_type("IfcStyledItem"), key=lambda s: s.id()):
            if styled.Item is not None and styled.Item.id() in memo:
                copier.copy(styled)
        # Quan hệ phòng: Pset_MVP_Link.SpaceGlobalId → IfcRelReferencedInSpatialStructure.
        by_space: dict[str, list[Any]] = {}
        for element in added:
            link = ifcopenshell.util.element.get_pset(element, "Pset_MVP_Link") or {}
            space_id = link.get("SpaceGlobalId")
            if space_id:
                by_space.setdefault(space_id, []).append(memo[element.id()])
        for space_id, elements in sorted(by_space.items()):
            try:
                space = base.by_guid(space_id)
            except RuntimeError:
                warnings.append(f"Phòng {space_id} trong Pset_MVP_Link không có trong base")
                continue
            base.create_entity(
                "IfcRelReferencedInSpatialStructure",
                GlobalId=deterministic_global_id(str(layer_path.name), space_id, "referenced"),
                RelatedElements=elements,
                RelatingStructure=space,
            )
    merged_ids = [e.GlobalId for e in base.by_type("IfcRoot")]
    if len(merged_ids) != len(set(merged_ids)):
        raise MergeError("Model gộp có GlobalId trùng")
    if base_ids - set(merged_ids):
        raise MergeError("Model gộp làm mất GlobalId của base")
    for connection in base.by_type("IfcRelConnectsPorts"):
        for port in (connection.RelatingPort, connection.RelatedPort):
            if not port.Nests:
                raise MergeError(f"Port {port.GlobalId} được nối nhưng không thuộc phần tử nào")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    base.write(str(output_path))
    digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
    return MergeReport(
        element_counts=dict(sorted(counts.items())),
        warnings=warnings,
        output_sha256=digest,
        first_system_step_id=first_system,
        system_global_ids=sorted(system_ids),
    )
