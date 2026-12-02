"""``design_apply`` (3.10) — system (docs/architecture.md §12.6). Không có trong toolset Agent.

Gọi từ ``Orchestrator.approve`` khi duyệt ``sizing`` (stage ``APPLYING``):

1. Sinh lại ``layer_panels`` với kích thước tủ thật (``PanelSelection.cabinet_dimensions_m``) và
   ``IfcProtectiveDevice`` cho mọi CB/RCCB/RCBO (aggregate vào tủ), ``Status="final"``.
2. Sinh ``layer_routing``: cáp, fitting, ống/máng (kích thước theo ``ContainmentSizing`` + catalog đã
   ghim), ``IfcDistributionCircuit``, quan hệ port.
3. Gộp base + ``layer_devices`` + hai layer mới, ``ifcopenshell.validate`` (lỗi ở phần tử hệ thống →
   ``IFC_VALIDATION_FAILED``), upload; trả danh sách file cho ``stage_mark_applied``.

Đường dẫn và ``file_id`` tất định theo (plan_id, version) của revision sizing, upload ``upsert=false``
+ so SHA-256 → chạy lại sau crash cho cùng kết quả (idempotent).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from contracts.common import ErrorCode, Stage, ToolResult
from contracts.panels import PanelPlanPayload
from contracts.placement import ApplyOutput, PlacementPayload
from contracts.playbook import PlaybookSnapshot
from contracts.routing import RoutingPayload
from contracts.sizing import SizingPayload
from database.errors import StoreConflict
from ifc_engine.layers import build_design_layers
from ifc_engine.merger import merge_layers
from ifc_engine.validator import validate_model
from ifc_engine.writers.routing import CarrierSection
from tools.phase1.placement_apply import _file_id, _store_file

log = logging.getLogger(__name__)


def _mm(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number / 1000 if number > 0 else None


def carrier_sections(
    sizing: SizingPayload, snapshot: PlaybookSnapshot
) -> dict[str, CarrierSection]:
    """Tiết diện ống/máng từ mục catalog đã chọn (``ong_luon_day``: ``outer/inner_diameter_mm``,
    ``mang_cap``: ``width_mm``, ``height_mm``). Thiếu số liệu → ``PLAYBOOK_MISSING_DATA``."""
    catalog = {(i.category, i.catalog_id): i for i in snapshot.catalog}
    sections: dict[str, CarrierSection] = {}
    missing: list[dict[str, str]] = []
    for s in sorted(sizing.containment_sizings, key=lambda s: s.containment_id):
        category = "conduit" if s.kind == "conduit" else "tray"
        item = catalog.get((category, s.catalog_id))
        specs = item.specs if item is not None else {}
        if s.kind == "conduit":
            outer, inner = _mm(specs.get("outer_diameter_mm")), _mm(specs.get("inner_diameter_mm"))
            width = height = outer
        else:
            width, height, inner = _mm(specs.get("width_mm")), _mm(specs.get("height_mm")), None
        if width is None or height is None:
            missing.append({"containment_id": s.containment_id, "catalog_id": s.catalog_id})
            continue
        sections[s.containment_id] = CarrierSection(
            kind=s.kind,
            width_m=width,
            height_m=height,
            inner_diameter_m=inner,
            catalog_id=s.catalog_id,
            size_label=s.size_label,
        )
    if missing:
        raise StoreConflict(
            ErrorCode.PLAYBOOK_MISSING_DATA,
            "Catalog ống/máng thiếu kích thước để dựng hình học layer_routing",
            {"items": missing, "table": "ong_luon_day/mang_cap"},
        )
    return sections


def design_apply(
    project_id: str,
    revision: Mapping[str, Any],
    *,
    client: Any,
    base_path: Path,
    devices_layer: Path,
    placement: PlacementPayload,
    panels: PanelPlanPayload,
    routing: RoutingPayload,
    snapshot: PlaybookSnapshot,
    workdir: Path,
) -> tuple[ToolResult[ApplyOutput], list[dict[str, Any]]]:
    """Trả (kết quả, danh sách file cho RPC ``stage_mark_applied``)."""
    plan_id, version = str(revision["plan_id"]), int(revision["version"])
    payload = SizingPayload.model_validate(revision["payload"])
    unlocated = sorted(p.name for p in panels.panels if p.location is None)
    if unlocated:
        raise StoreConflict(
            ErrorCode.PANEL_LOCATION_INVALID,
            "Tủ chưa có vị trí, không sinh được layer_panels",
            {"panels": unlocated},
        )
    unsized = sorted(
        {p.panel_id for p in panels.panels} - {s.panel_id for s in payload.panel_selections}
    )
    if unsized:
        raise StoreConflict(
            ErrorCode.CABINET_NOT_FOUND,
            "Tủ chưa có lựa chọn vỏ tủ trong bản sizing, không sinh được layer_panels cuối",
            {"panels": unsized},
        )
    carriers = carrier_sections(payload, snapshot)
    folder = workdir / f"sizing-{plan_id}-v{version}"
    panels_path, routing_path, result = build_design_layers(
        base_path=base_path,
        folder=folder,
        key=project_id,
        panels=panels,
        routing=routing,
        sizing=payload,
        placement=placement,
        carriers=carriers,
    )
    try:
        report = merge_layers(
            base_path, [devices_layer, panels_path, routing_path], folder / "working_model.ifc"
        )
    except ValueError as error:
        raise StoreConflict(ErrorCode.IFC_VALIDATION_FAILED, str(error), {}) from error
    validation = validate_model(
        folder / "working_model.ifc",
        first_system_step_id=report.first_system_step_id,
        system_global_ids=report.system_global_ids,
    )
    if not validation.valid:
        raise StoreConflict(
            ErrorCode.IFC_VALIDATION_FAILED,
            "Model gộp có lỗi ở phần tử hệ thống sinh",
            {"errors": [i.message for i in validation.system_errors[:20]]},
        )
    stored: list[tuple[str, bytes]] = []
    for kind, stage, path in (
        ("layer_panels", "panels", panels_path),
        ("layer_routing", "routing", routing_path),
    ):
        data = path.read_bytes()
        file_id = _store_file(
            client,
            project_id,
            _file_id(project_id, kind, plan_id, version),
            kind,
            f"{project_id}/layers/{stage}/sizing-{plan_id}-v{version}.ifc",
            data,
            f"{kind}.ifc",
        )
        stored.append((file_id, data))
    working_id = _store_file(
        client,
        project_id,
        _file_id(project_id, "working_model", plan_id, version),
        "working_model",
        f"{project_id}/working/sizing-{plan_id}-v{version}.ifc",
        (folder / "working_model.ifc").read_bytes(),
        "working_model.ifc",
    )
    issues = [*result.issues, *validation.base_warnings]
    log.info(
        "design applied",
        extra={
            "project_id": project_id,
            "stage": "sizing",
            "circuits": result.circuits,
            "port_connections": result.connections,
            "elements": sum(report.element_counts.values()),
            "base_warnings": len(validation.base_warnings),
        },
    )
    output = ApplyOutput(
        stage=Stage.SIZING,
        plan_id=plan_id,
        version=version,
        layer_file_id=stored[1][0],
        working_model_file_id=working_id,
        created=sum(report.element_counts.values()),
        updated=0,
        removed=0,
        issues=issues,
    )
    files = [
        {"kind": "ifc_layer", "file_id": file_id, "content_hash": hashlib.sha256(data).hexdigest()}
        for file_id, data in stored
    ]
    return ToolResult[ApplyOutput](status="ok", data=output, issues=issues), files
