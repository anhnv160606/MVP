"""Form thêm/sửa thiết bị cho kỹ sư (docs/architecture.md §8.3.1, §10.12, F047).

``DeviceForms.form()`` mô tả mọi ô nhập (nhãn, đơn vị, lựa chọn từ playbook/IFC, giá trị điền sẵn);
``DeviceForms.operations()`` đổi giá trị kỹ sư nhập thành thao tác ``draft/operations`` chuẩn cho
``PlacementService.modify``. Frontend không biết trường nào sửa được, không tính hình học: gửi x, y, cao
độ so với sàn; backend bắt vào mặt tường, suy host/z và giữ giá trị kỹ thuật từ playbook.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Point3
from contracts.editing import EditField, EditOption, EntityForm
from contracts.placement import Orientation, PlacedDevice, PlacementProposal
from contracts.playbook import ApplianceRule, SupplyRule, SwitchType
from engines.ceiling import ceiling_host
from engines.devices.names import LUMINAIRE_PROPERTY, TYPE_LABELS
from engines.devices.slots import nearest_wall_ref, wall_labels, wall_length, wall_point
from engines.terminals.points import TERMINAL_POINT_TYPE, serves_of
from engines.validation.placements import (
    OUTLET_PROPERTY,
    SWITCH_PROPERTY,
    WATER_HEATER_SWITCH,
    appliance_kind,
    placed_appliance_rule,
    reference_z,
    select_mounting_rule,
    supply_rule_of,
)
from tools.phase1.placement_drafts import device_id_for
from tools.phase1.room_tools import RoomTools

FORM_PATH = "form"  # path của thao tác set dạng gọn: value = {khóa ô nhập: giá trị}
NOTE_PROPERTY = "note"
SOCKETS = {"don": "Ổ đơn", "doi": "Ổ đôi"}
MOUNTING_KEYS = frozenset(
    {"device_type", "space_id", "x_m", "y_m", "mounting_height_m", "host_id", "yaw_deg"}
)
# Ô nhập → trường PlacedDevice ghi thẳng.
DIRECT_KEYS = (
    "requirement_id",
    "terminal_class_id",
    "load_class_id",
    "p_w",
    "power_factor",
    "phases_required",
    "dedicated_circuit",
)
OUTLET_KEYS = ("socket", "waterproof", "shutter")
FORM_KEYS = (
    MOUNTING_KEYS
    | set(DIRECT_KEYS)
    | set(OUTLET_KEYS)
    | {
        "name",
        "controls_device_ids",
        "linked_device_ids",
        "switch_type",
        "luminaire_id",
        "note",
    }
)
G_GENERAL, G_PLACE, G_ELECTRIC, G_OTHER = "Chung", "Vị trí lắp đặt", "Thông số điện", "Khác"


def _number(values: Mapping[str, Any], key: str) -> float | None:
    value = values.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ValueError(f"{key}: cần một số")
    return float(value)


class DeviceForms:
    def __init__(self, rooms: RoomTools):
        self.rooms = rooms
        self.service = rooms.service

    # --- dữ liệu -------------------------------------------------------------------------

    def _devices(self) -> list[PlacedDevice]:
        return self.service.payload_of(self.service.latest()).devices

    def _rule(self, space_id: str, device_type: str, terminal: str | None) -> Any:
        return select_mounting_rule(
            self.service.snapshot.mounting_rules,
            device_type,
            terminal,
            self.service.space(space_id).space_type,
        )

    def _engine_mounting(self, device: PlacedDevice) -> str | None:
        snapshot = self.service.snapshot
        if supply_rule_of(device, snapshot.supply_rules) is not None:
            return "tuong"  # M13: điểm cấp điện thiết bị luôn gắn tường
        rule = placed_appliance_rule(device, snapshot.appliance_rules)
        return rule.mounting if rule else None

    def _control_kind(self, device: PlacedDevice) -> str | None:
        """``light``/``quat_hut``/``binh_nong_lanh``: công tắc điều khiển được; máy có sẵn trong IFC được
        điều khiển qua điểm chờ của nó (M15)."""
        if device.device_type == "light":
            return "light"
        served = serves_of(device)
        if device.device_type == "junction_box" and served is None:
            return None
        if served in {d.device_id for d in self._devices()}:
            return (
                None  # điểm chờ của máy trong bản nháp: điều khiển máy, không điều khiển điểm chờ
            )
        kind = appliance_kind(device, self.service.snapshot.appliance_rules)
        return kind if kind in ("quat_hut", WATER_HEATER_SWITCH) else None

    def _link_roles(self) -> dict[str, tuple[str, str]]:
        """Máy điều hòa → (``dieu_hoa``/``dan_nong``, tên hiển thị), gồm máy có sẵn trong IFC (M13)."""
        service = self.service
        kinds = {tc: kind for kind in ("dieu_hoa", "dan_nong") for tc in service.classes_of(kind)}
        result = {
            d.device_id: (kinds[d.terminal_class_id], d.name or d.proposed_id)
            for d in self._devices()
            if d.device_type == "appliance" and d.terminal_class_id in kinds
        }
        for item in service.ifc_equipment():
            if item.terminal_class_id in kinds:
                result[item.equipment_id] = (
                    kinds[item.terminal_class_id],
                    f"{item.name or item.equipment_id} (IFC)",
                )
        return result

    def _switch_info(self, switch: SwitchType) -> dict[str, JsonValue]:
        return {
            "type": switch.type_id,
            "kind": switch.kind,
            "name": switch.name,
            "poles": switch.poles,
            "indicator": switch.indicator,
            "rated_current_a": switch.rated_current_a,
            "two_way": switch.kind == "dao_chieu",
            "gangs": [],
        }

    def _luminaire(self, luminaire_id: Any) -> Any:
        found = next(
            (x for x in self.service.snapshot.luminaires if x.luminaire_id == luminaire_id), None
        )
        if found is None:
            raise ValueError(f"Không có đèn {luminaire_id} trong playbook")
        return found

    def _next_id(self, space_id: str, used: set[str]) -> str:
        n = 1
        while f"{space_id}:K{n}" in used:
            n += 1
        return f"{space_id}:K{n}"

    # --- vị trí --------------------------------------------------------------------------

    def locate(
        self,
        space_id: str,
        device_type: str,
        terminal: str | None,
        x: float,
        y: float,
        height: float | None,
        host_id: str | None = None,
        mounting: str | None = None,
    ) -> tuple[str, Point3, float | None]:
        """(host, vị trí, góc theo tường). Thiết bị gắn tường → bắt vào mặt tường gần nhất (hoặc tường
        kỹ sư chọn); gắn trần → trần/sàn trên. ``height=None``: cao độ theo playbook. ``mounting``: cách
        lắp của quy tắc engine đã dùng (F051), thay cho quy tắc cao độ lắp đặt."""
        geometry = self.service.geometry(space_id)
        rule = self._rule(space_id, device_type, terminal)
        if height is None:
            z = reference_z(rule, geometry, (x, y)) if rule is not None else None
            if z is None:
                raise ValueError(
                    f"{ErrorCode.PLAYBOOK_MISSING_DATA}: chưa có cao độ mặc định cho"
                    f" {TYPE_LABELS.get(device_type, device_type)}; nhập cao độ so với sàn"
                )
        else:
            z = geometry.floor_z_m + height
        if (mounting or (rule.mounting if rule is not None else None)) == "tran":
            hosts = self.service.ceiling_hosts(space_id)
            above = ceiling_host(geometry, hosts, x, y)
            if above is None:
                raise ValueError(f"{ErrorCode.GEOMETRY_MISSING}: phòng không có trần/sàn trên")
            return (
                host_id if host_id in hosts else above,  # type: ignore[return-value]
                Point3(x=round(x, 3), y=round(y, 3), z=round(z, 3)),
                None,
            )
        found = nearest_wall_ref(geometry, x, y, host_id)
        if found is None:
            raise ValueError(
                f"{ErrorCode.GEOMETRY_MISSING}: "
                + (
                    "tường đã chọn không giáp phòng ở vị trí này"
                    if host_id
                    else "phòng không có tường giáp phòng"
                )
            )
        label, at = found
        wall = wall_labels(geometry)[label]
        yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x)) % 360
        return wall.wall_id, wall_point(geometry, wall, at, z), round(yaw, 1)

    # --- giá trị ↔ thiết bị ----------------------------------------------------------------

    def values(self, device: PlacedDevice) -> dict[str, JsonValue]:
        outlet = device.properties.get(OUTLET_PROPERTY)
        outlet = outlet if isinstance(outlet, dict) else {}
        luminaire = device.properties.get(LUMINAIRE_PROPERTY)
        switch = device.properties.get(SWITCH_PROPERTY)
        return {
            "device_type": device.device_type,
            "name": device.name,
            "space_id": device.space_id,
            "x_m": round(device.position_m.x, 3),
            "y_m": round(device.position_m.y, 3),
            "mounting_height_m": round(device.mounting_height_m, 3),
            "host_id": device.host_id,
            "yaw_deg": device.orientation.yaw_deg,
            "requirement_id": device.requirement_id,
            "terminal_class_id": device.terminal_class_id,
            "load_class_id": device.load_class_id,
            "p_w": device.p_w,
            "power_factor": device.power_factor,
            "phases_required": device.phases_required,
            "dedicated_circuit": device.dedicated_circuit,
            "controls_device_ids": list(device.controls_device_ids),
            "linked_device_ids": list(device.linked_device_ids),
            "switch_type": switch.get("type") if isinstance(switch, dict) else None,
            "luminaire_id": luminaire.get("id") if isinstance(luminaire, dict) else None,
            "socket": outlet.get("socket"),
            "waterproof": bool(outlet.get("waterproof")),
            "shutter": bool(outlet.get("shutter")),
            "note": device.properties.get(NOTE_PROPERTY),
        }

    def _base_proposal(
        self, value: Mapping[str, Any], used: set[str], devices: list[PlacedDevice]
    ) -> PlacementProposal:
        """Thiết bị mới với mặc định playbook cho (loại, phòng, điểm) kỹ sư chọn."""
        device_type = str(value.get("device_type") or "outlet")
        if device_type not in TYPE_LABELS:
            raise ValueError(f"Loại thiết bị không hợp lệ: {device_type}")
        space_id = str(value.get("space_id") or "")
        point = value.get("point")
        source = (
            point if isinstance(point, Mapping) else {"x": value.get("x_m"), "y": value.get("y_m")}
        )
        x, y = _number(source, "x"), _number(source, "y")
        if x is None or y is None:
            raise ValueError("Cần vị trí x, y của thiết bị")
        proposed_id = str(value.get("proposed_id") or self._next_id(space_id, used))
        height = _number(value, "mounting_height_m")
        host_id = value.get("host_id") or None
        terminal = value.get("terminal_class_id")
        rule_ids: list[str] = []
        properties: dict[str, JsonValue] = {}
        controls: list[str] = []
        if device_type == "outlet":
            base = self.rooms.engineer_outlet(space_id, x, y, proposed_id)
            terminal = terminal or base.terminal_class_id
            rule_ids, properties = base.rule_ids, base.properties
            if height is None:
                height = base.position.z - self.service.geometry(space_id).floor_z_m
        elif device_type == "light":
            luminaire_id = value.get("luminaire_id")
            default = self.rooms.luminaire(space_id)
            luminaire = self._luminaire(luminaire_id) if luminaire_id else default
            rule_ids = list(self.rooms.lighting.room(space_id).rule_ids)
            if luminaire is not None:
                terminal = terminal or luminaire.terminal_class_id
                properties = self._light_properties(space_id, luminaire)
        elif device_type == "switch":
            controls = [
                d.proposed_id
                for d in devices
                if d.space_id == space_id and d.device_type == "light"
            ]
            normal = next(
                (t for t in self.service.snapshot.switch_types if t.kind == "thuong"), None
            )
            if normal is not None:
                terminal = terminal or normal.terminal_class_id
                properties = {SWITCH_PROPERTY: self._switch_info(normal)}
        host, position, yaw = self.locate(
            space_id, device_type, terminal, x, y, height, str(host_id) if host_id else None
        )
        given_yaw = _number(value, "yaw_deg")
        return PlacementProposal(
            proposed_id=proposed_id,
            device_type=device_type,  # type: ignore[arg-type]
            space_id=space_id,
            host_id=host,
            position=position,
            orientation=Orientation(yaw_deg=given_yaw if given_yaw is not None else yaw or 0.0),
            terminal_class_id=terminal,
            load_class_id=value.get("load_class_id") or self._load_of(terminal, device_type),
            requirement_id=value.get("requirement_id") or None,
            controls=controls,
            rule_ids=rule_ids,
            properties=properties,
        )

    def _load_of(self, terminal: str | None, device_type: str) -> str | None:
        if device_type == "switch":
            return None
        return next(
            (
                t.load_class_id
                for t in self.service.snapshot.terminal_classes
                if t.terminal_class_id == terminal
            ),
            None,
        )

    def _light_properties(self, space_id: str, luminaire: Any) -> dict[str, JsonValue]:
        lighting = self.rooms.lighting.room(space_id)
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

    # --- thao tác ----------------------------------------------------------------------------

    def operations(self, operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Thao tác dạng gọn của form → thao tác chuẩn; thao tác khác qua
        ``RoomTools.engineer_operations`` (kéo ổ cắm bắt vào tường) hoặc giữ nguyên."""
        devices = self._devices()
        used = {d.proposed_id for d in devices}
        by_id = {d.device_id: d for d in devices}
        result: list[dict[str, Any]] = []
        for op in operations:
            value = op.get("value")
            compact_add = (
                op.get("op") == "add"
                and isinstance(value, Mapping)
                and ("point" in value or "x_m" in value)
            )
            if compact_add:
                assert isinstance(value, Mapping)
                proposal = self._base_proposal(value, used, devices)
                used.add(proposal.proposed_id)
                result.append({**op, "value": proposal.model_dump(mode="json")})
                device = self.service.build_device(proposal, None, 1, "engineer")
                given = {
                    k: v for k, v in value.items() if k in FORM_KEYS and k not in MOUNTING_KEYS
                }
                if not given.get("name"):
                    given.pop("name", None)
                result += self._changes(device, given, op, devices)
            elif op.get("op") == "set" and op.get("path") == FORM_PATH:
                target = by_id.get(str(op.get("entity_id") or ""))
                if target is None:
                    raise ValueError(f"Không có thiết bị {op.get('entity_id')} trong draft")
                if not isinstance(value, Mapping) or not value:
                    raise ValueError("Chưa có trường nào thay đổi")
                changes = self._changes(target, value, op, devices)
                if not changes:
                    raise ValueError("Giá trị nhập trùng giá trị hiện tại")
                result += changes
            else:
                result += self.rooms.engineer_operations([op])
        return result

    def _changes(
        self,
        device: PlacedDevice,
        values: Mapping[str, Any],
        op: Mapping[str, Any],
        devices: list[PlacedDevice],
    ) -> list[dict[str, Any]]:
        """Các ``set`` cần thiết để thiết bị mang ``values`` (chỉ trường thật sự đổi → chỉ khóa chúng)."""
        unknown = sorted(set(values) - FORM_KEYS)
        if unknown:
            raise ValueError(f"Trường không có trong form: {unknown}")
        if "device_type" in values and values["device_type"] != device.device_type:
            if serves_of(device):
                raise ValueError("Điểm chờ sinh theo thiết bị: không đổi được loại")
            if values["device_type"] not in TYPE_LABELS:
                raise ValueError(f"Loại thiết bị không hợp lệ: {values['device_type']}")
        sets: list[tuple[str, Any, Any]] = []  # (path, giá trị cũ, giá trị mới)
        current = self.values(device)
        if any(k in values and values[k] != current[k] for k in MOUNTING_KEYS):
            sets += self._mounting_changes(device, values)
        if "name" in values:
            name = str(values["name"] or "").strip()
            if not name or len(name) > 120:
                raise ValueError("Tên thiết bị cần 1–120 ký tự")
            sets.append(("name", device.name, name))
        if values.get("luminaire_id") and values["luminaire_id"] != current["luminaire_id"]:
            space_id = str(values.get("space_id") or device.space_id)
            new = self._light_properties(space_id, self._luminaire(values["luminaire_id"]))
            sets.append((f"properties.{LUMINAIRE_PROPERTY}", None, new[LUMINAIRE_PROPERTY]))
        for key in DIRECT_KEYS:
            if key in values:
                sets.append((key, current[key], self._checked(key, values[key], device)))
        if "controls_device_ids" in values:
            allowed = {d.device_id for d in devices if self._control_kind(d)}
            chosen = [str(i) for i in values["controls_device_ids"] or []]
            if set(chosen) - allowed:
                raise ValueError(
                    "Công tắc chỉ điều khiển được đèn, quạt hút, bình nóng lạnh có trong bản nháp"
                )
            sets.append(("controls_device_ids", current["controls_device_ids"], chosen))
        if values.get("switch_type") and values["switch_type"] != current["switch_type"]:
            switch = next(
                (
                    t
                    for t in self.service.snapshot.switch_types
                    if t.type_id == values["switch_type"]
                ),
                None,
            )
            if switch is None:
                raise ValueError(f"Không có loại công tắc {values['switch_type']} trong playbook")
            old_info = device.properties.get(SWITCH_PROPERTY)
            gangs = old_info.get("gangs") if isinstance(old_info, dict) else None
            info = {
                **(old_info if isinstance(old_info, dict) else {}),
                **self._switch_info(switch),
                "gangs": gangs or [],
            }
            sets.append((f"properties.{SWITCH_PROPERTY}", None, info))
        if "linked_device_ids" in values:
            roles = self._link_roles()
            mine = roles.get(device.device_id, (None, ""))[0]
            links = sorted(str(i) for i in values["linked_device_ids"] or [])
            if any(i not in roles or roles[i][0] == mine for i in links):
                raise ValueError("Chỉ liên kết được dàn nóng với dàn lạnh")
            sets.append(("linked_device_ids", sorted(device.linked_device_ids), links))
        for key in OUTLET_KEYS:
            if key in values:
                if key == "socket" and values[key] not in (None, *SOCKETS):
                    raise ValueError(f"Kiểu ổ cắm không hợp lệ: {values[key]}")
                sets.append((f"properties.{OUTLET_PROPERTY}.{key}", current[key], values[key]))
        if "note" in values:
            note = str(values["note"] or "").strip() or None
            sets.append((f"properties.{NOTE_PROPERTY}", current["note"], note))
        target = {
            "op": "set",
            "entity_type": "device",
            "entity_id": device.device_id,
            "reason": op.get("reason"),
        }
        return [{**target, "path": path, "value": new} for path, old, new in sets if new != old]

    def _mounting_changes(
        self, device: PlacedDevice, values: Mapping[str, Any]
    ) -> list[tuple[str, Any, Any]]:
        space_id = str(values.get("space_id") or device.space_id)
        device_type = str(values.get("device_type") or device.device_type)
        terminal = values.get("terminal_class_id", device.terminal_class_id)
        x = _number(values, "x_m")
        y = _number(values, "y_m")
        height = _number(values, "mounting_height_m")
        if "mounting_height_m" in values and height is None:
            raise ValueError("Cao độ so với sàn không được để trống")
        height = device.mounting_height_m if height is None else height
        old = device.position_m
        same_xy = (x is None or abs(x - old.x) < 1e-3) and (y is None or abs(y - old.y) < 1e-3)
        host_given = bool(values.get("host_id"))  # tường kỹ sư chọn rõ ràng trong form
        moved = (
            not same_xy
            or (host_given and values["host_id"] != device.host_id)
            or space_id != device.space_id
            or device_type != device.device_type
        )
        yaw: float | None = None
        if moved:
            host, position, yaw = self.locate(
                space_id,
                device_type,
                terminal,
                old.x if x is None else x,
                old.y if y is None else y,
                height,
                str(values["host_id"]) if host_given else None,
                self._engine_mounting(device)
                if device_type == device.device_type and terminal == device.terminal_class_id
                else None,
            )
        else:  # chỉ đổi cao độ/hướng: giữ nguyên mặt bằng và tường gắn
            floor = self.service.geometry(space_id).floor_z_m
            host, position = device.host_id, Point3(x=old.x, y=old.y, z=round(floor + height, 3))
            if abs(position.z - old.z) < 1e-3:
                position = old
        given_yaw = _number(values, "yaw_deg")
        if given_yaw is not None and given_yaw != device.orientation.yaw_deg:
            yaw = given_yaw
        elif yaw is None or host == device.host_id:
            yaw = device.orientation.yaw_deg
        return [
            ("device_type", device.device_type, device_type),
            ("space_id", device.space_id, space_id),
            ("host_id", device.host_id, host),
            ("position_m", old.model_dump(mode="json"), position.model_dump(mode="json")),
            ("orientation.yaw_deg", device.orientation.yaw_deg, yaw),
        ]

    def _checked(self, key: str, value: Any, device: PlacedDevice) -> Any:
        snapshot = self.service.snapshot
        if value == "":
            value = None
        known: dict[str, set[str]] = {
            "terminal_class_id": {t.terminal_class_id for t in snapshot.terminal_classes},
            "load_class_id": {c.load_class_id for c in snapshot.load_classes},
            "requirement_id": {r.requirement_id for r in self.service.requirements},
        }
        if key in known:
            if value is not None and value not in known[key]:
                raise ValueError(f"{key}: {value} không có trong playbook/bảng hỏi")
            return value
        if key == "phases_required":
            if value not in (1, 3):
                raise ValueError("Số pha phải là 1 hoặc 3")
            return int(value)
        if key == "dedicated_circuit":
            if value is not None and not isinstance(value, bool):
                raise ValueError("Mạch riêng: chọn có, không hoặc để hệ thống quyết định")
            return value
        number = _number({key: value}, key)
        if number is not None and key == "p_w" and number < 0:
            raise ValueError("Công suất không được âm")
        if number is not None and key == "power_factor" and not 0 < number <= 1:
            raise ValueError("Hệ số công suất phải trong khoảng (0; 1]")
        return number

    # --- form --------------------------------------------------------------------------------

    def form(self, entity_id: str | None, given: Mapping[str, Any]) -> EntityForm:
        """Form sửa (``entity_id``) hoặc thêm thiết bị. ``given``: giá trị đang nhập (loại, phòng, x, y,
        lớp đầu cuối…) để tính lại lựa chọn và giá trị điền sẵn."""
        latest = self.service.latest()
        if latest is None:
            raise KeyError("devices: chưa có draft")
        devices = self._devices()
        notes: list[str] = []
        values: dict[str, JsonValue]
        point_type = False
        engine_rule: ApplianceRule | None = None
        supply: SupplyRule | None = None
        if entity_id is not None:
            device = next((d for d in devices if d.device_id == entity_id), None)
            if device is None:
                raise KeyError(f"device {entity_id}")
            point_type = serves_of(device) is not None
            values = self.values(device)
            title = f"Sửa {device.name or TYPE_LABELS[device.device_type]}"
            engine_rule = placed_appliance_rule(device, self.service.snapshot.appliance_rules)
            supply = supply_rule_of(device, self.service.snapshot.supply_rules)
            if any(k in given and given[k] != values[k] for k in MOUNTING_KEYS):
                try:
                    for path, _old, new in self._mounting_changes(device, given):
                        self._apply_preview(values, path, new, given)
                except ValueError as error:
                    notes.append(str(error))
                    values |= {k: v for k, v in given.items() if k in MOUNTING_KEYS}
        else:
            title = "Thêm thiết bị"
            proposal = self._base_proposal(given, {d.proposed_id for d in devices}, devices)
            values = self.values(self.service.build_device(proposal, None, 1, "engineer"))
            values["name"] = None
            used = {d.device_id for d in devices}
            by_proposed = {device_id_for(self.service.project_id, c) for c in proposal.controls}
            values["controls_device_ids"] = sorted(by_proposed & used)
        return EntityForm(
            entity_type="device",
            entity_id=entity_id,
            title=title,
            draft_version=int(latest["version"]),
            fields=self._fields(
                values,
                devices,
                locked_type=point_type,
                engine_rule=engine_rule,
                supply=supply,
                device_id=entity_id,
            ),
            values=values,
            notes=notes,
        )

    def _apply_preview(
        self, values: dict[str, JsonValue], path: str, new: Any, given: Mapping[str, Any]
    ) -> None:
        if path == "position_m":
            floor = self.service.geometry(str(values["space_id"])).floor_z_m
            values["x_m"], values["y_m"] = round(new["x"], 3), round(new["y"], 3)
            values["mounting_height_m"] = round(new["z"] - floor, 3)
        elif path == "orientation.yaw_deg":
            values["yaw_deg"] = new
        else:
            values[path] = new

    def _fields(
        self,
        values: Mapping[str, Any],
        devices: list[PlacedDevice],
        *,
        locked_type: bool,
        engine_rule: ApplianceRule | None = None,
        supply: SupplyRule | None = None,
        device_id: str | None = None,
    ) -> list[EditField]:
        service, snapshot = self.service, self.service.snapshot
        space_id, kind = str(values["space_id"]), str(values["device_type"])
        storeys = {s.storey_id: s.name for s in service.reader.storeys()}
        loads = {c.load_class_id: c for c in snapshot.load_classes}

        def load_fill(load_class_id: str | None) -> dict[str, JsonValue]:
            load = loads.get(load_class_id or "")
            if load is None:
                return {}
            fill: dict[str, JsonValue] = {"load_class_id": load.load_class_id}
            if load.power_factor is not None:
                fill["power_factor"] = load.power_factor
            if load.phases is not None:
                fill["phases_required"] = load.phases
            return fill

        rule = self._rule(space_id, kind, values.get("terminal_class_id"))
        if (
            rule is not None
            and engine_rule is not None
            and (engine_rule.terminal_class_id == values.get("terminal_class_id"))
        ):  # F051: cách lắp/cao độ của quy tắc engine đã dùng
            rule = rule.model_copy(
                update={
                    "rule_id": engine_rule.rule_id,
                    "mounting": engine_rule.mounting,
                    "height_m": engine_rule.height_m,
                }
            )
        if rule is not None and supply is not None:  # M13: gắn tường, cao độ theo thiết bị được cấp
            rule = rule.model_copy(
                update={
                    "rule_id": supply.rule_id,
                    "mounting": "tuong",
                    "height_m": supply.height_m,
                }
            )
        ceiling = rule is not None and rule.mounting == "tran"
        hosts: list[EditOption] = []
        if ceiling:
            for i, host in enumerate(service.ceiling_hosts(space_id)):
                hosts.append(EditOption(value=host, label=f"Trần / sàn trên {i + 1}"))
        else:
            seen: set[str] = set()
            for label, wall in wall_labels(service.geometry(space_id)).items():
                if wall.wall_id in seen:
                    continue
                seen.add(wall.wall_id)
                outside = " · tường ngoài" if wall.is_external else ""
                hosts.append(
                    EditOption(
                        value=wall.wall_id,
                        label=f"Tường {label} · {wall_length(wall):.2f} m{outside}",
                    )
                )
        x, y = _number(values, "x_m"), _number(values, "y_m")
        at = (x, y) if x is not None and y is not None else None
        default_z = reference_z(rule, service.geometry(space_id), at) if rule is not None else None
        height_help = None
        if default_z is not None and rule is not None:
            default = default_z - service.geometry(space_id).floor_z_m
            height_help = f"Quy tắc {rule.rule_id}: {default:.2f} m; nhập khác sẽ có cảnh báo"
        spaces = sorted(
            service.spaces(), key=lambda s: (storeys.get(s.storey_id) or "", s.name or "")
        )
        fields = [
            EditField(
                key="device_type",
                label="Loại thiết bị",
                kind="select",
                group=G_GENERAL,
                required=True,
                nullable=False,
                readonly=locked_type,
                refresh=True,
                options=[EditOption(value=k, label=v) for k, v in TYPE_LABELS.items()],
            ),
            EditField(
                key="name",
                label="Tên",
                kind="text",
                group=G_GENERAL,
                help="Để trống khi thêm: hệ thống đặt tên theo playbook",
            ),
            EditField(
                key="space_id",
                label="Phòng",
                kind="select",
                group=G_PLACE,
                required=True,
                nullable=False,
                refresh=True,
                options=[
                    EditOption(
                        value=s.space_id,
                        label=" · ".join(
                            x for x in (storeys.get(s.storey_id), s.long_name or s.name) if x
                        ),
                    )
                    for s in spaces
                ],
            ),
            EditField(
                key="x_m",
                label="X",
                kind="number",
                unit="m",
                group=G_PLACE,
                required=True,
                refresh=True,
                step=0.01,
            ),
            EditField(
                key="y_m",
                label="Y",
                kind="number",
                unit="m",
                group=G_PLACE,
                required=True,
                refresh=True,
                step=0.01,
            ),
            EditField(
                key="mounting_height_m",
                label="Cao độ so với sàn",
                kind="number",
                unit="m",
                group=G_PLACE,
                required=True,
                step=0.01,
                help=height_help,
            ),
            EditField(
                key="host_id",
                label="Gắn vào trần" if ceiling else "Gắn vào tường",
                kind="select",
                group=G_PLACE,
                required=True,
                nullable=False,
                refresh=True,
                options=hosts,
                help=None if ceiling else "Vị trí được chiếu lên mặt tường này",
            ),
            EditField(
                key="yaw_deg",
                label="Góc quay",
                kind="number",
                unit="°",
                group=G_PLACE,
                minimum=0,
                maximum=360,
                step=1,
            ),
        ]
        if kind == "light":
            fields.append(
                EditField(
                    key="luminaire_id",
                    label="Loại đèn",
                    kind="select",
                    group=G_ELECTRIC,
                    options=[
                        EditOption(
                            value=x.luminaire_id,
                            label=f"{x.name} · {x.power_w:g} W",
                            fill={
                                "p_w": x.power_w,
                                "terminal_class_id": x.terminal_class_id,
                                **load_fill(self._load_of(x.terminal_class_id, kind)),
                            },
                        )
                        for x in snapshot.luminaires
                    ],
                )
            )
        if kind == "switch":
            fields.append(
                EditField(
                    key="controls_device_ids",
                    label="Thiết bị điều khiển",
                    help="Bình nóng lạnh dùng công tắc riêng",
                    kind="multiselect",
                    group=G_ELECTRIC,
                    options=[
                        EditOption(value=d.device_id, label=d.name or d.proposed_id)
                        for d in sorted(devices, key=lambda d: (d.name or "", d.device_id))
                        if self._control_kind(d)
                        and (
                            d.space_id == space_id
                            or d.device_id in (values.get("controls_device_ids") or [])
                        )
                    ],
                )
            )
            fields.append(
                EditField(
                    key="switch_type",
                    label="Loại công tắc",
                    kind="select",
                    group=G_ELECTRIC,
                    options=[
                        EditOption(value=t.type_id, label=t.name) for t in snapshot.switch_types
                    ],
                )
            )
        else:
            fields += self._electric_fields(space_id, kind, load_fill)
        roles = self._link_roles() if kind == "appliance" else {}
        if device_id in roles:
            mine = roles[device_id][0]
            fields.append(
                EditField(
                    key="linked_device_ids",
                    label="Dàn nóng" if mine == "dieu_hoa" else "Dàn lạnh",
                    kind="multiselect",
                    group=G_ELECTRIC,
                    help="Máy cùng bộ điều hòa, đi chung một mạch",
                    options=[
                        EditOption(value=i, label=name)
                        for i, (role, name) in sorted(roles.items(), key=lambda r: (r[1][1], r[0]))
                        if role != mine
                    ],
                )
            )
        if kind == "outlet":
            fields += [
                EditField(
                    key="socket",
                    label="Kiểu ổ cắm",
                    kind="select",
                    group=G_ELECTRIC,
                    options=[EditOption(value=k, label=v) for k, v in SOCKETS.items()],
                ),
                EditField(
                    key="waterproof",
                    label="Chống nước",
                    kind="bool",
                    group=G_ELECTRIC,
                    nullable=False,
                ),
                EditField(
                    key="shutter",
                    label="Có màn che lỗ cắm",
                    kind="bool",
                    group=G_ELECTRIC,
                    nullable=False,
                ),
            ]
        fields.append(EditField(key="note", label="Ghi chú", kind="textarea", group=G_OTHER))
        return fields

    def _electric_fields(self, space_id: str, kind: str, load_fill: Any) -> list[EditField]:
        snapshot = self.service.snapshot
        # N7: lớp đầu cuối chưa có quy tắc cao độ điểm chờ → báo ngay trên lựa chọn, không để lỗi lúc duyệt
        # engine điểm chờ chỉ nhận quy tắc đúng lớp (place_terminal_points), không nhận quy tắc chung
        with_point = {
            r.terminal_class_id
            for r in snapshot.mounting_rules
            if r.device_type == TERMINAL_POINT_TYPE and r.terminal_class_id
        }
        names = {c.load_class_id: c.name for c in snapshot.load_classes}
        requirements = [r for r in self.service.requirements if r.space_id == space_id]
        return [
            EditField(
                key="requirement_id",
                label="Yêu cầu bảng hỏi",
                kind="select",
                group=G_ELECTRIC,
                help="Liên kết thiết bị với yêu cầu của phòng trong bảng hỏi",
                options=[
                    EditOption(
                        value=r.requirement_id,
                        label=f"{names.get(r.load_class_id, r.load_class_id)} × {r.count}"
                        + (f" · {r.p_w:g} W" if r.p_w is not None else ""),
                        fill={
                            **load_fill(r.load_class_id),
                            "phases_required": r.phases,
                            **({"p_w": r.p_w} if r.p_w is not None else {}),
                            **(
                                {"power_factor": r.power_factor}
                                if r.power_factor is not None
                                else {}
                            ),
                            **(
                                {"dedicated_circuit": r.dedicated_circuit}
                                if r.dedicated_circuit is not None
                                else {}
                            ),
                        },
                    )
                    for r in requirements
                ],
            ),
            EditField(
                key="terminal_class_id",
                label="Lớp đầu cuối",
                kind="select",
                group=G_ELECTRIC,
                refresh=True,
                required=kind == "appliance",
                help="Quyết định nhóm mạch, cao độ lắp đặt và điểm chờ",
                options=[
                    EditOption(
                        value=t.terminal_class_id,
                        label=f"{t.name} ({t.terminal_class_id})"
                        + (
                            " · playbook thiếu cao độ điểm chờ, chưa duyệt được"
                            if kind == "appliance" and t.terminal_class_id not in with_point
                            else ""
                        ),
                        fill=load_fill(t.load_class_id),
                    )
                    for t in snapshot.terminal_classes
                ],
            ),
            EditField(
                key="load_class_id",
                label="Lớp phụ tải",
                kind="select",
                group=G_ELECTRIC,
                options=[
                    EditOption(
                        value=c.load_class_id,
                        label=f"{c.name} ({c.load_class_id})",
                        fill=load_fill(c.load_class_id),
                    )
                    for c in snapshot.load_classes
                ],
            ),
            EditField(
                key="p_w",
                label="Công suất đặt",
                kind="number",
                unit="W",
                group=G_ELECTRIC,
                minimum=0,
                step=1,
            ),
            EditField(
                key="power_factor",
                label="Hệ số công suất cosφ",
                kind="number",
                group=G_ELECTRIC,
                minimum=0,
                maximum=1,
                step=0.01,
            ),
            EditField(
                key="phases_required",
                label="Số pha",
                kind="select",
                group=G_ELECTRIC,
                required=True,
                nullable=False,
                options=[EditOption(value=1, label="1 pha"), EditOption(value=3, label="3 pha")],
            ),
            EditField(
                key="dedicated_circuit",
                label="Mạch riêng",
                kind="select",
                group=G_ELECTRIC,
                options=[
                    EditOption(value=True, label="Có, đi mạch riêng"),
                    EditOption(value=False, label="Không, đi chung mạch"),
                ],
                help="Để trống: hệ thống quyết định khi phân mạch",
            ),
        ]
