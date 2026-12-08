"""Tool Phase 1 tiết kiệm token (docs/architecture.md §10.7, F040): ``devices_get_room_brief``,
``placement_upsert_room``.

Brief gói yêu cầu bảng hỏi, kết quả chiếu sáng (F038), thiết bị kiến trúc sẽ có điểm chờ (F039) và slot
ứng viên có nhãn ngắn; Agent trả lời bằng danh sách item gọn tham chiếu slot. Tọa độ, host và cao độ do
backend suy ra (quy tắc cao độ playbook), nên Agent không phải đọc hình học hay quy tắc cao độ.
"""

from __future__ import annotations

import math
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Point3, Severity, ToolResult
from contracts.placement import (
    Orientation,
    OutletCandidates,
    PlacementProposal,
    RoomBrief,
    RoomItem,
    RoomSaveOutput,
)
from contracts.playbook import Luminaire
from engines.devices.outlet_candidates import outlet_candidates, outlet_parameters
from engines.devices.slots import (
    faces_room,
    layout_parameters,
    opening_labels,
    parse_wall_ref,
    switch_slots,
    wall_labels,
    wall_length,
    wall_point,
)
from engines.terminals.points import serves_of
from engines.validation.placements import reference_z, select_mounting_rule
from tools.phase1.lighting_tools import LightingTools
from tools.phase1.placement_drafts import LUMINAIRE_PROPERTY, PlacementService, device_id_for

NOISE_CODES = {ErrorCode.PLAYBOOK_UNVERIFIED}


def _r(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


class RoomTools:
    def __init__(self, service: PlacementService, lighting: LightingTools | None = None):
        self.service = service
        self.lighting = lighting or LightingTools(service)
        self._slots: dict[str, dict[str, str]] = {}
        self._outlets: dict[str, OutletCandidates] = {}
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
        requirements: list[dict[str, JsonValue]] = []
        for req in service.requirements:
            if req.space_id != space_id:
                continue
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
            if device.space_id != space_id or serves_of(device):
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
            slots=slots,
            slot_tags={
                c.label: "|".join(c.tags)
                for c in (self._outlets[space_id].kept if space_id in self._outlets else [])
                if c.tags
            },
            requirements=requirements,
            ifc_equipment=equipment,
            existing=existing,
            notes=[*self._notes.get(space_id, []), *self.light_issues(space_id)],
        )

    def devices_get_room_brief(self, space_id: str) -> ToolResult[RoomBrief]:
        """Compact brief of ONE room for placing devices: walls W1.. [length_m, external], doors D*/windows N* as "W2@from-to" (metres from wall start), lighting result (required lux, luminaire, n, achieved E, W/m²), candidate slots (S* switches beside doors, O* valid outlet positions along walls with slot_tags: ngoai/trong external/internal wall, goc corner, giua wall middle, canh_D1/canh_N1 near door/window, doi_N1 opposite window, duoi_N1 under window, canh_<equipment>; L* ceiling lights from the lighting calculation), questionnaire requirements of the room (req, load class, count, suggested terminal class tc), architectural equipment that gets an automatic terminal point, devices already in the draft (locked fields)."""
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

    def placement_upsert_room(
        self, space_id: str, items: list[RoomItem], request_id: str
    ) -> ToolResult[RoomSaveOutput]:
        """Save the devices of ONE room as the next draft version; other rooms are kept. items replace the room's previous devices (missing = removed). Item: {type, slot (from brief) | wall "W2@1.25" | host+pos [x,y,z], id?, tc? (terminal class, required for appliance), req? (requirement id), load?, ctl? (switch: light ids/slots; default all lights saved in this call)}. Height, host and coordinates come from playbook rules. Fixed appliances get a terminal point automatically. Engineer-locked devices must be kept unchanged (LOCK_CONFLICT). Returns only this room's issues."""
        parsed = [RoomItem.model_validate(i) for i in items]
        proposals = self.proposals(space_id, parsed)
        saved = self.service.upsert_room(space_id, proposals, request_id)
        devices = self.service.payload_of(self.service.latest()).devices
        room = {d.device_id: d for d in devices if d.space_id == space_id}
        names = {d.device_id: d.proposed_id for d in devices}
        requirement_ids = {
            r.requirement_id for r in self.service.requirements if r.space_id == space_id
        }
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

    def tools(self) -> list[Any]:
        return [self.devices_get_room_brief, self.placement_upsert_room]


__all__ = ["RoomTools", "device_id_for"]
