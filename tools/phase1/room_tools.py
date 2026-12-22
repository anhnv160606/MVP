"""Thiết bị của từng phòng theo engine (docs/architecture.md §10.9–§10.14): đèn, máy có khối, ổ cắm chung.

``RoomTools`` ghép hình học phòng, snapshot playbook và bản nháp hiện có thành đầu vào của engine rồi đổi
kết quả thành ``PlacementProposal``. Bốn engine chạy chung một lượt ở ``tools/phase1/engine_run.py``;
``seed_devices`` là điểm vào. Không LLM: kỹ sư bổ sung và chỉnh trên mặt bằng (F046, F047).
"""

from __future__ import annotations

import math
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Point3
from contracts.placement import (
    AppliancePlan,
    Orientation,
    OutletCandidates,
    OutletPlan,
    PlacedDevice,
    PlacementProposal,
)
from contracts.playbook import Luminaire
from engines.ceiling import ceiling_host
from engines.devices.appliance_plan import (
    LABEL_PREFIX,
    ApplianceSlot,
    Occupied,
    RoomApplianceInputs,
    appliance_parameters,
    plan_room_appliances,
)
from engines.devices.outlet_candidates import outlet_candidates, outlet_parameters
from engines.devices.outlet_plan import (
    RoomOutletInputs,
    TakenPoint,
    match_room_rule,
    plan_parameters,
    plan_room_outlets,
)
from engines.devices.slots import (
    nearest_wall_ref,
    wall_labels,
    wall_point,
)
from engines.validation.placements import (
    APPLIANCE_PROPERTY,
    OUTLET_PROPERTY,
    SUPPLY_PROPERTY,
    reference_z,
    select_mounting_rule,
)
from tools.phase1.lighting_tools import LightingTools
from tools.phase1.placement_drafts import LUMINAIRE_PROPERTY, PlacementService, device_id_for


class RoomTools:
    def __init__(self, service: PlacementService, lighting: LightingTools | None = None):
        self.service = service
        self.lighting = lighting or LightingTools(service)
        self._outlets: dict[str, OutletCandidates] = {}
        self._plans: dict[str, OutletPlan] = {}
        self._taken: dict[str, list[TakenPoint]] = {}

    def set_taken(self, space_id: str, points: list[TakenPoint]) -> None:
        """Ổ cắm/đầu chờ đã đặt trong phòng (engine thiết bị điện, kỹ sư): ổ chung tránh và đếm chúng."""
        self._taken[space_id] = points
        self._plans.pop(space_id, None)

    # --- ổ cắm chung ------------------------------------------------------------------------------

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
        playbook/hình học → plan rỗng kèm ghi chú."""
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
            taken=self._taken.get(space_id, ()),
        )
        return plan_room_outlets(
            inputs,
            furniture_rules=snapshot.furniture_rules,
            room_rules=snapshot.outlet_room_rules,
            outlet_rules=snapshot.outlet_rules,
            params=params,
        )

    def auto_outlet_proposals(self, space_id: str) -> list[PlacementProposal]:
        """Proposal cho ổ cắm chung engine đặt (``<space_id>:A<n>``)."""
        plan = self.outlet_plan(space_id)
        geometry = self.service.geometry(space_id)
        walls = wall_labels(geometry)
        terminals = {
            t.terminal_class_id: t.load_class_id for t in self.service.snapshot.terminal_classes
        }
        requirements = [r for r in self.service.requirements if r.space_id == space_id]
        result = []
        for outlet in plan.outlets:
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
                    proposed_id=f"{space_id}:{outlet.label}",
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

    def light_proposals(self, space_id: str) -> list[PlacementProposal]:
        """Đèn ``<space_id>:L<n>`` tại lưới tính toán chiếu sáng (M14), gắn trần/sàn trên."""
        lighting, luminaire = self.lighting.room(space_id), self.luminaire(space_id)
        hosts = self.service.ceiling_hosts(space_id)
        if not lighting.points or luminaire is None or not hosts:
            return []
        properties = self.light_properties(space_id)
        geometry = self.service.geometry(space_id)
        return [
            PlacementProposal(
                proposed_id=f"{space_id}:L{i + 1}",
                device_type="light",
                space_id=space_id,
                host_id=ceiling_host(geometry, hosts, point.x, point.y) or hosts[0],
                position=point,
                terminal_class_id=luminaire.terminal_class_id,
                rule_ids=list(lighting.rule_ids),
                properties=dict(properties),
            )
            for i, point in enumerate(lighting.points)
        ]

    # --- điều hòa, bình nóng lạnh, quạt hút, đèn sưởi (F051, M13) --------------------------------------------

    def appliance_proposals(self, space_id: str) -> tuple[list[PlacementProposal], dict[str, str]]:
        """(máy engine đặt, {requirement_id: lý do không đặt được}) cho số máy còn thiếu so với bảng hỏi, sau
        khi trừ máy có sẵn trong IFC và máy kỹ sư thêm/khóa. Dàn nóng đặt riêng (``engine_run``)."""
        service, snapshot = self.service, self.service.snapshot
        if not service.engine_classes:
            return [], {}
        draft = service.payload_of(service.latest())
        removed = set(draft.removed_ids)
        kept = [
            d
            for d in draft.devices
            if d.space_id == space_id
            and d.device_type == "appliance"
            and d.terminal_class_id in service.engine_classes
            and service.engineer_owned(d)
        ]
        kept_ids = {d.proposed_id for d in kept}
        in_ifc = [
            e
            for e in service.ifc_equipment()
            if e.space_id == space_id and e.terminal_class_id in service.engine_classes
        ]
        prefixes = {
            r.terminal_class_id: LABEL_PREFIX[r.kind]
            for r in snapshot.appliance_rules
            if r.kind != "dan_nong"
        }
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
        result: list[PlacementProposal] = []
        if not any(s.emit for s in slots):
            return result, {}
        params, missing = appliance_parameters(snapshot.parameters)
        if missing:
            why = f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu tham số {missing}"
            return result, {s.requirement_id: why for s in slots if s.emit and s.requirement_id}
        plan = self._plan_appliances(space_id, slots, kept, in_ifc, params)
        hosts = service.ceiling_hosts(space_id)
        geometry = service.geometry(space_id)
        floor = geometry.floor_z_m
        unplaced = {u.requirement_id: u.message for u in plan.unplaced if u.requirement_id}
        for item in plan.appliances:
            host = item.host_id or ceiling_host(geometry, hosts, item.x_m, item.y_m)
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
            if item.assumed:
                info["assumed"] = item.assumed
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
        snapshot = self.service.snapshot
        occupied = [
            Occupied(d.terminal_class_id, d.position_m.x, d.position_m.y, d.position_m.z)
            for d in kept
        ]
        occupied += [
            Occupied(e.terminal_class_id, e.position.x, e.position.y, e.position.z) for e in in_ifc
        ]
        return plan_room_appliances(
            self.appliance_inputs(space_id, occupied),
            slots,
            rules=snapshot.appliance_rules,
            furniture_rules=snapshot.furniture_rules,
            params=params,
        )

    def appliance_inputs(self, space_id: str, occupied: list[Occupied]) -> RoomApplianceInputs:
        service, snapshot = self.service, self.service.snapshot
        sizes = {
            tc: rule.size_m
            for tc in service.engine_classes
            if (rule := select_mounting_rule(snapshot.mounting_rules, "appliance", tc, None))
        }
        return RoomApplianceInputs(
            space=service.space(space_id),
            geometry=service.geometry(space_id),
            openings=service.openings(space_id),
            furniture=[f for f in service.furniture() if f.space_id == space_id],
            sizes=sizes,
            storey_walls=service.storey_walls(space_id),
            lights=[(p.x, p.y) for p in self.lighting.room(space_id).points],
            occupied=occupied,
            answers=service.answers,
        )

    def seed_devices(self, request_id: str) -> tuple[int, list[str]]:
        """Chạy bốn engine (đèn, thiết bị điện, ổ cắm chung, công tắc) cho mọi phòng và lưu một version
        (M12, §10.14). Trả (version, ghi chú cho kỹ sư)."""
        from tools.phase1.engine_run import EngineRun

        result = EngineRun(self).run()
        saved = self.service.replace_engine_devices(
            result.proposals, request_id, result.unplaced, result.notes, result.links
        )
        return saved.version, list(dict.fromkeys(n.message for n in result.notes))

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
                and (target.device_type == "outlet" or SUPPLY_PROPERTY in target.properties)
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


__all__ = ["RoomTools", "device_id_for"]
