"""Một lượt chạy bốn engine của stage ``devices`` (docs/architecture.md §10.14, M12–M15).

Thứ tự: chiếu sáng → thiết bị điện (máy có khối, dàn nóng, điểm cấp điện) → ổ cắm chung → công tắc; engine
sau dùng vị trí của engine trước. Tất định, không LLM. Một phòng hoặc một engine lỗi thì phần còn lại vẫn
chạy, lỗi nằm ở ``notes``. Thiết bị kỹ sư thêm/khóa được tính như vật đã đặt; việc giữ nguyên chúng do
``PlacementService.replace_engine_devices`` đảm nhiệm.

Snapshot playbook cũ (chưa có ``thiet_bi_cap_dien``/``loai_cong_tac``): máy có khối, đèn, ổ cắm vẫn đặt;
phần thiếu được báo ``PLAYBOOK_MISSING_DATA``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import JsonValue

from contracts.common import ErrorCode, Point3, Severity
from contracts.placement import (
    EngineNote,
    FurnitureItem,
    Orientation,
    OutletCandidates,
    PlacedDevice,
    PlacementProposal,
)
from contracts.playbook import SupplyRule
from contracts.questionnaire import LoadRequirement
from engines.devices.appliance_plan import Occupied, appliance_parameters
from engines.devices.furniture import classify
from engines.devices.outdoor_plan import (
    ExistingOutdoor,
    IndoorUnit,
    OutdoorInputs,
    plan_outdoor_units,
)
from engines.devices.outlet_plan import (
    SHUTTER_BELOW,
    RoomOutletInputs,
    TakenPoint,
    WallPlanner,
    match_room_rule,
    plan_parameters,
)
from engines.devices.slots import wall_labels
from engines.devices.supply_plan import (
    ABOVE_OPENING,
    SupplyUnit,
    ifc_units,
    outer_face,
    plan_room_supply,
)
from engines.devices.switch_plan import (
    SwitchLoads,
    SwitchRoom,
    match_switch_room,
    plan_switches,
    switch_parameters,
)
from engines.terminals.points import point_key, serves_of
from engines.validation.placements import (
    APPLIANCE_PROPERTY,
    OUTLET_PROPERTY,
    SUPPLY_PROPERTY,
    SWITCH_PROPERTY,
    select_mounting_rule,
)
from tools.phase1.placement_drafts import PlacementService, device_id_for
from tools.phase1.room_tools import RoomTools

Engine = Literal["chieu_sang", "thiet_bi", "o_cam", "cong_tac"]

# Mã câu hỏi phiếu khảo sát engine đọc trực tiếp (không sinh yêu cầu tải).
AC_TYPE_QUESTION = "KS.2_2.loai_dieu_hoa"
OUTDOOR_QUESTION = "KS.2_3.vi_tri_dan_nong"
FAN_SWITCH_QUESTION = "KS.2_4.dieu_khien_quat_hut"
FAN_WITH_LIGHTS = "chung_cong_tac_den"
MULTI_SPLIT = "multi"
CONNECTION_NAME = {"o_cam": "Ổ cắm", "dau_cho": "Đầu chờ"}


@dataclass
class EngineResult:
    proposals: list[PlacementProposal] = field(default_factory=list)
    unplaced: dict[str, str] = field(default_factory=dict)  # requirement_id → lý do
    notes: list[EngineNote] = field(default_factory=list)
    links: dict[str, list[str]] = field(default_factory=dict)  # dàn nóng → dàn lạnh


class EngineRun:
    def __init__(self, rooms: RoomTools):
        self.rooms = rooms
        self.service: PlacementService = rooms.service
        self.snapshot = self.service.snapshot
        self.result = EngineResult()
        draft = self.service.payload_of(self.service.latest())
        self.removed = set(draft.removed_ids)
        self.owned = {
            d.proposed_id: d
            for d in draft.devices
            if self.service.engineer_owned(d) and not serves_of(d)
        }
        # Máy IFC có điểm chờ kỹ sư đã khóa từ bản cũ: điểm chờ đó được giữ, không cấp điện lần hai.
        self.locked_points = {
            serves_of(d) for d in draft.devices if serves_of(d) and d.meta.locked_fields
        }
        self.spaces = sorted(s.space_id for s in self.service.spaces())
        self.outlet_params, self.missing_outlet_params = plan_parameters(
            self.snapshot.parameters, self.snapshot.furniture_rules
        )

    def run(self) -> EngineResult:
        self._each_room("chieu_sang", self._lights)
        self._each_room("thiet_bi", self._appliances)
        self._guard("thiet_bi", None, self._outdoor_units)
        if self.snapshot.supply_rules:
            self._each_room("thiet_bi", self._supply)
            self._unallocated()
        else:
            self._missing(
                "thiet_bi", "playbook chưa có thiet_bi_cap_dien → không cấp điện thiết bị lẻ"
            )
        self._each_room("o_cam", self._outlets)
        self._guard("cong_tac", None, self._switches)
        return self.result

    # --- tiện ích ---------------------------------------------------------------------------

    def _each_room(self, engine: Engine, step: Callable[[str], None]) -> None:
        for space_id in self.spaces:
            self._guard(engine, space_id, lambda s=space_id: step(s))  # type: ignore[misc]

    def _guard(self, engine: Engine, space_id: str | None, step: Callable[[], None]) -> None:
        try:
            step()
        except ValueError as error:  # thiếu hình học/tham số: phần còn lại vẫn chạy
            self._note(engine, _code(str(error)), str(error), space_id)

    def _note(
        self,
        engine: Engine,
        code: ErrorCode,
        message: str,
        space_id: str | None = None,
        entity_id: str | None = None,
    ) -> None:
        text = f"{self._room(space_id)}: {message}" if space_id else message
        note = EngineNote(
            code=code, engine=engine, space_id=space_id, entity_id=entity_id, message=text
        )
        if note not in self.result.notes:
            self.result.notes.append(note)

    def _missing(self, engine: Engine, message: str, space_id: str | None = None) -> None:
        self._note(engine, ErrorCode.PLAYBOOK_MISSING_DATA, message, space_id)

    def _room(self, space_id: str) -> str:
        space = self.service.space(space_id)
        return str(space.long_name or space.name or space_id)

    def _active(self, kinds: Iterable[str]) -> list[tuple[str, PlacementProposal | PlacedDevice]]:
        """(proposed_id, thiết bị có hiệu lực): bản kỹ sư giữ thay cho bản engine, bỏ thiết bị đã xóa."""
        wanted = set(kinds)
        found: dict[str, PlacementProposal | PlacedDevice] = {
            p.proposed_id: p
            for p in self.result.proposals
            if p.device_type in wanted and p.proposed_id not in self.removed
        }
        found |= {k: d for k, d in self.owned.items() if d.device_type in wanted}
        return sorted(found.items())

    def _wall_points(self, space_id: str) -> list[TakenPoint]:
        """Ổ cắm, đầu chờ, công tắc đang có trên tường phòng. Chỉ ổ của thiết bị điện tính vào số mục tiêu."""
        floor = self.service.geometry(space_id).floor_z_m
        points = []
        for _key, device in self._active(("outlet", "junction_box", "switch")):
            if device.space_id != space_id:
                continue
            at = _position(device)
            counted = device.device_type == "outlet" and SUPPLY_PROPERTY in device.properties
            points.append(TakenPoint(at.x, at.y, round(at.z - floor, 3), counted))
        return points

    # --- engine 3: chiếu sáng ------------------------------------------------------------------

    def _lights(self, space_id: str) -> None:
        for issue in self.rooms.lighting.room(space_id).issues:
            if issue.code != ErrorCode.PLAYBOOK_UNVERIFIED and issue.severity != Severity.INFO:
                self._note("chieu_sang", ErrorCode(issue.code), issue.message, space_id)
        for text in self.rooms.light_issues(space_id):
            self._missing("chieu_sang", text, space_id)
        self.result.proposals += self.rooms.light_proposals(space_id)

    # --- engine 2: máy có khối, dàn nóng ---------------------------------------------------------

    def _appliances(self, space_id: str) -> None:
        proposals, reasons = self.rooms.appliance_proposals(space_id)
        self.result.proposals += proposals
        self.result.unplaced |= reasons
        for proposal in proposals:
            info = proposal.properties.get(APPLIANCE_PROPERTY)
            if isinstance(info, dict) and info.get("assumed"):
                self._note(
                    "thiet_bi",
                    ErrorCode.PLACEMENT_ASSUMED,
                    f"{proposal.name}: {info['assumed']}; kỹ sư xem lại vị trí",
                    space_id,
                    proposal.proposed_id,
                )

    def _outdoor_units(self) -> None:
        service = self.service
        indoor_classes, outdoor_classes = service.classes_of("dieu_hoa"), service.outdoor_classes
        if not outdoor_classes:
            return
        ids = {device_id_for(service.project_id, k): k for k in self.owned}
        indoor: list[IndoorUnit] = []
        existing: list[ExistingOutdoor] = []
        occupied: dict[str, list[Occupied]] = {}
        for key, device in self._active(("appliance",)):
            at = _position(device)
            occupied.setdefault(device.space_id, []).append(
                Occupied(device.terminal_class_id, at.x, at.y, at.z)
            )
            if device.terminal_class_id in indoor_classes:
                indoor.append(IndoorUnit(key, device.space_id, (at.x, at.y, at.z)))
                ids[device_id_for(service.project_id, key)] = key
        for item in service.ifc_equipment():
            at = item.position
            occupied.setdefault(item.space_id, []).append(
                Occupied(item.terminal_class_id, at.x, at.y, at.z)
            )
            if item.terminal_class_id in indoor_classes:
                indoor.append(IndoorUnit(item.equipment_id, item.space_id, (at.x, at.y, at.z)))
            elif item.terminal_class_id in outdoor_classes:
                existing.append(ExistingOutdoor(item.equipment_id, (at.x, at.y, at.z)))
        for key, device in self._active(("appliance",)):
            if device.terminal_class_id in outdoor_classes and isinstance(device, PlacedDevice):
                at = device.position_m
                linked = tuple(ids.get(i, i) for i in device.linked_device_ids)
                existing.append(ExistingOutdoor(key, (at.x, at.y, at.z), linked))
        if not indoor:
            return
        params, missing = appliance_parameters(self.snapshot.parameters)
        if missing:
            self._missing("thiet_bi", f"thiếu tham số {missing} → không đặt dàn nóng")
            return
        rooms = {}
        for space_id in self.spaces:
            try:
                inputs = self.rooms.appliance_inputs(space_id, occupied.get(space_id, []))
            except ValueError:
                continue  # phòng không có hình học
            rooms[space_id] = inputs
        missing_size = outdoor_classes - {tc for r in rooms.values() for tc in r.sizes}
        if missing_size:
            self._missing("thiet_bi", f"thiếu kích thước dàn nóng {sorted(missing_size)}")
            return
        answers = {
            str(v)
            for (question, _space), value in service.answers.items()
            if question == AC_TYPE_QUESTION
            for v in (value if isinstance(value, list) else [value])
        }
        plan = plan_outdoor_units(
            OutdoorInputs(
                indoor=[u for u in indoor if u.space_id in rooms],
                existing=existing,
                rooms=rooms,
                answers=service.answers,
                room_keywords={
                    o.value: o.room_keywords
                    for o in self.snapshot.survey_options
                    if o.question_id == OUTDOOR_QUESTION
                },
                shared=answers == {MULTI_SPLIT},
            ),
            rules=self.snapshot.appliance_rules,
            furniture_rules=self.snapshot.furniture_rules,
            params=params,
        )
        where = {u.unit_id: self._room(u.space_id) for u in indoor}
        terminal = sorted(outdoor_classes)[0]
        for unit in plan.units:
            served = sorted({where[i] for i in plan.links.get(unit.key, ())})
            info: dict[str, JsonValue] = {
                "rule": unit.rule_id,
                "kind": "dan_nong",
                "wall_ref": unit.wall_ref,
                "terminal_offset_m": unit.terminal_offset_m,
                "terminal_direction": list(unit.terminal_direction),
            }
            if unit.outside:
                info["outside"] = True
            floor = service.geometry(unit.space_id).floor_z_m
            self.result.proposals.append(
                PlacementProposal(
                    proposed_id=unit.key,
                    name=f"Dàn nóng – {', '.join(served)}"[:120],
                    device_type="appliance",
                    space_id=unit.space_id,
                    host_id=unit.host_id,
                    position=Point3(x=unit.x_m, y=unit.y_m, z=round(floor + unit.height_m, 3)),
                    orientation=Orientation(yaw_deg=unit.yaw_deg),
                    terminal_class_id=terminal,
                    rule_ids=[unit.rule_id],
                    properties={APPLIANCE_PROPERTY: info},
                )
            )
        self.result.links = {k: v for k, v in plan.links.items() if k not in self.removed}
        for key, reason in plan.unplaced.items():
            if key not in self.removed:
                unit_id = key.removeprefix("DN:")
                name = where.get(unit_id, "cả nhà")
                self._note(
                    "thiet_bi",
                    ErrorCode.REQUIREMENT_UNPLACED,
                    f"Chưa đặt được dàn nóng cho dàn lạnh {name}: {reason}",
                )

    # --- engine 2: ổ cắm/đầu chờ từng thiết bị ----------------------------------------------------

    def _device_code(self, requirement: LoadRequirement) -> str | None:
        """Mã thiết bị của yêu cầu: theo câu trả lời sinh ra nó; bảng hỏi cũ không ghi nguồn → theo lớp tải
        khi chỉ một loại thiết bị dùng lớp tải đó."""
        rules = self.snapshot.supply_rules
        if requirement.source_ref is not None:
            return next(
                (r.device_code for r in rules if requirement.source_ref in r.requirement_refs), None
            )
        general = {r.terminal_class_id for r in self.snapshot.outlet_room_rules}
        classes = {
            t.terminal_class_id
            for t in self.snapshot.terminal_classes
            if t.load_class_id == requirement.load_class_id
        } - general
        codes = {r.device_code for r in rules if r.terminal_class_id in classes}
        return codes.pop() if len(codes) == 1 else None

    def _needed(self, space_id: str) -> dict[str, list[str | None]]:
        """Mã thiết bị → mỗi máy bảng hỏi yêu cầu trong phòng (requirement_id, None với tivi)."""
        result: dict[str, list[str | None]] = {}
        for requirement in self.service.requirements:
            if requirement.space_id != space_id:
                continue
            code = self._device_code(requirement)
            if code is not None:
                result.setdefault(code, []).extend([requirement.requirement_id] * requirement.count)
        for rule in self.snapshot.supply_rules:
            for ref in rule.requirement_refs:
                count = self.service.answers.get((ref, space_id))
                if isinstance(count, int | float) and not isinstance(count, bool):
                    result.setdefault(rule.device_code, [None] * int(count))
        return result

    def _supply(self, space_id: str) -> None:
        service, snapshot = self.service, self.snapshot
        rules = snapshot.supply_rules
        missing = list(self.missing_outlet_params)
        above = service.parameter(ABOVE_OPENING)
        if above is None:
            missing.append(ABOVE_OPENING)
        furniture = service.supply_furniture(space_id)
        items = [i for i in service.supply_items() if i.space_id == space_id]
        in_ifc = {
            code: [f for f in found if f.element_id not in self.locked_points]
            for code, found in ifc_units(items, furniture, rules, snapshot.furniture_rules).items()
        }
        needed = self._needed(space_id)
        units = self._units(space_id, needed, in_ifc)
        if not units:
            return
        if missing:
            raise ValueError(f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu tham số {missing}")
        assert above is not None
        plan = plan_room_supply(
            self._wall_inputs(space_id, furniture),
            units,
            rules=rules,
            furniture_rules=snapshot.furniture_rules,
            params={**self.outlet_params, ABOVE_OPENING: above},
        )
        by_rule = {r.rule_id: r for r in rules}
        for item in plan.unplaced:
            key = f"{space_id}:{item.key}"
            if key in self.removed or key in self.owned:
                continue
            name = by_rule[item.rule_id].device_name
            if item.requirement_id:
                self.result.unplaced[item.requirement_id] = f"{name}: {item.message}"
            else:
                self._note(
                    "thiet_bi",
                    ErrorCode.REQUIREMENT_UNPLACED,
                    f"Chưa cấp điện được cho {name}: {item.message}",
                    space_id,
                )
        geometry = service.geometry(space_id)
        walls = wall_labels(geometry)
        elements = {u.element.element_id: u.element for u in units if u.element}
        for point in plan.points:
            rule = by_rule[point.rule_id]
            wall = walls[point.wall_ref.partition("@")[0]]
            yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x))
            at = Point3(x=point.x_m, y=point.y_m, z=round(geometry.floor_z_m + point.height_m, 3))
            if point.assumed:
                self._note(
                    "thiet_bi",
                    ErrorCode.PLACEMENT_ASSUMED,
                    f"{rule.device_name}: {point.assumed}; kỹ sư xem lại vị trí",
                    space_id,
                    f"{space_id}:{point.key}",
                )
            served = elements.get(point.element_id or "") if point.in_ifc else None
            outer = outer_face(wall, at, served) if served else None
            if outer is not None:
                at = Point3(x=outer[0], y=outer[1], z=at.z)
            self.result.proposals.append(
                self._supply_proposal(
                    space_id,
                    rule,
                    f"{space_id}:{point.key}",
                    point.requirement_id,
                    point.element_id if point.in_ifc else None,
                    Orientation(yaw_deg=round(yaw % 360, 1)),
                    wall.wall_id,
                    at,
                    point.height_m,
                    outside=outer is not None,
                )
            )

    def _units(
        self,
        space_id: str,
        needed: dict[str, list[str | None]],
        in_ifc: dict[str, list[FurnitureItem]],
    ) -> list[SupplyUnit]:
        """Máy có trong IFC + số còn thiếu so với bảng hỏi (trừ máy kỹ sư tự thêm)."""
        names = {r.device_code: r.device_name for r in self.snapshot.supply_rules}
        units: list[SupplyUnit] = []
        for code in sorted({*needed, *in_ifc}):
            wanted, found = needed.get(code, []), in_ifc.get(code, [])
            if wanted and len(found) > len(wanted):
                self._note(
                    "thiet_bi",
                    ErrorCode.REQUIREMENT_UNPLACED,
                    f"IFC có {len(found)} {names[code]}, bảng hỏi khai {len(wanted)}; cấp điện theo IFC",
                    space_id,
                )
            for i, element in enumerate(found):
                units.append(SupplyUnit(code, wanted[i] if i < len(wanted) else None, element))
            # Thiết bị kỹ sư tự thêm và nối với yêu cầu bảng hỏi thay cho một điểm engine đặt.
            added = sum(
                1
                for device in self.owned.values()
                if device.requirement_id is not None
                and device.requirement_id in wanted
                and SUPPLY_PROPERTY not in device.properties
            )
            rest = wanted[len(found) :]
            rest = rest[: max(len(rest) - added, 0)]
            units += [SupplyUnit(code, rid, None, i) for i, rid in enumerate(rest, start=1)]
        return units

    def _wall_inputs(self, space_id: str, furniture: list[FurnitureItem]) -> RoomOutletInputs:
        service = self.service
        size = select_mounting_rule(self.snapshot.mounting_rules, "outlet", None, None)
        return RoomOutletInputs(
            space=service.space(space_id),
            geometry=service.geometry(space_id),
            openings=service.openings(space_id),
            furniture=furniture,
            candidates=OutletCandidates(),
            default_height_m=0.0,
            outlet_half_height_m=size.size_m.height_m / 2 if size else 0.0,
            taken=self._wall_points(space_id),
        )

    def _supply_proposal(
        self,
        space_id: str,
        rule: SupplyRule,
        proposed_id: str,
        requirement_id: str | None,
        serves: str | None,
        orientation: Orientation,
        host_id: str,
        position: Point3,
        height_m: float,
        *,
        outside: bool,
    ) -> PlacementProposal:
        snapshot = self.snapshot
        room_rule = match_room_rule(self.service.space(space_id), snapshot.outlet_room_rules)
        terminal = rule.terminal_class_id or (room_rule.terminal_class_id if room_rule else None)
        load = next(
            (t.load_class_id for t in snapshot.terminal_classes if t.terminal_class_id == terminal),
            None,
        )
        if load is None:
            self._missing(
                "thiet_bi",
                f"{rule.device_name}: thiếu lớp đầu cuối {terminal} (lop_dau_cuoi)",
                space_id,
            )
        is_outlet = rule.connection == "o_cam"
        waterproof = (
            outside or rule.waterproof or bool(is_outlet and room_rule and room_rule.waterproof)
        )
        supply: dict[str, JsonValue] = {
            "rule": rule.rule_id,
            "device_code": rule.device_code,
            "purpose": rule.purpose,
            "serves": serves,
            "source": "ifc" if serves else "bang_hoi",
        }
        if outside:
            supply["outside"] = True
        properties: dict[str, JsonValue] = {SUPPLY_PROPERTY: supply}
        if is_outlet:
            properties[OUTLET_PROPERTY] = {
                "rule": rule.rule_id,
                "purpose": rule.purpose,
                "socket": rule.socket,
                "waterproof": waterproof,
                "shutter": height_m < self.outlet_params[SHUTTER_BELOW],
                "dedicated": rule.dedicated_circuit,
                "furniture": serves,
                "room_rule": room_rule.rule_id if room_rule else None,
            }
        device_name = rule.device_name[:1].lower() + rule.device_name[1:]
        return PlacementProposal(
            proposed_id=proposed_id,
            name=f"{CONNECTION_NAME[rule.connection]} {device_name}",
            device_type="outlet" if is_outlet else "junction_box",
            space_id=space_id,
            host_id=host_id,
            position=position,
            orientation=orientation,
            load_class_id=load,
            terminal_class_id=terminal,
            requirement_id=requirement_id,
            dedicated_circuit=True if rule.dedicated_circuit else None,
            rule_ids=[rule.rule_id],
            properties=properties,
        )

    def _unallocated(self) -> None:
        """Thiết bị khai cho cả nhà mà chưa chọn phòng: không đoán phòng."""
        names = {r.device_code: r.device_name for r in self.snapshot.supply_rules}
        loads = {c.load_class_id: c.name for c in self.snapshot.load_classes}
        pending = [
            *self.service.unallocated,
            *(r for r in self.service.requirements if r.space_id is None),
        ]
        for requirement in sorted(pending, key=lambda r: r.requirement_id):
            name = names.get(self._device_code(requirement) or "") or loads.get(
                requirement.load_class_id, requirement.load_class_id
            )
            self._note(
                "thiet_bi",
                ErrorCode.REQUIREMENT_UNPLACED,
                f"{name}: bảng hỏi chưa chọn phòng nên chưa cấp điện",
                entity_id=requirement.requirement_id,
            )

    # --- engine 1: ổ cắm chung ---------------------------------------------------------------------

    def _outlets(self, space_id: str) -> None:
        self.rooms.set_taken(space_id, self._wall_points(space_id))
        self.result.proposals += self.rooms.auto_outlet_proposals(space_id)
        plan = self.rooms.outlet_plan(space_id)
        for text in plan.notes:
            self._note("o_cam", _code(text), text, space_id)

    # --- engine 4: công tắc --------------------------------------------------------------------------

    def _switches(self) -> None:
        service, snapshot = self.service, self.snapshot
        types = {t.kind: t for t in snapshot.switch_types}
        params, missing = switch_parameters(snapshot.parameters)
        missing += self.missing_outlet_params
        if (
            set(types) != {"thuong", "dao_chieu", "binh_nong_lanh"}
            or not snapshot.switch_room_rules
        ):
            self._missing(
                "cong_tac",
                "playbook thiếu loai_cong_tac/quy_tac_cong_tac_phong → không đặt công tắc",
            )
            return
        if missing:
            self._missing("cong_tac", f"thiếu tham số {missing} → không đặt công tắc")
            return
        rooms: dict[str, SwitchRoom] = {}
        for space_id in self.spaces:
            rule = match_switch_room(service.space(space_id), snapshot.switch_room_rules)
            if rule is None:
                self._missing("cong_tac", "không có quy tắc công tắc mặc định", space_id)
                continue
            try:
                inputs = self._wall_inputs(space_id, service.supply_furniture(space_id))
            except ValueError:
                continue  # phòng không có hình học: đã ghi chú ở engine trước
            kinds = classify(inputs.furniture, snapshot.furniture_rules)
            has_door = any(o.kind == "door" for o in inputs.openings)
            rooms[space_id] = SwitchRoom(
                space=service.space(space_id),
                rule=rule,
                planner=WallPlanner(inputs, None, self.outlet_params, kinds),
                interior_doors=() if has_door else service.reader.interior_doors(space_id),
            )
        plan = plan_switches(rooms, self._switch_loads(), snapshot.switch_types, params)
        by_type = {t.type_id: t for t in snapshot.switch_types}
        for item in plan.switches:
            geometry = service.geometry(item.space_id)
            wall = wall_labels(geometry)[item.wall_ref.partition("@")[0]]
            yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x))
            switch = by_type[item.type_id]
            name = switch.name
            if item.space_id != item.controls_space_id:
                name = f"{name} – {self._room(item.controls_space_id)}"
            gangs: list[JsonValue] = [
                {"name": label, "controls": list(ids)} for label, ids in item.gangs
            ]
            info: dict[str, JsonValue] = {
                "type": switch.type_id,
                "kind": switch.kind,
                "name": switch.name,
                "poles": switch.poles,
                "indicator": switch.indicator,
                "rated_current_a": switch.rated_current_a,
                "two_way": item.two_way,
                "gangs": gangs,
                "side": item.side,
                "wall_ref": item.wall_ref,
                "controls_space_id": item.controls_space_id,
            }
            self.result.proposals.append(
                PlacementProposal(
                    proposed_id=f"{item.controls_space_id}:{item.key}",
                    name=name[:120],
                    device_type="switch",
                    space_id=item.space_id,
                    host_id=wall.wall_id,
                    position=Point3(
                        x=item.x_m, y=item.y_m, z=round(geometry.floor_z_m + item.height_m, 3)
                    ),
                    orientation=Orientation(yaw_deg=round(yaw % 360, 1)),
                    terminal_class_id=switch.terminal_class_id,
                    controls=list(dict.fromkeys(i for _label, ids in item.gangs for i in ids)),
                    rule_ids=[switch.type_id, rooms[item.controls_space_id].rule.rule_id],
                    properties={SWITCH_PROPERTY: info},
                )
            )
        for key, reason in plan.unplaced.items():
            space_id, _, label = key.rpartition(":")
            if key not in self.removed:
                what = "công tắc bình nóng lạnh" if label.startswith("CTNL") else "công tắc"
                self._note(
                    "cong_tac",
                    ErrorCode.REQUIREMENT_UNPLACED,
                    f"Chưa đặt được {what} {label}: {reason}",
                    space_id,
                )
        unsure = sum(1 for s in plan.switches if s.side == "khong_ro")
        if unsure:
            self._note(
                "cong_tac",
                ErrorCode.GEOMETRY_MISSING,
                f"{unsure} công tắc không nằm bên tay nắm (IFC không ghi chiều mở cửa hoặc hết chỗ);"
                " kiểm tra trên mặt bằng",
            )
        stairs = service.reader.stair_count()
        if stairs and not any(r.rule.role == "cau_thang" for r in rooms.values()):
            self._note(
                "cong_tac",
                ErrorCode.GEOMETRY_MISSING,
                f"IFC có {stairs} cầu thang nhưng không có IfcSpace cầu thang: kỹ sư thêm đèn và công tắc"
                " đảo chiều",
            )

    def _switch_loads(self) -> dict[str, SwitchLoads]:
        """Nhóm đèn, quạt hút, bình nóng lạnh đang có của từng phòng, trừ thứ công tắc kỹ sư thêm đã điều
        khiển."""
        service = self.service
        engine_switches = (":CT", ":CTNL")
        done = {
            target
            for key, device in self.owned.items()
            if device.device_type == "switch" and not any(m in key for m in engine_switches)
            for target in device.controls_device_ids
        }

        def free(key: str) -> bool:
            return device_id_for(service.project_id, key) not in done

        lights: dict[str, list[str]] = {}
        for key, device in self._active(("light",)):
            if free(key):
                lights.setdefault(device.space_id, []).append(key)
        machines: dict[str, dict[str, list[str]]] = {}
        classes = {
            tc: kind for kind in ("quat_hut", "binh_nong_lanh") for tc in service.classes_of(kind)
        }
        for key, device in self._active(("appliance",)):
            kind = classes.get(device.terminal_class_id or "")
            if kind and free(key):
                machines.setdefault(device.space_id, {}).setdefault(kind, []).append(key)
        for item in service.terminal_equipment():
            kind = classes.get(item.terminal_class_id)
            key = point_key(item.equipment_id)
            if kind and key not in self.removed and free(key):
                machines.setdefault(item.space_id, {}).setdefault(kind, []).append(key)
        result = {}
        for space_id in sorted({*lights, *machines}):
            groups = []
            left = list(lights.get(space_id, ()))
            for group in self.rooms.lighting.room(space_id).groups:
                ids = [k for i in group if (k := f"{space_id}:L{i + 1}") in left]
                left = [k for k in left if k not in ids]
                if ids:
                    groups.append(ids)
            if left:  # đèn kỹ sư tự thêm: chung nút đầu tiên
                groups = [[*groups[0], *left], *groups[1:]] if groups else [left]
            own = machines.get(space_id, {})
            result[space_id] = SwitchLoads(
                lights=groups,
                fans=own.get("quat_hut", []),
                fans_with_lights=service.answer(FAN_SWITCH_QUESTION, space_id) == FAN_WITH_LIGHTS,
                heaters=own.get("binh_nong_lanh", []),
            )
        return result


def _position(device: PlacementProposal | PlacedDevice) -> Point3:
    return device.position_m if isinstance(device, PlacedDevice) else device.position


def _code(message: str) -> ErrorCode:
    """Mã lỗi ở đầu thông báo ("PLAYBOOK_MISSING_DATA: …"); không có → thiếu hình học."""
    head = message.partition(":")[0].strip()
    if head in ErrorCode.__members__:
        return ErrorCode(head)
    return (
        ErrorCode.REQUIREMENT_UNPLACED if head == "OUTLET_MIN_COUNT" else ErrorCode.GEOMETRY_MISSING
    )
