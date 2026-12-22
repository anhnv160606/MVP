"""Draft đặt thiết bị trên ``design_revisions`` (docs/architecture.md §8.3, §8.4, §10.3).

``PlacementService`` bind một lượt chạy (project, ``SourceRefs`` đã ghim, model, snapshot playbook,
yêu cầu bảng hỏi) và cung cấp tool agent ``placement_validate``, ``placement_save_draft``,
``placement_get_draft``, ``placement_modify_draft``, ``calc_preliminary_load``; kỹ sư sửa qua
``modify(..., actor="engineer")`` (API). Lưu draft = **thay toàn bộ** payload: thiết bị có trong bản
trước mà thiếu ở bản mới là bị xóa (ghi trong ``RevisionDiff``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal

from pydantic import JsonValue

from contracts.common import (
    DraftOperation,
    EntityChange,
    EntityMeta,
    ErrorCode,
    GetDraftOutput,
    Issue,
    ModifyDraftOutput,
    Page,
    Point3,
    RevisionDiff,
    SaveDraftOutput,
    Severity,
    SourceRefs,
    Stage,
    ToolResult,
    ValidationReport,
    canonical_hash,
)
from contracts.placement import (
    DEVICE_IFC_CLASS,
    EDITABLE_DEVICE_FIELDS,
    EngineNote,
    Equipment,
    FurnitureItem,
    Orientation,
    PlacedDevice,
    PlacementPayload,
    PlacementProposal,
    PreliminaryLoadOutput,
    TerminalPointSpec,
)
from contracts.playbook import Luminaire, PlaybookSnapshot
from contracts.project import WallFace
from contracts.questionnaire import LoadRequirement
from database.errors import StoreConflict, VersionConflict
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from engines.devices.furniture import accepts
from engines.devices.names import LUMINAIRE_PROPERTY, NAME_BASE_PROPERTY, assign_names
from engines.devices.outlet_plan import polygon_distance
from engines.devices.supply_plan import match_supply_code
from engines.load.preliminary import preliminary_load
from engines.terminals.points import (
    TERMINAL_POINT_TYPE,
    TERMINAL_PROPERTY,
    agent_equipment,
    check_terminal_points,
    match_ifc_equipment,
    place_terminal_points,
    point_key,
    serves_of,
)
from engines.validation.placements import (
    CHECKED_RULES,
    GEOMETRY_TOL_M,
    SWITCH_PROPERTY,
    PlacementInputs,
    has_errors,
    validate_placements,
)
from ifc_engine.furniture import EQUIPMENT_CLASSES, read_furniture
from ifc_engine.ids import deterministic_global_id, deterministic_uuid
from ifc_engine.inventory import positioned_elements
from ifc_engine.reader import BuildingReader

log = logging.getLogger(__name__)

Actor = Literal["agent", "engineer", "system"]
# F046, M13: Agent không đặt/sửa ổ cắm, đầu chờ và máy (engine đặt, kỹ sư bổ sung trên mặt bằng).
NO_AGENT_DEVICES = (
    "Ổ cắm, đầu chờ và thiết bị điện do engine và kỹ sư đặt; Agent không thêm/sửa/xóa"
)
NEAREST_ROOM = "BO_TRI_GAN_PHONG_TOI_DA_M"
MIN_VOID_AREA = "THONG_TANG_DIEN_TICH_TOI_THIEU_M2"
INDOOR_SHARE = "DIEU_HOA_TY_LE_CS_DAN_LANH_PCT"


def requires_supply(device_type: str, terminal_class_id: str | None) -> bool:
    """Công tắc không cấp điện; ``appliance`` có lớp đầu cuối được cấp qua điểm chờ (F039) nên tải
    nằm ở điểm chờ, không ở thiết bị."""
    if device_type == "switch":
        return False
    return not (device_type == "appliance" and terminal_class_id is not None)


SCHEMA_VERSION = 2
_ENGINEER_ID = re.compile(r":K\d+$")  # id thiết bị kỹ sư thêm trên giao diện


class LockConflict(StoreConflict):
    """Agent sửa/xóa trường kỹ sư đã khóa (``LOCK_CONFLICT``, §5.2)."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(ErrorCode.LOCK_CONFLICT, message, details)


def device_id_for(project_id: str, proposed_id: str) -> str:
    """``device_id`` tất định theo ``proposed_id`` → ổn định giữa các lần lưu."""
    return str(deterministic_uuid(project_id, "devices", proposed_id))


def _comparable(device: PlacedDevice) -> dict[str, Any]:
    return device.model_dump(mode="json", exclude={"meta"})


def _changed_fields(old: PlacedDevice, new: PlacedDevice) -> list[str]:
    a, b = _comparable(old), _comparable(new)
    return sorted(key for key in a if a[key] != b[key])


def _path_value(data: Mapping[str, Any], path: str) -> Any:
    value: Any = data
    for part in path.split("."):
        value = value.get(part) if isinstance(value, Mapping) else None
    return value


def _overlaps(locked: str, path: str) -> bool:
    return locked == path or locked.startswith(path + ".") or path.startswith(locked + ".")


def footprint_distance(geometry: Any, x: float, y: float) -> float:
    """Khoảng cách mặt bằng từ điểm tới phòng (0 nếu nằm trong)."""
    return polygon_distance(x, y, [(p.x, p.y) for p in geometry.footprint])


def _synced_gangs(gangs: Any, controls: Sequence[str]) -> list[JsonValue]:
    """Nút công tắc khớp danh sách điều khiển: bỏ thiết bị đã gỡ, thiết bị thêm mới vào một nút riêng."""
    result: list[JsonValue] = []
    seen: set[str] = set()
    for gang in gangs if isinstance(gangs, list) else []:
        if not isinstance(gang, dict) or not isinstance(gang.get("controls"), list):
            continue
        kept = [c for c in gang["controls"] if c in controls and c not in seen]
        seen |= set(kept)
        if kept:
            result.append({**gang, "controls": kept})
    added: list[JsonValue] = [c for c in controls if c not in seen]
    if added:
        result.append({"name": f"Nút {len(result) + 1}", "controls": added})
    return result


class PlacementService:
    def __init__(
        self,
        project_id: str,
        *,
        reader: BuildingReader,
        snapshot: PlaybookSnapshot,
        revisions: RevisionStore,
        source_refs: SourceRefs,
        requirements: Sequence[LoadRequirement] = (),
        answers: Mapping[tuple[str, str | None], JsonValue] | None = None,
        unallocated: Sequence[LoadRequirement] = (),
    ):
        self.project_id = project_id
        self.reader = reader
        self.snapshot = snapshot
        self.revisions = revisions
        self.refs = source_refs
        self.requirements = list(requirements)
        self.unallocated = list(unallocated)  # yêu cầu cấp công trình chưa gắn phòng (M13)
        # Phiếu khảo sát: (mã câu hỏi, space_id | None) → trả lời (kiểu điều hòa, quạt hút…, F051)
        self.answers = dict(answers or {})
        # F051: lớp đầu cuối engine đặt (điều hòa, bình nóng lạnh, quạt hút); rỗng với snapshot cũ
        self.engine_classes = {r.terminal_class_id for r in snapshot.appliance_rules}
        self._spaces = {s.space_id: s for s in reader.spaces()}
        self._geometry: dict[str, Any] = {}
        self._openings: dict[str, Any] = {}
        self._ceiling: dict[str, set[str]] = {}
        self._ifc_equipment: list[Equipment] | None = None
        self._furniture: list[FurnitureItem] | None = None
        self._supply_items: list[FurnitureItem] | None = None
        self.outdoor_classes = {
            r.terminal_class_id for r in snapshot.appliance_rules if r.kind == "dan_nong"
        }

    def classes_of(self, kind: str) -> set[str]:
        """Lớp đầu cuối của một nhóm thiết bị engine đặt (``dieu_hoa``, ``quat_hut``…)."""
        return {r.terminal_class_id for r in self.snapshot.appliance_rules if r.kind == kind}

    def answer(self, question_id: str, space_id: str | None = None) -> JsonValue:
        """Câu trả lời phiếu khảo sát của phòng, không có thì của cả nhà."""
        value = self.answers.get((question_id, space_id))
        return self.answers.get((question_id, None)) if value is None else value

    def parameter(self, code: str) -> float | None:
        found = self.snapshot.parameters.get(code)
        return None if found is None or found.value_num is None else float(found.value_num)

    def is_engine_device(self, device: PlacedDevice | PlacementProposal) -> bool:
        """Ổ cắm, đầu chờ, máy do engine đặt (F046, F051, M13): Agent không thêm/sửa/xóa."""
        if device.device_type == "outlet":
            return True
        if self.snapshot.supply_rules:
            return device.device_type in ("appliance", "junction_box")
        return device.device_type == "appliance" and device.terminal_class_id in self.engine_classes

    @staticmethod
    def engineer_owned(device: PlacedDevice) -> bool:
        """Thiết bị kỹ sư đã thêm, sửa hoặc khóa: lượt chạy engine giữ nguyên."""
        return device.meta.origin == "engineer" or bool(device.meta.locked_fields)

    # --- ngữ cảnh hình học ---------------------------------------------------------------

    def space(self, space_id: str) -> Any:
        space = self._spaces.get(space_id)
        if space is None:
            raise ValueError(f"space_id không phải IfcSpace của model: {space_id}")
        return space

    def spaces(self) -> list[Any]:
        return list(self._spaces.values())

    def storey_walls(self, space_id: str) -> list[WallFace]:
        """Mọi tường cắt qua cao độ sàn phòng (kể cả vách nằm trong phòng, tường không thuộc phòng nào)."""
        level = self.geometry(space_id).floor_z_m + GEOMETRY_TOL_M
        return [
            WallFace(
                wall_id=wall.GlobalId,
                start=Point3(x=start[0], y=start[1], z=z_min),
                end=Point3(x=end[0], y=end[1], z=z_min),
                thickness_m=thickness,
                height_m=z_max - z_min,
                is_external=None,
                openings=[],
            )
            for wall, start, end, thickness, z_min, z_max, _storey in self.reader.walls()
            if z_min <= level < z_max
        ]

    def ceiling_hosts(self, space_id: str) -> list[str]:
        self.geometry(space_id)
        return sorted(self._ceiling.get(space_id, set()))

    def openings(self, space_id: str) -> list[Any]:
        """Cửa của phòng, đọc khi cần: dựng hình cửa là phần chậm nhất với IFC lớn (F047)."""
        if space_id not in self._openings:
            self._openings[space_id] = self.reader.openings(space_id)
        return list(self._openings[space_id])

    def geometry(self, space_id: str) -> Any:
        if space_id not in self._geometry:
            # Playbook cũ chưa có ngưỡng → mọi lỗ sàn đều là thông tầng (chỉ bỏ khe hẹp khi đọc IFC).
            self._geometry[space_id] = self.reader.space_geometry(
                space_id, self.parameter(MIN_VOID_AREA) or 0.0
            )
            self._ceiling[space_id] = set(self.reader.ceiling_host_ids(space_id))
        return self._geometry[space_id]

    def inputs(
        self,
        devices: Iterable[PlacedDevice],
        rules: Mapping[str, JsonValue],
        unplaced: Mapping[str, str] | None = None,
    ) -> PlacementInputs:
        spaces = {d.space_id for d in devices if d.space_id in self._spaces}
        spaces |= {r.space_id for r in self.requirements if r.space_id in self._spaces}
        for space_id in sorted(s for s in spaces if s):
            self.geometry(space_id)
            self.openings(space_id)
        return PlacementInputs(
            geometries=self._geometry,
            openings=self._openings,
            ceiling_hosts=self._ceiling,
            space_types={k: v.space_type for k, v in self._spaces.items()},
            mounting_rules=self.snapshot.mounting_rules,
            requirements=self.requirements,
            rules=rules,
            outlet_rules=self.snapshot.outlet_rules,
            outlet_room_rules=self.snapshot.outlet_room_rules,
            appliance_rules=self.snapshot.appliance_rules,
            supply_rules=self.snapshot.supply_rules,
            external_ids=frozenset(e.equipment_id for e in self.ifc_equipment()),
            unplaced=unplaced or {},
        )

    # --- điểm chờ (F039) ---------------------------------------------------------------

    def ifc_equipment(self) -> list[Equipment]:
        """Thiết bị trong IFC kiến trúc cần điểm chờ (đọc một lần cho lượt chạy)."""
        if self._ifc_equipment is None:
            elements = []
            for element, position in positioned_elements(self.reader, self.spaces()):
                if element.space_id is None and position is not None:
                    near = self.nearest_space(position.x, position.y, element.storey_id)
                    element = element.model_copy(update={"space_id": near})
                elements.append((element, position))
            self._ifc_equipment = self._with_requirements(
                e
                for e in match_ifc_equipment(
                    elements,
                    self.snapshot.object_rules,
                    self.snapshot.mounting_rules,
                    self.outdoor_classes,
                )
                if e.space_id in self._spaces
            )
        return self._ifc_equipment

    def nearest_space(self, x: float, y: float, storey_id: str | None) -> str | None:
        """Phòng cùng tầng gần điểm nhất trong ``BO_TRI_GAN_PHONG_TOI_DA_M`` (M13): thiết bị IFC nằm ngoài
        mọi phòng (máy giặt ngoài hiên, dàn nóng trên mái) vẫn được cấp điện. Playbook cũ → None."""
        limit = self.parameter(NEAREST_ROOM)
        if limit is None or storey_id is None:
            return None
        best: tuple[float, str] | None = None
        for space in self.spaces():
            if space.storey_id != storey_id:
                continue
            try:
                distance = footprint_distance(self.geometry(space.space_id), x, y)
            except ValueError:
                continue  # phòng không có hình học
            key = (round(distance, 3), space.space_id)
            if distance <= limit and (best is None or key < best):
                best = key
        return best[1] if best else None

    def terminal_equipment(self) -> list[Equipment]:
        """Thiết bị IFC có điểm chờ tự sinh. Từ M13 chỉ còn máy engine đặt theo khối (điều hòa, bình, quạt,
        đèn sưởi, dàn nóng); thiết bị khác do ``thiet_bi_cap_dien`` cấp điện."""
        if not self.snapshot.supply_rules:
            return self.ifc_equipment()
        return [e for e in self.ifc_equipment() if e.terminal_class_id in self.engine_classes]

    def supply_items(self) -> list[FurnitureItem]:
        """Thiết bị điện có sẵn trong IFC khớp ``thiet_bi_cap_dien`` và nội thất ngoài phòng có thể làm mốc
        (téc nước), đã gán phòng gần nhất (M13)."""
        if self._supply_items is None:
            rules = self.snapshot.supply_rules

            def accept(_cls: str, *texts: str | None) -> bool:
                return match_supply_code(texts, rules) is not None

            found = (
                read_furniture(self.reader, self.spaces(), accept, EQUIPMENT_CLASSES)
                if rules
                else []
            )
            self._supply_items = [self._located(i) for i in found]
        return self._supply_items

    def supply_furniture(self, space_id: str) -> list[FurnitureItem]:
        """Nội thất của phòng, kể cả nội thất ngoài phòng gần nó nhất."""
        return [i for i in map(self._located, self.furniture()) if i.space_id == space_id]

    def _located(self, item: FurnitureItem) -> FurnitureItem:
        if item.space_id is not None or not item.outline:
            return item
        x = sum(p.x for p in item.outline) / len(item.outline)
        y = sum(p.y for p in item.outline) / len(item.outline)
        return item.model_copy(update={"space_id": self.nearest_space(x, y, item.storey_id)})

    def requirement_units(self, space_id: str, terminal_class_id: str) -> list[str]:
        """Mỗi máy cần cấp điện của phòng theo bảng hỏi là một phần tử (requirement_id lặp ``count`` lần)."""
        load = next(
            (
                t.load_class_id
                for t in self.snapshot.terminal_classes
                if t.terminal_class_id == terminal_class_id
            ),
            None,
        )
        return [
            r.requirement_id
            for r in self.requirements
            if load is not None and r.space_id == space_id and r.load_class_id == load
            for _ in range(r.count)
        ]

    def _with_requirements(self, equipment: Iterable[Equipment]) -> list[Equipment]:
        """F051: điều hòa/bình/quạt có sẵn trong IFC đáp ứng yêu cầu bảng hỏi của phòng (engine chỉ đặt
        phần còn thiếu; điểm chờ lấy công suất từ yêu cầu)."""
        used: dict[tuple[str, str], int] = {}
        result = []
        for item in equipment:
            if item.terminal_class_id in self.engine_classes - self.outdoor_classes:
                key = (item.space_id, item.terminal_class_id)
                index = used.get(key, 0)
                units = self.requirement_units(*key)
                if index < len(units):
                    item = item.model_copy(update={"requirement_id": units[index]})
                    used[key] = index + 1
            result.append(item)
        return result

    def furniture(self) -> list[FurnitureItem]:
        """Nội thất IFC khớp ``nhan_dien_noi_that`` (F045), đọc một lần cho lượt chạy; snapshot
        không có quy tắc nội thất → rỗng (không đọc lưới)."""
        if self._furniture is None:
            rules = self.snapshot.furniture_rules
            self._furniture = (
                read_furniture(self.reader, self.spaces(), accepts(rules)) if rules else []
            )
        return self._furniture

    def terminal_specs(
        self, devices: Sequence[PlacedDevice]
    ) -> tuple[list[Equipment], list[TerminalPointSpec], list[Issue]]:
        """Thiết bị cần điểm chờ (IFC + appliance trong ``devices``) và điểm chờ engine sinh."""
        agent, issues = agent_equipment(
            [d for d in devices if d.device_type != TERMINAL_POINT_TYPE]
        )
        equipment = [*self.terminal_equipment(), *agent]
        for space_id in sorted({e.space_id for e in equipment}):
            self.geometry(space_id)
        specs, more = place_terminal_points(
            equipment,
            self._geometry,
            {k: v.space_type for k, v in self._spaces.items()},
            self.snapshot.mounting_rules,
            self.snapshot.terminal_classes,
            self._ceiling,
        )
        return equipment, specs, issues + more

    def with_terminal_points(
        self,
        devices: Sequence[PlacedDevice],
        previous: Sequence[PlacedDevice],
        version: int,
        removed_ids: Iterable[str] = (),
        links: Mapping[str, Sequence[str]] | None = None,
    ) -> list[PlacedDevice]:
        """Thay mọi điểm chờ sinh tự động bằng bộ mới (tất định, id ổn định theo thiết bị phục vụ).
        Điểm chờ có trường kỹ sư đã khóa được giữ nguyên; điểm chờ kỹ sư đã xóa không sinh lại.
        ``links``: liên kết dàn nóng ↔ dàn lạnh vừa tính; None → giữ liên kết giữa các máy IFC cũ."""
        removed = set(removed_ids)
        base = [d for d in devices if not (d.device_type == TERMINAL_POINT_TYPE and serves_of(d))]
        equipment, specs, _issues = self.terminal_specs(base)
        old = {d.device_id: d for d in previous}
        current = {d.device_id: d for d in devices}
        linked = self._machine_links(equipment, base, [*previous, *devices], links)
        power = self._split_power(specs, linked, removed)
        points = self._orphan_points([*previous, *devices], equipment, removed)
        for spec in specs:
            if spec.key in removed:
                continue
            device_id = device_id_for(self.project_id, spec.key)
            kept = current.get(device_id) or old.get(device_id)
            if kept is not None and kept.meta.locked_fields:
                points.append(kept)
                continue
            proposal = PlacementProposal(
                proposed_id=spec.key,
                device_type=TERMINAL_POINT_TYPE,
                space_id=spec.space_id,
                host_id=spec.host_id,
                position=spec.position,
                orientation=Orientation(yaw_deg=spec.yaw_deg),
                load_class_id=spec.load_class_id,
                terminal_class_id=spec.terminal_class_id,
                requirement_id=spec.requirement_id,
                rule_ids=spec.rule_ids,
                properties={
                    TERMINAL_PROPERTY: {
                        "serves": spec.serves,
                        "source": spec.source,
                        **({"rule": spec.placement_rule_id} if spec.placement_rule_id else {}),
                        **({"outside": True} if spec.outside else {}),
                    }
                },
            )
            points.append(
                self.build_device(
                    proposal,
                    old.get(device_id),
                    version,
                    "rule",  # type: ignore[arg-type]
                    linked=linked.get(spec.serves, ()),
                    p_w=power.get(spec.serves),
                )
            )
        return self.with_names([*base, *points])

    def _machine_links(
        self,
        equipment: Sequence[Equipment],
        base: Sequence[PlacedDevice],
        known: Sequence[PlacedDevice],
        links: Mapping[str, Sequence[str]] | None,
    ) -> dict[str, list[str]]:
        """Máy (device_id hoặc GlobalId) → các máy liên kết. Cặp hai máy cùng có trong IFC không có thiết
        bị nào để ghi nên được giữ ở điểm chờ của chúng."""
        in_ifc = {e.equipment_id for e in equipment if e.source == "ifc"}
        result: dict[str, set[str]] = {e.equipment_id: set(e.linked_ids) for e in equipment}
        for device in base:
            for other in device.linked_device_ids:
                if other in in_ifc:
                    result[other].add(device.device_id)
        if links is None:
            for point in known:
                served = serves_of(point)
                if served in in_ifc:
                    result[served] |= in_ifc & set(point.linked_device_ids)
        else:
            for one in in_ifc:
                result[one] |= in_ifc & set(links.get(one, ()))
        return {k: sorted(i for i in v if i in result) for k, v in result.items() if v}

    def _split_power(
        self,
        specs: Sequence[TerminalPointSpec],
        linked: Mapping[str, Sequence[str]],
        removed: set[str],
    ) -> dict[str, float]:
        """Công suất bộ điều hòa (bảng hỏi khai theo dàn lạnh) chia cho điểm chờ dàn lạnh và dàn nóng. Dàn
        lạnh chưa có dàn nóng giữ toàn bộ công suất."""
        share = self.parameter(INDOOR_SHARE)
        if share is None:
            return {}
        by_machine = {s.serves: s for s in specs if s.key not in removed}
        result: dict[str, float] = {}
        for spec in by_machine.values():
            if spec.terminal_class_id not in self.outdoor_classes:
                continue
            total: float | None = 0.0
            for unit in linked.get(spec.serves, ()):
                indoor = by_machine.get(unit)
                requirement = self._requirement(indoor.requirement_id) if indoor else None
                if requirement is None or requirement.p_w is None:
                    total = None
                    continue
                result[unit] = round(requirement.p_w * share / 100, 1)
                if total is not None:
                    total += requirement.p_w * (1 - share / 100)
            if total:
                result[spec.serves] = round(total, 1)
        return result

    def _orphan_points(
        self, known: Sequence[PlacedDevice], equipment: Sequence[Equipment], removed: set[str]
    ) -> list[PlacedDevice]:
        """Điểm chờ kỹ sư đã khóa của máy IFC mà từ M13 engine thiết bị điện cấp: giữ lại."""
        served = {e.equipment_id for e in equipment}
        machines = {e.equipment_id for e in self.ifc_equipment()} - served
        return list(
            {
                d.device_id: d
                for d in known
                if d.meta.locked_fields
                and d.proposed_id not in removed
                and serves_of(d) in machines
            }.values()
        )

    def with_names(self, devices: Sequence[PlacedDevice]) -> list[PlacedDevice]:
        """Gán tên thiết bị tất định từ playbook (F042, ``engines/devices/names.py``)."""
        snapshot = self.snapshot
        return assign_names(
            devices,
            luminaires={x.luminaire_id: x.name for x in snapshot.luminaires},
            terminals={t.terminal_class_id: t.name for t in snapshot.terminal_classes},
            loads={c.load_class_id: c.name for c in snapshot.load_classes},
            equipment_names={e.equipment_id: e.name for e in self.ifc_equipment() if e.name},
        )

    def validation(
        self, payload: PlacementPayload, rules: Mapping[str, JsonValue]
    ) -> ValidationReport:
        issues = validate_placements(
            payload.devices, self.inputs(payload.devices, rules, payload.unplaced)
        )
        equipment, _specs, generation = self.terminal_specs(payload.devices)
        issues += generation
        issues += check_terminal_points(
            payload.devices, [e.equipment_id for e in equipment], payload.removed_ids
        )
        issues += [
            Issue(
                code=note.code,
                severity=Severity.WARNING,
                message=note.message,
                entity_type="space" if note.space_id else None,
                entity_id=note.entity_id or note.space_id,
                data={"check": "engine", "engine": note.engine, "space_id": note.space_id},
            )
            for note in payload.engine_notes
        ]
        issues += self._indoor_without_outdoor(payload.devices)
        return ValidationReport(
            valid=not has_errors(issues),
            validated_payload_hash=canonical_hash(payload),
            issues=issues,
            checked_rules=CHECKED_RULES,
        )

    def _indoor_without_outdoor(self, devices: Sequence[PlacedDevice]) -> list[Issue]:
        """V5: dàn lạnh kỹ sư thêm mà chưa liên kết dàn nóng nào. Engine chỉ đặt dàn nóng khi chạy
        lại bước thiết bị, nên nhắc kỹ sư (dàn lạnh của engine thiếu dàn nóng đã có ghi chú engine)."""
        if not self.outdoor_classes:
            return []
        indoor_classes = self.classes_of("dieu_hoa")
        linked_back = {
            i
            for d in devices
            if d.terminal_class_id in self.outdoor_classes
            for i in d.linked_device_ids
        }
        return [
            Issue(
                code=ErrorCode.OUTDOOR_UNIT_MISSING,
                severity=Severity.WARNING,
                message=(
                    f"{d.name or d.device_id}: điều hòa chưa có dàn nóng. Chạy lại bước thiết bị để "
                    "engine đặt dàn nóng theo bảng hỏi (thiết bị kỹ sư thêm được giữ), hoặc liên kết "
                    "dàn nóng có sẵn trong form."
                ),
                entity_type="device",
                entity_id=d.device_id,
                data={"check": "outdoor_unit", "space_id": d.space_id},
            )
            for d in devices
            if d.device_type == "appliance"
            and d.terminal_class_id in indoor_classes
            and not serves_of(d)
            and self.engineer_owned(d)
            and not d.linked_device_ids
            and d.device_id not in linked_back
        ]

    # --- dựng thiết bị ------------------------------------------------------------------

    def _requirement(self, requirement_id: str | None) -> LoadRequirement | None:
        if requirement_id is None:
            return None
        return next((r for r in self.requirements if r.requirement_id == requirement_id), None)

    def build_device(
        self,
        proposal: PlacementProposal,
        previous: PlacedDevice | None,
        version: int,
        origin: Actor,
        *,
        linked: Sequence[str] = (),
        p_w: float | None = None,
    ) -> PlacedDevice:
        """``p_w``: công suất thay cho yêu cầu bảng hỏi (bộ điều hòa chia cho dàn lạnh, dàn nóng)."""
        space = self._spaces.get(proposal.space_id)
        if space is None:
            raise ValueError(f"space_id không phải IfcSpace của model: {proposal.space_id}")
        geometry = self.geometry(proposal.space_id)
        requirement = self._requirement(proposal.requirement_id)
        luminaire = self._luminaire(proposal)
        load_class_id = proposal.load_class_id
        if load_class_id is None and requirement is not None and proposal.device_type != "switch":
            load_class_id = requirement.load_class_id
        if load_class_id is None and luminaire is not None:
            # F041: đèn lấy lớp tải từ lớp đầu cuối của nó (lop_dau_cuoi.lop_phu_tai_ma)
            load_class_id = next(
                (
                    t.load_class_id
                    for t in self.snapshot.terminal_classes
                    if t.terminal_class_id == proposal.terminal_class_id
                ),
                None,
            )
        if p_w is None:
            p_w = requirement.p_w if requirement else (luminaire.power_w if luminaire else None)
        load = next(
            (c for c in self.snapshot.load_classes if c.load_class_id == load_class_id), None
        )
        device_id = device_id_for(self.project_id, proposal.proposed_id)
        controls = [device_id_for(self.project_id, p) for p in proposal.controls]
        phases = requirement.phases if requirement else (load.phases if load and load.phases else 1)
        device = PlacedDevice(
            device_id=device_id,
            proposed_id=proposal.proposed_id,
            ifc_global_id=deterministic_global_id(self.project_id, "devices", device_id, "element"),
            device_type=proposal.device_type,
            ifc_class=DEVICE_IFC_CLASS[proposal.device_type],
            space_id=space.space_id,
            storey_id=space.storey_id,
            host_id=proposal.host_id,
            position_m=proposal.position,
            orientation=proposal.orientation or Orientation(),
            mounting_height_m=proposal.position.z - geometry.floor_z_m,
            requirement_id=proposal.requirement_id,
            load_class_id=load_class_id,
            terminal_class_id=proposal.terminal_class_id,
            p_w=p_w,
            power_factor=(requirement.power_factor if requirement else None)
            or (load.power_factor if load else None),
            phases_required=phases,
            requires_supply=requires_supply(proposal.device_type, proposal.terminal_class_id),
            controls_device_ids=controls,
            linked_device_ids=list(linked),
            dedicated_circuit=(requirement.dedicated_circuit if requirement else None)
            or proposal.dedicated_circuit,
            rule_ids=proposal.rule_ids,
            properties=(
                {**proposal.properties, NAME_BASE_PROPERTY: proposal.name}
                if proposal.name
                else proposal.properties
            ),
            meta=EntityMeta(
                origin=origin,
                inputs_fingerprint=self._fingerprint(space.space_id, requirement),
                updated_in_version=version,
            ),
        )
        return self._carry_meta(device, previous, version)

    def _luminaire(self, proposal: PlacementProposal) -> Luminaire | None:
        """Đèn catalog ghi trong ``properties.luminaire.id`` của đèn (F041); công suất lấy từ snapshot,
        không tin giá trị trong properties."""
        if proposal.device_type != "light":
            return None
        info = proposal.properties.get(LUMINAIRE_PROPERTY)
        luminaire_id = info.get("id") if isinstance(info, dict) else None
        return next((x for x in self.snapshot.luminaires if x.luminaire_id == luminaire_id), None)

    def _fingerprint(self, space_id: str, requirement: LoadRequirement | None) -> str:
        """§5.3: yêu cầu bảng hỏi liên quan + model_revision của phòng chứa."""
        return canonical_hash(
            {
                "requirement": requirement.model_dump(mode="json") if requirement else None,
                "model_revision": self.refs.model_revision,
                "space_id": space_id,
            }
        )

    @staticmethod
    def _carry_meta(
        device: PlacedDevice, previous: PlacedDevice | None, version: int
    ) -> PlacedDevice:
        if previous is None:
            return device
        # Tên do with_names() gán lại sau; giữ tên cũ để so sánh và để giữ tên kỹ sư đã khóa (F042).
        device = device.model_copy(update={"name": previous.name})
        unchanged = _comparable(device) == _comparable(previous)
        meta = previous.meta.model_copy(
            update={
                "inputs_fingerprint": device.meta.inputs_fingerprint,
                "updated_in_version": previous.meta.updated_in_version if unchanged else version,
                "origin": previous.meta.origin if unchanged else device.meta.origin,
            }
        )
        return device.model_copy(update={"meta": meta})

    def _refresh(self, device: PlacedDevice) -> PlacedDevice:
        """Tính lại trường suy ra sau khi kỹ sư sửa (lớp IFC, tầng, cao độ)."""
        space = self._spaces.get(device.space_id)
        if space is None:
            raise ValueError(f"space_id không phải IfcSpace của model: {device.space_id}")
        geometry = self.geometry(device.space_id)
        return device.model_copy(
            update={
                "ifc_class": DEVICE_IFC_CLASS[device.device_type],
                "storey_id": space.storey_id,
                "mounting_height_m": device.position_m.z - geometry.floor_z_m,
                "requires_supply": requires_supply(device.device_type, device.terminal_class_id),
            }
        )

    # --- revision ----------------------------------------------------------------------

    def latest(self) -> dict[str, Any] | None:
        return self.revisions.latest(self.project_id, Stage.DEVICES)

    @staticmethod
    def payload_of(row: Mapping[str, Any] | None) -> PlacementPayload:
        if not row or row.get("schema_version") != SCHEMA_VERSION:
            return PlacementPayload(devices=[])
        return PlacementPayload.model_validate(row["payload"])

    @staticmethod
    def diff(
        previous: Sequence[PlacedDevice], current: Sequence[PlacedDevice], base: int | None
    ) -> RevisionDiff:
        old = {d.device_id: d for d in previous}
        new = {d.device_id: d for d in current}
        changes = [
            EntityChange(entity_type="device", entity_id=key, change="removed")
            for key in sorted(set(old) - set(new))
        ]
        changes += [
            EntityChange(entity_type="device", entity_id=key, change="added")
            for key in sorted(set(new) - set(old))
        ]
        for key in sorted(set(old) & set(new)):
            fields = _changed_fields(old[key], new[key])
            if fields:
                changes.append(
                    EntityChange(
                        entity_type="device", entity_id=key, change="modified", fields=fields
                    )
                )
        return RevisionDiff(
            base_version=base, changes=sorted(changes, key=lambda c: (c.entity_id, c.change))
        )

    def _save(
        self,
        devices: list[PlacedDevice],
        previous: Sequence[PlacedDevice],
        latest: Mapping[str, Any] | None,
        request_id: str,
        actor: Actor,
        rules: Mapping[str, JsonValue],
        removed_ids: Iterable[str] | None = None,
        unplaced: Mapping[str, str] | None = None,
        engine_notes: Sequence[EngineNote] | None = None,
        links: Mapping[str, Sequence[str]] | None = None,
        refuse_unchanged: bool = False,
    ) -> SaveDraftOutput:
        """``refuse_unchanged``: thao tác sửa không đổi gì thì báo lỗi, không lưu version rỗng (V9).
        ``None``: giữ danh sách thiết bị kỹ sư đã xóa (F047), lý do engine không đặt được (F051), ghi chú
        engine (M12) của bản trước."""
        version = (int(latest["version"]) + 1) if latest else 1
        removed = sorted(
            set(self.payload_of(latest).removed_ids if removed_ids is None else removed_ids)
        )
        devices = self._clean_references(devices)
        devices = self.with_terminal_points(devices, previous, version, removed, links)
        payload = PlacementPayload(
            devices=sorted(devices, key=lambda d: d.device_id),
            removed_ids=removed,
            engine_notes=list(
                self.payload_of(latest).engine_notes if engine_notes is None else engine_notes
            ),
            unplaced=dict(
                self.payload_of(latest).unplaced if unplaced is None else sorted(unplaced.items())
            ),
        )
        validation = self.validation(payload, rules)
        diff = self.diff(previous, payload.devices, latest["version"] if latest else None)
        unchanged_removed = list(payload.removed_ids) == sorted(self.payload_of(latest).removed_ids)
        if refuse_unchanged and not diff.changes and unchanged_removed:
            raise ValueError(
                "Thao tác không làm thay đổi bản nháp (giá trị mới trùng giá trị cũ, hoặc bị "
                "engine tính lại về như cũ); không lưu version mới"
            )
        row = revision_to_row(
            request_id=request_id,
            payload=payload,
            schema_version=SCHEMA_VERSION,
            source_refs=self.refs,
            validation=validation,
            diff=diff,
            created_by=actor,
        )
        saved = self.revisions.save(
            self.project_id, Stage.DEVICES, row, latest["version"] if latest else None
        )["row"]
        log.info(
            "placement draft saved",
            extra={"project_id": self.project_id, "stage": "devices", "devices": len(devices)},
        )
        return SaveDraftOutput(
            plan_id=str(saved["plan_id"]),
            version=int(saved["version"]),
            payload_hash=saved["payload_hash"],
            validation=validation,
            diff=diff,
        )

    def _clean_references(self, devices: Sequence[PlacedDevice]) -> list[PlacedDevice]:
        """Gỡ tham chiếu điều khiển/liên kết tới thiết bị không còn; nút công tắc theo danh sách điều khiển."""
        machines = {e.equipment_id for e in self.terminal_equipment()}
        names = {d.device_id: d.proposed_id for d in devices}
        names |= {device_id_for(self.project_id, point_key(m)): point_key(m) for m in machines}
        result = []
        for device in devices:
            controls = [i for i in device.controls_device_ids if i in names]
            links = [i for i in device.linked_device_ids if i in names or i in machines]
            update: dict[str, Any] = {}
            if controls != device.controls_device_ids:
                update["controls_device_ids"] = controls
            if links != device.linked_device_ids and not serves_of(device):
                update["linked_device_ids"] = links
            info = device.properties.get(SWITCH_PROPERTY)
            if device.device_type == "switch" and isinstance(info, dict):
                gangs = _synced_gangs(info.get("gangs"), [names[i] for i in controls])
                if gangs != info.get("gangs"):
                    update["properties"] = {
                        **device.properties,
                        SWITCH_PROPERTY: {**info, "gangs": gangs},
                    }
            result.append(device.model_copy(update=update) if update else device)
        return result

    # --- tool agent ------------------------------------------------------------------------

    def placement_validate(
        self, proposals: list[PlacementProposal], rules: dict[str, JsonValue] | None = None
    ) -> ToolResult[ValidationReport]:
        """Validate a proposed device layout without saving: inside room, mounted on a bounding wall or on the ceiling/slab above, mounting height per device type from playbook rule (quy_tac_cao_do_lap_dat), clear of doors/windows, switch→light references, questionnaire requirements covered. Optional rules {"min_separation_m": number}."""
        parsed = [PlacementProposal.model_validate(p) for p in proposals]
        latest = self.latest()
        previous = {d.device_id: d for d in self.payload_of(latest).devices}
        version = (latest["version"] + 1) if latest else 1
        devices = [
            self.build_device(
                p, previous.get(device_id_for(self.project_id, p.proposed_id)), version, "agent"
            )
            for p in parsed
        ]
        removed = self.payload_of(latest).removed_ids
        devices = self.with_terminal_points(devices, list(previous.values()), version, removed)
        payload = PlacementPayload(
            devices=sorted(devices, key=lambda d: d.device_id), removed_ids=removed
        )
        report = self.validation(payload, rules or {})
        return ToolResult[ValidationReport](
            status="ok",
            data=report,
            issues=[i for i in report.issues if i.severity != Severity.INFO],
        )

    def placement_save_draft(
        self, proposals: list[PlacementProposal], request_id: str
    ) -> ToolResult[SaveDraftOutput]:
        """Save the COMPLETE device layout as the next pending-review revision (design_revisions). Devices of the previous draft missing here are REMOVED. Keep proposed_id stable between saves. Backend re-validates; engineer-locked fields cannot be changed (LOCK_CONFLICT). request_id makes the save idempotent."""
        parsed = [PlacementProposal.model_validate(p) for p in proposals]
        latest = self.latest()
        previous = self.payload_of(latest).devices
        by_id = {d.device_id: d for d in previous}
        version = (latest["version"] + 1) if latest else 1
        devices = [
            self.build_device(
                p, by_id.get(device_id_for(self.project_id, p.proposed_id)), version, "agent"
            )
            for p in parsed
        ]
        self._check_locks_for_agent(previous, devices)
        result = self._save(devices, previous, latest, f"placement:{request_id}", "agent", {})
        return ToolResult[SaveDraftOutput](
            status="ok", data=result, issues=result.validation.issues
        )

    def replace_engine_devices(
        self,
        proposals: Sequence[PlacementProposal],
        request_id: str,
        unplaced: Mapping[str, str] | None = None,
        engine_notes: Sequence[EngineNote] = (),
        links: Mapping[str, Sequence[str]] | None = None,
    ) -> SaveDraftOutput:
        """Thay toàn bộ thiết bị của draft bằng kết quả bốn engine (M12), một version mới (revision
        ``system``). Thiết bị kỹ sư thêm/sửa/khóa giữ nguyên, thiết bị kỹ sư đã xóa không đặt lại.
        ``links``: dàn nóng → dàn lạnh, theo proposed_id hoặc GlobalId máy IFC."""
        latest = self.latest()
        previous = self.payload_of(latest).devices
        by_id = {d.device_id: d for d in previous}
        version = (latest["version"] + 1) if latest else 1
        in_ifc = {e.equipment_id for e in self.ifc_equipment()}

        def machine(key: str) -> str:
            return key if key in in_ifc else device_id_for(self.project_id, key)

        linked: dict[str, set[str]] = {}
        for outdoor, indoor in (links or {}).items():
            for unit in indoor:
                linked.setdefault(machine(outdoor), set()).add(machine(unit))
                linked.setdefault(machine(unit), set()).add(machine(outdoor))
        pairs = {k: sorted(v) for k, v in linked.items()}
        devices: dict[str, PlacedDevice] = {
            d.device_id: d for d in previous if self.engineer_owned(d) and not serves_of(d)
        }
        for key, device in devices.items():
            wanted = pairs.get(key, [])
            if device.linked_device_ids != wanted and not any(
                _overlaps(lock, "linked_device_ids") for lock in device.meta.locked_fields
            ):
                devices[key] = device.model_copy(update={"linked_device_ids": wanted})
        for proposal in self._without_removed(proposals, latest):
            key = device_id_for(self.project_id, proposal.proposed_id)
            if key not in devices:
                devices[key] = self.build_device(
                    proposal,
                    by_id.get(key),
                    version,
                    "rule",  # type: ignore[arg-type]  # EntityMeta.origin: do quy tắc/engine đặt
                    linked=pairs.get(key, ()),
                )
        return self._save(
            list(devices.values()),
            previous,
            latest,
            f"engine:{request_id}",
            "system",
            {},
            unplaced=unplaced or {},
            engine_notes=engine_notes,
            links=pairs,
        )

    def _without_removed(
        self, proposals: Sequence[PlacementProposal], latest: Mapping[str, Any] | None
    ) -> list[PlacementProposal]:
        """Bỏ thiết bị kỹ sư đã xóa (F047), kể cả tham chiếu điều khiển tới đèn đã xóa."""
        removed = set(self.payload_of(latest).removed_ids)
        return [
            p.model_copy(update={"controls": [c for c in p.controls if c not in removed]})
            for p in proposals
            if p.proposed_id not in removed
        ]

    def _check_locks_for_agent(
        self, previous: Sequence[PlacedDevice], devices: Sequence[PlacedDevice]
    ) -> None:
        new = {d.device_id: d for d in devices}
        for old in previous:
            if not old.meta.locked_fields:
                continue
            current = new.get(old.device_id)
            if current is None:
                raise LockConflict(
                    f"Thiết bị {old.proposed_id} có trường kỹ sư đã khóa; Agent không được xóa",
                    {"device_id": old.device_id, "locked_fields": old.meta.locked_fields},
                )
            a, b = _comparable(old), _comparable(current)
            changed = [p for p in old.meta.locked_fields if _path_value(a, p) != _path_value(b, p)]
            if changed:
                raise LockConflict(
                    f"Thiết bị {old.proposed_id}: trường đã khóa {changed} không được sửa",
                    {"device_id": old.device_id, "locked_fields": changed},
                )

    def placement_get_draft(
        self,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[GetDraftOutput]:
        """Page the current device draft (section "devices"): stable device_id, proposed_id, positions, locked fields (meta.locked_fields), validation and version. Read all pages before saving a revised COMPLETE layout."""
        if section not in (None, "devices"):
            raise ValueError("section hợp lệ: devices")
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("offset ≥ 0; limit 1..200")
        latest = self.latest()
        payload = self.payload_of(latest)
        devices = [d for d in payload.devices if entity_ids is None or d.device_id in entity_ids]
        validation = ValidationReport.model_validate(latest["validation"]) if latest else None
        by_type: dict[str, int] = {}
        for device in payload.devices:
            by_type[device.device_type] = by_type.get(device.device_type, 0) + 1
        severities: dict[str, int] = {}
        for issue in validation.issues if validation else []:
            severities[issue.severity] = severities.get(issue.severity, 0) + 1
        page = devices[offset : offset + limit]
        summary: dict[str, JsonValue] = {
            "devices": len(payload.devices),
            "by_type": dict(sorted(by_type.items())),
            "issues": dict(sorted(severities.items())),
        }
        return ToolResult[GetDraftOutput](
            status="ok",
            data=GetDraftOutput(
                plan_id=str(latest["plan_id"]) if latest else None,
                version=int(latest["version"]) if latest else None,
                review_status=latest["review_status"] if latest else None,
                summary=summary,
                items=[d.model_dump(mode="json") for d in page],
                validation=validation,
            ),
            page=Page(
                offset=offset,
                limit=limit,
                total=len(devices),
                next_offset=offset + limit if offset + limit < len(devices) else None,
            ),
        )

    def placement_modify_draft(
        self, expected_version: int, operations: list[DraftOperation]
    ) -> ToolResult[ModifyDraftOutput]:
        """Apply operations to the current device draft as a NEW revision: set (path = a PlacedDevice field such as position_m, host_id, device_type), add (value = proposal object), remove. Fields locked by the engineer cannot be changed (LOCK_CONFLICT); wrong expected_version → VERSION_CONFLICT."""
        result = self.modify(expected_version, operations, "agent")
        return ToolResult[ModifyDraftOutput](
            status="ok", data=result, issues=result.validation.issues
        )

    def calc_preliminary_load(
        self, scope_type: Literal["room", "floor", "building"], scope_id: str | None = None
    ) -> ToolResult[PreliminaryLoadOutput]:
        """Preliminary load of the current device draft for a room (space GlobalId), floor (storey GlobalId) or the whole building: installed W, demand W (needs playbook demand factor) and VA; missing data is listed, never assumed."""
        devices = self.payload_of(self.latest()).devices
        output = preliminary_load(devices, self.snapshot.load_classes, scope_type, scope_id)
        return ToolResult[PreliminaryLoadOutput](
            status="partial" if output.unknown_loads else "ok",
            data=output,
            missing_data=output.unknown_loads,
        )

    # --- sửa draft (agent + kỹ sư) -------------------------------------------------------------

    def modify(
        self,
        expected_version: int,
        operations: Sequence[DraftOperation | Mapping[str, Any]],
        actor: Actor,
    ) -> ModifyDraftOutput:
        ops = [DraftOperation.model_validate(op) for op in operations]
        if not ops:
            raise ValueError("Cần ít nhất một thao tác")
        latest = self.latest()
        if latest is None or int(latest["version"]) != expected_version:
            raise VersionConflict(
                "Draft đã thay đổi; đọc lại trước khi sửa",
                {"current_version": latest["version"] if latest else None},
            )
        previous = self.payload_of(latest).devices
        devices = {d.device_id: d for d in previous}
        removed = set(self.payload_of(latest).removed_ids)
        version = expected_version + 1
        for op in ops:
            if op.entity_type != "device":
                raise ValueError("entity_type hợp lệ: device")
            if op.op == "add" and isinstance(op.value, dict) and "restore" in op.value:
                # F047: bỏ ghi nhớ "kỹ sư đã xóa"; điểm chờ sinh lại ngay, thiết bị khác ở lượt chạy sau
                if actor != "engineer":
                    raise ValueError("Chỉ kỹ sư được khôi phục thiết bị đã xóa")
                if op.value["restore"] not in removed:
                    raise ValueError(f"Thiết bị {op.value['restore']} không nằm trong mục đã xóa")
                removed.discard(str(op.value["restore"]))
                continue
            if op.op == "add":
                proposal = PlacementProposal.model_validate(op.value)
                if actor == "agent" and self.is_engine_device(proposal):
                    raise ValueError(NO_AGENT_DEVICES)
                device = self.build_device(proposal, None, version, actor)  # type: ignore[arg-type]
                if (
                    actor == "engineer"
                ):  # F046: kỹ sư thêm → khóa vị trí, Agent/engine không dời/xóa
                    device = device.model_copy(
                        update={
                            "meta": device.meta.model_copy(update={"locked_fields": ["position_m"]})
                        }
                    )
                if device.device_id in devices:
                    raise ValueError(f"proposed_id đã tồn tại: {proposal.proposed_id}")
                devices[device.device_id] = device
                removed.discard(proposal.proposed_id)
                continue
            target = devices.get(op.entity_id or "")
            if target is None:
                raise ValueError(f"Không có thiết bị {op.entity_id} trong draft")
            locked = target.meta.locked_fields
            if op.op == "remove":
                if actor == "agent" and locked:
                    raise LockConflict(
                        f"Thiết bị {target.proposed_id} có trường đã khóa; Agent không được xóa",
                        {"device_id": target.device_id},
                    )
                if actor == "agent" and self.is_engine_device(target):
                    raise ValueError(NO_AGENT_DEVICES)
                del devices[target.device_id]
                if actor == "engineer":
                    if not _ENGINEER_ID.search(target.proposed_id):  # thiết bị tự thêm: khỏi nhớ
                        removed.add(target.proposed_id)
                    self._drop_control_refs(devices, target.device_id, version)
            elif op.op == "set":
                path = op.path or ""
                if path.split(".")[0] not in EDITABLE_DEVICE_FIELDS:
                    raise ValueError(
                        f"Trường không sửa được: {path}; cho phép {sorted(EDITABLE_DEVICE_FIELDS)}"
                    )
                if actor == "agent" and any(_overlaps(lock, path) for lock in locked):
                    raise LockConflict(
                        f"Trường {path} của {target.proposed_id} đã được kỹ sư khóa",
                        {"device_id": target.device_id, "path": path},
                    )
                if actor == "agent" and self.is_engine_device(target):
                    raise ValueError(NO_AGENT_DEVICES)
                data = target.model_dump(mode="json")
                node = data
                parts = path.split(".")
                for part in parts[:-1]:
                    node = node.setdefault(part, {})
                node[parts[-1]] = op.value
                if path == "name":
                    # N1: tên đặt tay làm tên gốc, để bước đặt tên tự động không ghi đè
                    # (trước đây tên Agent đổi bị mất vì chỉ tên kỹ sư khóa mới được giữ).
                    data["properties"] = {
                        **(data.get("properties") or {}),
                        NAME_BASE_PROPERTY: op.value,
                    }
                updated = self._refresh(PlacedDevice.model_validate(data))
                if actor == "agent" and self.is_engine_device(updated):
                    # M03: đổi đèn/công tắc thành ổ cắm, đầu chờ, máy cũng là thêm thiết bị của engine
                    raise ValueError(NO_AGENT_DEVICES)
                meta = updated.meta
                if actor == "engineer":
                    meta = meta.model_copy(
                        update={"origin": "engineer", "locked_fields": sorted({*locked, path})}
                    )
                devices[target.device_id] = updated.model_copy(
                    update={"meta": meta.model_copy(update={"updated_in_version": version})}
                )
                if path == "linked_device_ids":
                    self._mirror_links(devices, target, updated, version)
            elif op.op in ("lock", "unlock"):
                if actor != "engineer":
                    raise LockConflict(
                        "Chỉ kỹ sư được khóa/mở khóa trường", {"device_id": target.device_id}
                    )
                path = op.path or ""
                fields = set(locked) | {path} if op.op == "lock" else set(locked) - {path}
                devices[target.device_id] = target.model_copy(
                    update={
                        "meta": target.meta.model_copy(update={"locked_fields": sorted(fields)})
                    }
                )
            else:
                raise ValueError(f"Thao tác {op.op} không áp dụng cho thiết bị")
        request_id = (
            "modify:"
            + canonical_hash(
                {
                    "base": expected_version,
                    "actor": actor,
                    "ops": [o.model_dump(mode="json") for o in ops],
                }
            )[:40]
        )
        meta_only = all(
            o.op in ("lock", "unlock")
            or (o.op == "add" and isinstance(o.value, dict) and "restore" in o.value)
            for o in ops
        )
        saved = self._save(
            list(devices.values()),
            previous,
            latest,
            request_id,
            actor,
            {},
            removed,
            refuse_unchanged=not meta_only,
        )
        return ModifyDraftOutput(
            plan_id=saved.plan_id,
            version=saved.version,
            validation=saved.validation,
            diff=saved.diff,
        )

    @staticmethod
    def _mirror_links(
        devices: dict[str, PlacedDevice], old: PlacedDevice, new: PlacedDevice, version: int
    ) -> None:
        """Kỹ sư đổi liên kết dàn nóng ↔ dàn lạnh ở một máy → cập nhật máy kia (M13)."""
        before, after = set(old.linked_device_ids), set(new.linked_device_ids)
        for key in before ^ after:
            other = devices.get(key)
            if other is None:
                continue
            links = set(other.linked_device_ids)
            links = links | {new.device_id} if key in after else links - {new.device_id}
            meta = other.meta.model_copy(
                update={
                    "origin": "engineer",
                    "locked_fields": sorted({*other.meta.locked_fields, "linked_device_ids"}),
                    "updated_in_version": version,
                }
            )
            devices[key] = other.model_copy(
                update={"linked_device_ids": sorted(links), "meta": meta}
            )

    @staticmethod
    def _drop_control_refs(devices: dict[str, PlacedDevice], gone_id: str, version: int) -> None:
        """Xóa đèn/máy → gỡ khỏi mọi công tắc đang điều khiển và máy đang liên kết với nó."""
        for key, device in devices.items():
            if gone_id in (*device.controls_device_ids, *device.linked_device_ids):
                devices[key] = device.model_copy(
                    update={
                        "controls_device_ids": [
                            i for i in device.controls_device_ids if i != gone_id
                        ],
                        "linked_device_ids": [i for i in device.linked_device_ids if i != gone_id],
                        "meta": device.meta.model_copy(update={"updated_in_version": version}),
                    }
                )

    def tools(self) -> list[Any]:
        return [
            self.placement_validate,
            self.placement_save_draft,
            self.placement_get_draft,
            self.placement_modify_draft,
            self.calc_preliminary_load,
        ]
