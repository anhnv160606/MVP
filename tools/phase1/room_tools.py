"""Tool Phase 1 tiết kiệm token (docs/architecture.md §10.7, F040): ``devices_get_room_brief``,
``placement_upsert_room``.

Brief gói yêu cầu bảng hỏi, kết quả chiếu sáng (F038), thiết bị kiến trúc sẽ có điểm chờ (F039) và slot
ứng viên có nhãn ngắn; Agent trả lời bằng danh sách item gọn tham chiếu slot. Tọa độ, host và cao độ do
backend suy ra (quy tắc cao độ playbook), nên Agent không phải đọc hình học hay quy tắc cao độ.

F046: Agent không đặt ổ cắm. Ổ cắm do engine đặt (A*, F045) và kỹ sư thêm/sửa trên mặt bằng; brief
không có slot O*, ổ cắm, yêu cầu loại ổ cắm; ``placement_upsert_room`` từ chối item ``outlet`` và giữ
nguyên ổ kỹ sư đã thêm/khóa. F051: điều hòa, bình nóng lạnh, quạt hút cũng vậy (DH*, NL*, QH*).
"""

from __future__ import annotations

import math
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Point3, Severity, ToolResult
from contracts.placement import (
    AppliancePlan,
    Orientation,
    OutletCandidates,
    OutletPlan,
    PlacedDevice,
    PlacementProposal,
    RoomBrief,
    RoomItem,
    RoomSaveOutput,
)
from contracts.playbook import Luminaire
from engines.devices.appliance_plan import (
    LABEL_PREFIX,
    ApplianceSlot,
    Occupied,
    RoomApplianceInputs,
    appliance_parameters,
    plan_room_appliances,
)
from engines.devices.names import NAME_BASE_PROPERTY
from engines.devices.outlet_candidates import outlet_candidates, outlet_parameters
from engines.devices.outlet_plan import (
    RoomOutletInputs,
    match_room_rule,
    plan_parameters,
    plan_room_outlets,
)
from engines.devices.slots import (
    faces_room,
    layout_parameters,
    nearest_wall_ref,
    opening_labels,
    parse_wall_ref,
    switch_slots,
    wall_labels,
    wall_length,
    wall_point,
)
from engines.terminals.points import serves_of
from engines.textmatch import normalize
from engines.validation.placements import (
    APPLIANCE_PROPERTY,
    OUTLET_PROPERTY,
    reference_z,
    select_mounting_rule,
)
from tools.phase1.lighting_tools import LightingTools
from tools.phase1.placement_drafts import LUMINAIRE_PROPERTY, PlacementService, device_id_for

NOISE_CODES = {ErrorCode.PLAYBOOK_UNVERIFIED}
OUTLET_CONNECTION_PREFIX = "o cam"  # lop_dau_cuoi.diem_dau_noi "Ổ cắm…" (chuẩn hóa không dấu)


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _proposal_from(device: PlacedDevice) -> PlacementProposal:
    """Giữ nguyên thiết bị đã có (kỹ sư khóa) khi lưu lại phòng."""
    return PlacementProposal(
        proposed_id=device.proposed_id,
        name=base if isinstance(base := device.properties.get(NAME_BASE_PROPERTY), str) else None,
        device_type=device.device_type,
        space_id=device.space_id,
        host_id=device.host_id,
        position=device.position_m,
        orientation=device.orientation,
        load_class_id=device.load_class_id,
        terminal_class_id=device.terminal_class_id,
        requirement_id=device.requirement_id,
        rule_ids=list(device.rule_ids),
        properties=dict(device.properties),
    )


class RoomTools:
    def __init__(self, service: PlacementService, lighting: LightingTools | None = None):
        self.service = service
        self.lighting = lighting or LightingTools(service)
        self._slots: dict[str, dict[str, str]] = {}
        self._outlets: dict[str, OutletCandidates] = {}
        self._plans: dict[str, OutletPlan] = {}
        self._notes: dict[str, list[str]] = {}

    # --- slot ------------------------------------------------------------------------------

    def _mounting_z(self, space_id: str, device_type: str, tc: str | None) -> tuple[float, str]:
        rule = select_mounting_rule(
            self.service.snapshot.mounting_rules,
            device_type,
            tc,
            self.service.space(space_id).space_type,
        )
        if rule is None:
            raise ValueError(
                f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu quy tắc cao độ cho {device_type}"
            )
        z = reference_z(rule, self.service.geometry(space_id))
        if z is None:
            raise ValueError(f"{ErrorCode.GEOMETRY_MISSING}: phòng không có trần/sàn trên")
        return z, rule.mounting

    def slots(self, space_id: str) -> dict[str, str]:
        if space_id in self._slots:
            return self._slots[space_id]
        geometry = self.service.geometry(space_id)
        openings = self.service.openings(space_id)
        params, missing = layout_parameters(self.service.snapshot.parameters)
        notes: list[str] = []
        slots: dict[str, str] = {}
        if not geometry.walls:
            notes.append(
                f"{ErrorCode.GEOMETRY_MISSING}: không đọc được tường của phòng → không có slot S*/O*"
                " (đặt theo wall/host + pos nếu cần)"
            )
        elif missing:
            notes.append(f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu tham số bố trí {missing}")
        else:
            slots.update(switch_slots(geometry, openings, params))
        if geometry.walls:
            try:
                outlets = self.outlet_candidates(space_id)
                slots.update({c.label: c.wall_ref for c in outlets.kept})
            except ValueError as error:
                notes.append(str(error))
        for i, _point in enumerate(self.lighting.room(space_id).points):
            slots[f"L{i + 1}"] = "ceiling"
        self._slots[space_id] = slots
        self._notes[space_id] = notes
        return slots

    def outlet_candidates(self, space_id: str) -> OutletCandidates:
        """Ứng viên ổ cắm của phòng (F044, §10.9): giữ + bị loại kèm lý do. ValueError khi thiếu
        tham số/quy tắc cao độ playbook hoặc hình học."""
        if space_id in self._outlets:
            return self._outlets[space_id]
        params, missing = outlet_parameters(self.service.snapshot.parameters)
        if missing:
            raise ValueError(
                f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu tham số ứng viên ổ cắm {missing}"
            )
        z, _ = self._mounting_z(space_id, "outlet", None)
        rule = select_mounting_rule(self.service.snapshot.mounting_rules, "outlet", None, None)
        top = z + (rule.size_m.height_m / 2 if rule else 0.0)
        equipment = [
            (e.name or "thiet_bi", e.position)
            for e in self.service.ifc_equipment()
            if e.space_id == space_id
        ]
        result = outlet_candidates(
            self.service.geometry(space_id), self.service.openings(space_id), params, top, equipment
        )
        self._outlets[space_id] = result
        return result

    def outlet_plan(self, space_id: str) -> OutletPlan:
        """Ổ cắm engine đặt theo nội thất + quy tắc phòng (F045, §10.10), cache theo phòng. Thiếu
        playbook/hình học → plan rỗng kèm ghi chú (Agent đặt bằng slot O* như F044)."""
        if space_id in self._plans:
            return self._plans[space_id]
        snapshot = self.service.snapshot
        space = self.service.space(space_id)
        empty = OutletPlan(space_id=space_id, room_rule_id=None, min_count=0, target_count=0)
        params, missing = plan_parameters(snapshot.parameters, snapshot.furniture_rules)
        if not snapshot.outlet_room_rules:
            plan = empty.model_copy(
                update={
                    "notes": [
                        f"{ErrorCode.PLAYBOOK_MISSING_DATA}: playbook chưa có quy_tac_o_cam_phong"
                        " → không tự đặt ổ cắm"
                    ]
                }
            )
        elif missing:
            plan = empty.model_copy(
                update={
                    "notes": [f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu tham số ổ cắm {missing}"]
                }
            )
        else:
            try:
                plan = self._plan(space_id, space, params)
            except ValueError as error:
                plan = empty.model_copy(update={"notes": [str(error)]})
        self._plans[space_id] = plan
        return plan

    def _plan(self, space_id: str, space: Any, params: dict[str, float]) -> OutletPlan:
        snapshot = self.service.snapshot
        geometry = self.service.geometry(space_id)
        room_rule = match_room_rule(space, snapshot.outlet_room_rules)
        tc = room_rule.terminal_class_id if room_rule else None
        z, _ = self._mounting_z(space_id, "outlet", tc)
        rule = select_mounting_rule(snapshot.mounting_rules, "outlet", tc, space.space_type)
        equipment = [e for e in self.service.ifc_equipment() if e.space_id == space_id]
        inputs = RoomOutletInputs(
            space=space,
            geometry=geometry,
            openings=self.service.openings(space_id),
            furniture=[f for f in self.service.furniture() if f.space_id == space_id],
            candidates=self.outlet_candidates(space_id) if geometry.walls else OutletCandidates(),
            default_height_m=round(z - geometry.floor_z_m, 3),
            outlet_half_height_m=rule.size_m.height_m / 2 if rule else 0.0,
            equipment=[(e.name or "thiet_bi", e.position) for e in equipment],
            served_ids=frozenset(e.equipment_id for e in equipment),
        )
        return plan_room_outlets(
            inputs,
            furniture_rules=snapshot.furniture_rules,
            room_rules=snapshot.outlet_room_rules,
            outlet_rules=snapshot.outlet_rules,
            params=params,
        )

    def auto_outlet_proposals(
        self, space_id: str, skip: list[str] | None = None
    ) -> list[PlacementProposal]:
        """Proposal cho ổ cắm engine đặt (trừ nhãn trong ``skip``). Ổ đã bị kỹ sư khóa giữ nguyên."""
        plan = self.outlet_plan(space_id)
        geometry = self.service.geometry(space_id)
        walls = wall_labels(geometry)
        terminals = {
            t.terminal_class_id: t.load_class_id for t in self.service.snapshot.terminal_classes
        }
        requirements = [r for r in self.service.requirements if r.space_id == space_id]
        existing = {
            d.proposed_id: d
            for d in self.service.payload_of(self.service.latest()).devices
            if d.space_id == space_id
        }
        unknown = sorted(set(skip or ()) - {o.label for o in plan.outlets})
        if unknown:
            raise ValueError(f"skip_outlets: không có ổ {unknown} trong outlets_auto")
        result = []
        for outlet in plan.outlets:
            if outlet.label in set(skip or ()):
                continue
            key = f"{space_id}:{outlet.label}"
            old = existing.get(key)
            if old is not None and old.meta.locked_fields:
                result.append(_proposal_from(old))
                continue
            label, _, _at = outlet.wall_ref.partition("@")
            wall = walls[label]
            yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x))
            load = terminals.get(outlet.terminal_class_id or "")
            requirement = next((r for r in requirements if load and r.load_class_id == load), None)
            info: dict[str, JsonValue] = {
                "rule": outlet.rule_id,
                "purpose": outlet.purpose,
                "socket": outlet.socket,
                "waterproof": outlet.waterproof,
                "shutter": outlet.shutter,
                "dedicated": outlet.dedicated_circuit,
                "furniture": outlet.furniture_id,
                "room_rule": plan.room_rule_id,
            }
            result.append(
                PlacementProposal(
                    proposed_id=key,
                    device_type="outlet",
                    space_id=space_id,
                    host_id=wall.wall_id,
                    position=Point3(
                        x=outlet.x_m, y=outlet.y_m, z=round(geometry.floor_z_m + outlet.height_m, 3)
                    ),
                    orientation=Orientation(yaw_deg=round(yaw % 360, 1)),
                    terminal_class_id=outlet.terminal_class_id,
                    requirement_id=requirement.requirement_id if requirement else None,
                    rule_ids=[r for r in (outlet.rule_id, plan.room_rule_id) if r],
                    properties={OUTLET_PROPERTY: info},
                )
            )
        return result

    def _wall_position(
        self, space_id: str, ref: str, device_type: str, tc: str | None
    ) -> tuple[str, Point3, float]:
        label, at = parse_wall_ref(ref)
        geometry = self.service.geometry(space_id)
        walls = wall_labels(geometry)
        if label not in walls:
            raise ValueError(f"Không có tường {label} trong phòng (có {sorted(walls)})")
        wall = walls[label]
        if not 0 <= at <= wall_length(wall) + 1e-6:
            raise ValueError(f"{ref}: vị trí ngoài chiều dài tường {wall_length(wall):.2f} m")
        if not faces_room(geometry, wall, at):
            raise ValueError(f"{ref}: đoạn tường này không giáp phòng (chọn vị trí khác)")
        z, mounting = self._mounting_z(space_id, device_type, tc)
        if mounting == "tran":
            raise ValueError(f"{device_type} gắn trần: dùng slot L* hoặc host + pos")
        yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x)) % 360
        return wall.wall_id, wall_point(geometry, wall, at, z), round(yaw, 1)

    # --- đèn (F041) ------------------------------------------------------------------------

    def luminaire(self, space_id: str) -> Luminaire | None:
        """Đèn của tiêu chuẩn chiếu sáng phòng trong snapshot (None nếu phòng không tính)."""
        luminaire_id = self.lighting.room(space_id).luminaire_id
        return next(
            (x for x in self.service.snapshot.luminaires if x.luminaire_id == luminaire_id), None
        )

    def light_properties(self, space_id: str) -> dict[str, JsonValue]:
        """``properties.luminaire`` gắn vào đèn: mã/tên/công suất/quang thông và tiêu chuẩn phòng."""
        lighting = self.lighting.room(space_id)
        luminaire = self.luminaire(space_id)
        if luminaire is None:
            return {}
        return {
            LUMINAIRE_PROPERTY: {
                "id": luminaire.luminaire_id,
                "name": luminaire.name,
                "power_w": luminaire.power_w,
                "flux_lm": luminaire.flux_lm,
                "standard_id": lighting.standard_id,
                "required_lux": lighting.required_lux,
            }
        }

    def light_issues(self, space_id: str) -> list[str]:
        """Đèn của phòng chưa nối được lớp đầu cuối → không có lớp tải/nhóm mạch ở Phase 2."""
        luminaire = self.luminaire(space_id)
        if luminaire is None or not self.lighting.room(space_id).points:
            return []
        terminals = {t.terminal_class_id for t in self.service.snapshot.terminal_classes}
        if luminaire.terminal_class_id in terminals:
            return []
        return [
            f"{ErrorCode.PLAYBOOK_MISSING_DATA}: đèn {luminaire.luminaire_id} chưa có lớp đầu cuối"
            " hợp lệ (den_chieu_sang.ma_lop_dau_cuoi)"
        ]

    # --- brief -----------------------------------------------------------------------------

    def brief(self, space_id: str) -> RoomBrief:
        service = self.service
        space = service.space(space_id)
        geometry = service.geometry(space_id)
        slots = self.slots(space_id)
        lighting = self.lighting.room(space_id)
        walls: dict[str, list[JsonValue]] = {
            label: [_r(wall_length(w)), bool(w.is_external)]
            for label, w in wall_labels(geometry).items()
        }
        openings = {
            label: f"{wall}@{a:.2f}-{b:.2f}"
            for label, (_o, wall, (a, b)) in opening_labels(
                geometry, service.openings(space_id)
            ).items()
        }
        light: dict[str, JsonValue] = {
            "std": lighting.standard_id,
            "lux": lighting.required_lux,
            "lum": lighting.luminaire_id,
            "n": lighting.luminaire_count,
            "E": lighting.achieved_lux,
            "lpd": lighting.lpd_w_m2,
            "lpd_max": lighting.lpd_max_w_m2,
        }
        warnings = sorted({str(i.code) for i in lighting.issues if i.code not in NOISE_CODES})
        if warnings:
            light["warn"] = warnings  # type: ignore[assignment]
        terminals = service.snapshot.terminal_classes
        engine_reqs = self.engine_requirement_ids(space_id)
        requirements: list[dict[str, JsonValue]] = []
        for req in service.requirements:
            if req.space_id != space_id or req.requirement_id in engine_reqs:
                continue  # F046, F051: engine/kỹ sư xử lý
            item: dict[str, JsonValue] = {"req": req.requirement_id, "load": req.load_class_id}
            item["n"] = req.count
            if req.p_w is not None:
                item["p_w"] = req.p_w
            tc = sorted(
                t.terminal_class_id for t in terminals if t.load_class_id == req.load_class_id
            )
            if tc:
                item["tc"] = tc[0]
            if req.hint:
                item["hint"] = req.hint
            requirements.append(item)
        equipment: list[dict[str, JsonValue]] = [
            {"name": e.name, "tc": e.terminal_class_id}
            for e in service.ifc_equipment()
            if e.space_id == space_id
        ]
        existing: list[dict[str, JsonValue]] = []
        for device in service.payload_of(service.latest()).devices:
            if device.space_id != space_id or serves_of(device) or service.is_engine_device(device):
                continue
            entry: dict[str, JsonValue] = {"id": device.proposed_id, "type": device.device_type}
            if device.meta.locked_fields:
                entry["locked"] = list(device.meta.locked_fields)
            existing.append(entry)
        return RoomBrief(
            space_id=space_id,
            name=space.long_name or space.name,
            type=space.space_type,
            area_m2=round(space.area_m2 or lighting.area_m2, 2),
            floor_z=round(geometry.floor_z_m, 3),
            ceiling_z=_r(geometry.ceiling_z_m or geometry.slab_above_bottom_z_m, 3),
            walls=walls,
            openings=openings,
            lighting=light,
            slots={k: v for k, v in slots.items() if not k.startswith("O")},
            requirements=requirements,
            ifc_equipment=equipment,
            existing=existing,
            notes=[*self._notes.get(space_id, []), *self.light_issues(space_id)],
        )

    def devices_get_room_brief(self, space_id: str) -> ToolResult[RoomBrief]:
        """Compact brief of ONE room for placing lights, switches and the remaining fixed appliances (outlets, air conditioners, water heaters and exhaust fans are placed by the engine and the engineer, never by you): walls W1.. [length_m, external], doors D*/windows N* as "W2@from-to" (metres from wall start), lighting result (required lux, luminaire, n, achieved E, W/m²), candidate slots (S* switches beside doors, L* ceiling lights from the lighting calculation), questionnaire requirements of the room left for you (req, load class, count, suggested terminal class tc), architectural equipment that gets an automatic terminal point, your devices already in the draft (locked fields)."""
        return ToolResult[RoomBrief](status="ok", data=self.brief(space_id))

    # --- lưu một phòng ---------------------------------------------------------------------

    def proposals(self, space_id: str, items: list[RoomItem]) -> list[PlacementProposal]:
        slots = self.slots(space_id)
        lighting = self.lighting.room(space_id)
        hosts = self.service.ceiling_hosts(space_id)
        resolved: list[tuple[RoomItem, str]] = []
        for item in items:
            key = item.id or (
                f"{space_id}:{item.slot or item.wall}" if item.slot or item.wall else None
            )
            if key is None:
                raise ValueError("Item cần slot, wall hoặc id (khi dùng host + pos)")
            resolved.append((item, key))
        lights = {
            ref: key
            for item, key in resolved
            if item.type == "light"
            for ref in (item.id, item.slot, key)
            if ref
        }
        luminaire = self.luminaire(space_id)
        light_props = self.light_properties(space_id)
        result = []
        for item, key in resolved:
            host: str | None
            yaw = item.yaw
            if item.pos is not None:
                if item.host is None:
                    raise ValueError(f"{key}: pos cần host")
                host = item.host
                position = Point3(x=item.pos[0], y=item.pos[1], z=item.pos[2])
            elif item.slot is not None:
                if item.slot not in slots:
                    raise ValueError(f"Không có slot {item.slot} (gọi devices_get_room_brief)")
                if item.slot.startswith("L"):
                    if not hosts:
                        raise ValueError(
                            f"{ErrorCode.GEOMETRY_MISSING}: phòng không có trần/sàn trên"
                        )
                    host = hosts[0]
                    position = lighting.points[int(item.slot[1:]) - 1]
                else:
                    host, position, wall_yaw = self._wall_position(
                        space_id, slots[item.slot], item.type, item.tc
                    )
                    yaw = wall_yaw if yaw is None else yaw
            elif item.wall is not None:
                host, position, wall_yaw = self._wall_position(
                    space_id, item.wall, item.type, item.tc
                )
                yaw = wall_yaw if yaw is None else yaw
            else:
                raise ValueError(f"{key}: cần slot, wall hoặc host + pos")
            controls: list[str] = []
            if item.type == "switch":
                refs = item.ctl if item.ctl is not None else sorted(set(lights.values()))
                controls = [lights.get(ref, ref) for ref in refs]
            tc, rule_ids, properties = item.tc, [], {}
            if item.type == "light":  # F041: đèn mang kết quả tính toán chiếu sáng của phòng
                tc = tc or (luminaire.terminal_class_id if luminaire else None)
                rule_ids, properties = list(lighting.rule_ids), dict(light_props)
            result.append(
                PlacementProposal(
                    proposed_id=key,
                    device_type=item.type,
                    space_id=space_id,
                    host_id=host,
                    position=position,
                    orientation=Orientation(yaw_deg=yaw or 0.0),
                    load_class_id=item.load,
                    terminal_class_id=tc,
                    requirement_id=item.req,
                    name=item.name,
                    controls=controls,
                    rule_ids=rule_ids,
                    properties=properties,
                )
            )
        return result

    def outlet_requirement_ids(self, space_id: str | None = None) -> set[str]:
        """Yêu cầu bảng hỏi loại ổ cắm (F046) của một phòng (None: mọi phòng): mọi lớp đầu cuối của
        lớp tải đều có điểm đấu nối "Ổ cắm…". Engine/kỹ sư xử lý, không đưa cho Agent."""
        by_load: dict[str, list[str]] = {}
        for t in self.service.snapshot.terminal_classes:
            by_load.setdefault(t.load_class_id, []).append(normalize(t.connection_point))
        return {
            r.requirement_id
            for r in self.service.requirements
            if (space_id is None or r.space_id == space_id)
            and by_load.get(r.load_class_id)
            and all(c.startswith(OUTLET_CONNECTION_PREFIX) for c in by_load[r.load_class_id])
        }

    def engine_requirement_ids(self, space_id: str | None = None) -> set[str]:
        """Yêu cầu bảng hỏi engine/kỹ sư xử lý, không đưa cho Agent: loại ổ cắm (F046) và điều hòa, bình
        nóng lạnh, quạt hút (F051)."""
        loads = self.service.engine_load_classes()
        return self.outlet_requirement_ids(space_id) | {
            r.requirement_id
            for r in self.service.requirements
            if (space_id is None or r.space_id == space_id) and r.load_class_id in loads
        }

    # --- điều hòa, bình nóng lạnh, quạt hút (F051) --------------------------------------------

    def _locked_appliances(self, space_id: str) -> list[PlacedDevice]:
        """Điều hòa/bình nóng lạnh/quạt hút kỹ sư đã thêm hoặc khóa."""
        return [
            d
            for d in self.service.payload_of(self.service.latest()).devices
            if d.space_id == space_id
            and d.device_type == "appliance"
            and self.service.is_engine_device(d)
            and (d.meta.origin == "engineer" or d.meta.locked_fields)
        ]

    def appliance_proposals(self, space_id: str) -> tuple[list[PlacementProposal], dict[str, str]]:
        """(thiết bị của phòng, {requirement_id: lý do không đặt được}). Gồm thiết bị kỹ sư thêm/khóa (giữ
        nguyên) và phần engine đặt cho số máy còn thiếu so với bảng hỏi, sau khi trừ máy có sẵn trong IFC."""
        service, snapshot = self.service, self.service.snapshot
        if not service.engine_classes:
            return [], {}
        draft = service.payload_of(service.latest())
        removed = set(draft.removed_ids)
        kept = self._locked_appliances(space_id)
        kept_ids = {d.proposed_id for d in kept}
        in_ifc = [
            e
            for e in service.ifc_equipment()
            if e.space_id == space_id and e.terminal_class_id in service.engine_classes
        ]
        prefixes = {r.terminal_class_id: LABEL_PREFIX[r.kind] for r in snapshot.appliance_rules}
        slots: list[ApplianceSlot] = []
        for tc, prefix in sorted(prefixes.items()):
            units = service.requirement_units(space_id, tc)
            units = units[sum(1 for e in in_ifc if e.terminal_class_id == tc) :]
            ids = [f"{space_id}:{prefix}{i + 1}" for i in range(len(units))]
            # Máy kỹ sư tự thêm (K*) có liên kết bảng hỏi thay cho một máy engine đặt.
            added = sum(
                1
                for d in kept
                if d.terminal_class_id == tc and d.proposed_id not in ids and d.requirement_id
            )
            remaining = len(units) - added - sum(1 for i in ids if i in kept_ids)
            for key, requirement_id in zip(ids, units, strict=True):
                if key in kept_ids:
                    continue
                emit = key not in removed and remaining > 0
                if not emit and key not in removed:
                    continue
                remaining -= int(emit)
                slots.append(ApplianceSlot(key.rpartition(":")[2], tc, requirement_id, emit))
        result = [_proposal_from(d) for d in kept]
        if not any(s.emit for s in slots):
            return result, {}
        params, missing = appliance_parameters(snapshot.parameters)
        if missing:
            why = f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu tham số {missing}"
            return result, {s.requirement_id: why for s in slots if s.emit and s.requirement_id}
        plan = self._plan_appliances(space_id, slots, kept, in_ifc, params)
        hosts = service.ceiling_hosts(space_id)
        floor = service.geometry(space_id).floor_z_m
        unplaced = {u.requirement_id: u.message for u in plan.unplaced if u.requirement_id}
        for item in plan.appliances:
            host = item.host_id or (hosts[0] if hosts else None)
            if host is None:
                if item.requirement_id:
                    unplaced[item.requirement_id] = "phòng không có trần/sàn trên"
                continue
            info: dict[str, JsonValue] = {
                "rule": item.rule_id,
                "kind": item.kind,
                "wall_ref": item.wall_ref,
                "terminal_offset_m": item.terminal_offset_m,
                "terminal_direction": list(item.terminal_direction),
            }
            result.append(
                PlacementProposal(
                    proposed_id=f"{space_id}:{item.label}",
                    name=item.name,
                    device_type="appliance",
                    space_id=space_id,
                    host_id=host,
                    position=Point3(x=item.x_m, y=item.y_m, z=round(floor + item.height_m, 3)),
                    orientation=Orientation(yaw_deg=item.yaw_deg),
                    terminal_class_id=item.terminal_class_id,
                    requirement_id=item.requirement_id,
                    rule_ids=[item.rule_id],
                    properties={APPLIANCE_PROPERTY: info},
                )
            )
        return result, unplaced

    def _plan_appliances(
        self,
        space_id: str,
        slots: list[ApplianceSlot],
        kept: list[PlacedDevice],
        in_ifc: list[Any],
        params: dict[str, float],
    ) -> AppliancePlan:
        service, snapshot = self.service, self.service.snapshot
        space = service.space(space_id)
        sizes = {
            tc: rule.size_m
            for tc in service.engine_classes
            if (rule := select_mounting_rule(snapshot.mounting_rules, "appliance", tc, None))
        }
        occupied = [
            Occupied(d.terminal_class_id, d.position_m.x, d.position_m.y, d.position_m.z)
            for d in kept
        ]
        occupied += [
            Occupied(e.terminal_class_id, e.position.x, e.position.y, e.position.z) for e in in_ifc
        ]
        return plan_room_appliances(
            RoomApplianceInputs(
                space=space,
                geometry=service.geometry(space_id),
                openings=service.openings(space_id),
                furniture=[f for f in service.furniture() if f.space_id == space_id],
                sizes=sizes,
                storey_walls=service.storey_walls(space_id),
                lights=[(p.x, p.y) for p in self.lighting.room(space_id).points],
                occupied=occupied,
                answers=service.answers,
            ),
            slots,
            rules=snapshot.appliance_rules,
            furniture_rules=snapshot.furniture_rules,
            params=params,
        )

    def kept_appliances(self, space_id: str) -> list[PlacementProposal]:
        """Điều hòa/bình nóng lạnh/quạt hút đang có trong draft: giữ nguyên khi Agent lưu lại phòng."""
        return [
            _proposal_from(d)
            for d in self.service.payload_of(self.service.latest()).devices
            if d.space_id == space_id
            and d.device_type == "appliance"
            and self.service.is_engine_device(d)
        ]

    def kept_outlets(self, space_id: str) -> list[PlacementProposal]:
        """Ổ cắm kỹ sư đã thêm hoặc khóa trong draft (F046): giữ nguyên khi Agent lưu lại phòng."""
        return [
            _proposal_from(d)
            for d in self.service.payload_of(self.service.latest()).devices
            if d.space_id == space_id
            and d.device_type == "outlet"
            and (d.meta.origin == "engineer" or d.meta.locked_fields)
        ]

    def seed_devices(self, request_id: str) -> tuple[int, list[str]]:
        """Lưu thiết bị engine đặt cho MỌI phòng trước khi Agent chạy, một version: ổ cắm A* (F046), điều
        hòa DH*, bình nóng lạnh NL*, quạt hút QH* (F051) + thiết bị cùng loại kỹ sư thêm/khóa; thiết bị cùng
        loại do Agent đặt ở draft cũ bị bỏ. Trả (version, ghi chú phòng lỗi)."""
        proposals: list[PlacementProposal] = []
        unplaced: dict[str, str] = {}
        notes: list[str] = []
        for space in sorted(self.service.spaces(), key=lambda s: s.space_id):
            try:
                auto = self.auto_outlet_proposals(space.space_id)
            except ValueError as error:
                notes.append(f"{space.space_id}: {error}")
                auto = []
            taken = {p.proposed_id for p in auto}
            kept = [p for p in self.kept_outlets(space.space_id) if p.proposed_id not in taken]
            proposals += [*auto, *kept]
            try:
                appliances, reasons = self.appliance_proposals(space.space_id)
            except ValueError as error:
                notes.append(f"{space.space_id}: {error}")
                appliances = [_proposal_from(d) for d in self._locked_appliances(space.space_id)]
                reasons = {
                    r.requirement_id: str(error)
                    for r in self.service.requirements
                    if r.space_id == space.space_id
                    and r.load_class_id in self.service.engine_load_classes()
                }
            proposals += appliances
            unplaced |= reasons
        saved = self.service.replace_engine_devices(proposals, request_id, unplaced)
        return saved.version, notes

    def engineer_outlet(
        self, space_id: str, x: float, y: float, proposed_id: str | None = None
    ) -> PlacementProposal:
        """Ổ cắm kỹ sư bấm thêm trên mặt bằng (F046): bắt vào mặt tường giáp phòng gần nhất, cao độ
        và lớp đầu cuối theo quy tắc ổ cắm của phòng (cao độ ổ bổ sung, không có → quy tắc cao độ
        lắp đặt). ``proposed_id`` mặc định ``<space_id>:K<n>`` (n kế tiếp)."""
        service = self.service
        space = service.space(space_id)
        geometry = service.geometry(space_id)
        found = nearest_wall_ref(geometry, x, y)
        if found is None:
            raise ValueError(
                f"{ErrorCode.GEOMETRY_MISSING}: phòng {space_id} không có tường giáp phòng"
            )
        label, at = found
        wall = wall_labels(geometry)[label]
        room_rule = match_room_rule(space, service.snapshot.outlet_room_rules)
        tc = room_rule.terminal_class_id if room_rule else None
        z, _ = self._mounting_z(space_id, "outlet", tc)
        height = (
            room_rule.fill_height_m if room_rule and room_rule.fill_height_m is not None else None
        )
        if height is not None:
            z = geometry.floor_z_m + height
        params = service.snapshot.parameters
        shutter = params.get("BO_TRI_O_CAM_MAN_CHE_DUOI_M")
        if proposed_id is None:
            used = {d.proposed_id for d in service.payload_of(service.latest()).devices}
            n = 1
            while f"{space_id}:K{n}" in used:
                n += 1
            proposed_id = f"{space_id}:K{n}"
        yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x))
        info: dict[str, JsonValue] = {
            "rule": None,
            "purpose": "ky_su",
            "socket": "doi",
            "waterproof": bool(room_rule and room_rule.waterproof),
            "shutter": bool(
                shutter
                and shutter.value_num is not None
                and z - geometry.floor_z_m < shutter.value_num
            ),
            "dedicated": False,
            "furniture": None,
            "room_rule": room_rule.rule_id if room_rule else None,
            "wall_ref": f"{label}@{at:.2f}",
        }
        return PlacementProposal(
            proposed_id=proposed_id,
            device_type="outlet",
            space_id=space_id,
            host_id=wall.wall_id,
            position=wall_point(geometry, wall, at, z),
            orientation=Orientation(yaw_deg=round(yaw % 360, 1)),
            terminal_class_id=tc,
            rule_ids=[room_rule.rule_id] if room_rule else [],
            properties={OUTLET_PROPERTY: info},
        )

    def engineer_operations(self, operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Chuẩn hóa thao tác kỹ sư trên mặt bằng (F046) trước ``PlacementService.modify``:
        - ``add`` ổ cắm dạng gọn ``{"device_type": "outlet", "space_id", "point": {"x", "y"}}`` →
          proposal đầy đủ (``engineer_outlet``: bắt vào tường gần nhất, cao độ theo playbook);
        - ``set position_m`` của ổ cắm → bắt vào mặt tường gần nhất của phòng (giữ cao độ) và cập nhật
          ``host_id``. Thao tác khác giữ nguyên."""
        devices = {d.device_id: d for d in self.service.payload_of(self.service.latest()).devices}
        result: list[dict[str, Any]] = []
        for op in operations:
            value = op.get("value")
            if (
                op.get("op") == "add"
                and isinstance(value, dict)
                and "point" in value
                and value.get("device_type", "outlet") == "outlet"
            ):
                point = value["point"]
                proposal = self.engineer_outlet(
                    str(value["space_id"]),
                    float(point["x"]),
                    float(point["y"]),
                    value.get("proposed_id"),
                )
                if value.get("name"):
                    proposal = proposal.model_copy(update={"name": str(value["name"])})
                result.append({**op, "value": proposal.model_dump(mode="json")})
                continue
            target = devices.get(str(op.get("entity_id") or ""))
            if (
                op.get("op") == "set"
                and op.get("path") == "position_m"
                and target is not None
                and target.device_type == "outlet"
                and isinstance(value, dict)
            ):
                geometry = self.service.geometry(target.space_id)
                found = nearest_wall_ref(geometry, float(value["x"]), float(value["y"]))
                if found is not None:
                    label, at = found
                    wall = wall_labels(geometry)[label]
                    z = float(value.get("z", target.position_m.z))
                    snapped = wall_point(geometry, wall, at, z)
                    result.append({**op, "value": snapped.model_dump(mode="json")})
                    if wall.wall_id != target.host_id:
                        result.append({**op, "path": "host_id", "value": wall.wall_id})
                    continue
            result.append(op)
        return result

    def save_room(
        self,
        space_id: str,
        items: list[RoomItem] | list[dict[str, Any]],
        request_id: str,
        *,
        auto_outlets: bool = True,
        skip_outlets: list[str] | None = None,
        allow_outlets: bool = False,
    ) -> ToolResult[RoomSaveOutput]:
        """Lưu thiết bị của MỘT phòng. ``auto_outlets``: kèm ổ engine đặt (A*, F045) trừ ``skip_outlets``;
        ổ kỹ sư thêm/khóa luôn được giữ (F046). ``allow_outlets=False`` (Agent): item ``outlet`` bị từ
        chối; test/công cụ nội bộ có thể bật để đặt ổ theo slot O* như F044."""
        parsed = [RoomItem.model_validate(i) for i in items]
        managed = self.service.engine_classes
        engine_reqs = self.engine_requirement_ids(space_id)
        if not allow_outlets and any(
            i.type == "appliance"
            and (i.tc in managed or (i.req is not None and i.req in engine_reqs))
            for i in parsed
        ):
            raise ValueError(
                "Điều hòa, bình nóng lạnh, quạt hút do engine đặt theo quy tắc hình học và kỹ sư chỉnh"
                " trên mặt bằng; bỏ các item này"
            )
        if not allow_outlets and any(i.type == "outlet" for i in parsed):
            raise ValueError(
                "Ổ cắm do engine đặt theo nội thất/quy tắc phòng và kỹ sư bổ sung trên mặt bằng;"
                " bỏ item type=outlet"
            )
        proposals = self.proposals(space_id, parsed)
        taken = {p.proposed_id for p in proposals}
        if auto_outlets:  # F045: ổ cắm engine đặt
            auto = self.auto_outlet_proposals(space_id, skip_outlets)
            proposals += [p for p in auto if p.proposed_id not in taken]
            taken |= {p.proposed_id for p in auto}
        kept = [*self.kept_outlets(space_id), *self.kept_appliances(space_id)]
        proposals += [p for p in kept if p.proposed_id not in taken]
        saved = self.service.upsert_room(space_id, proposals, request_id)
        devices = self.service.payload_of(self.service.latest()).devices
        room = {d.device_id: d for d in devices if d.space_id == space_id}
        names = {d.device_id: d.proposed_id for d in devices}
        requirement_ids = {
            r.requirement_id for r in self.service.requirements if r.space_id == space_id
        }
        if allow_outlets:
            engine_reqs = set()
        engine_ids = {d.device_id for d in room.values() if self.service.is_engine_device(d)}
        engine_ids |= {d.device_id for d in room.values() if serves_of(d) in engine_ids}
        issues: list[dict[str, JsonValue]] = []
        unverified = 0
        elsewhere = 0
        for issue in saved.validation.issues:
            if issue.code in NOISE_CODES:
                unverified += 1
                continue
            in_room = issue.entity_id in room or issue.data.get("requirement_id") in requirement_ids
            if issue.entity_type == "equipment" and issue.entity_id in room:
                in_room = True
            if not in_room:
                if issue.severity == Severity.ERROR:
                    elsewhere += 1
                continue
            if issue.severity == Severity.INFO:
                continue
            if not allow_outlets and (
                issue.entity_id in engine_ids or issue.data.get("requirement_id") in engine_reqs
            ):
                continue  # F046, F051: việc của engine/kỹ sư
            issues.append(
                {
                    "code": str(issue.code),
                    "sev": str(issue.severity),
                    "id": names.get(issue.entity_id or "", issue.entity_id),
                    "msg": issue.message,
                }
            )
        output = RoomSaveOutput(
            plan_id=saved.plan_id,
            version=saved.version,
            room_devices=sum(1 for d in room.values() if not serves_of(d)),
            terminal_points=sum(1 for d in room.values() if serves_of(d)),
            valid=saved.validation.valid,
            errors_elsewhere=elsewhere,
            issues=issues,
            unverified_rules=unverified,
        )
        return ToolResult[RoomSaveOutput](status="ok", data=output)

    def placement_upsert_room(
        self, space_id: str, items: list[RoomItem], request_id: str
    ) -> ToolResult[RoomSaveOutput]:
        """Save the lights, switches and fixed appliances of ONE room as the next draft version; other rooms are kept. items replace the room's previous lights/switches/appliances (missing = removed). Item: {type: light|switch|appliance|junction_box|..., slot (from brief) | wall "W2@1.25" | host+pos [x,y,z], id?, tc? (terminal class, required for appliance), req? (requirement id), load?, ctl? (switch: light ids/slots; default all lights saved in this call)}. Do NOT send outlets, air conditioners, water heaters or exhaust fans (rejected): the engine and the engineer place them and they are kept automatically. Height, host and coordinates come from playbook rules. Fixed appliances get a terminal point automatically. Engineer-locked devices must be kept unchanged (LOCK_CONFLICT). Returns only this room's issues."""
        return self.save_room(space_id, items, request_id)

    def tools(self) -> list[Any]:
        return [self.devices_get_room_brief, self.placement_upsert_room]


__all__ = ["RoomTools", "device_id_for"]
