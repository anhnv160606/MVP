"""Form thêm/sửa/xóa tủ, mạch và nhóm RCD cho kỹ sư (docs/architecture.md §8.3.1, §11.5, M11).

``PanelForms.form()`` mô tả ô nhập; ``PanelForms.operations()`` đổi thao tác dạng gọn (``path="form"``, ``add``
với giá trị ô nhập) thành thao tác chuẩn cho ``PanelDraftService.modify``, nơi khóa trường và tính lại dòng,
pha, nhóm RCD. Thao tác không phải dạng form được giữ nguyên.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import JsonValue

from contracts.common import DraftOperation, canonical_hash
from contracts.editing import EditField, EditOption, EntityForm
from contracts.panels import (
    Circuit,
    Feeder,
    LoadDevice,
    MainPanelCheck,
    Panel,
    PanelPlanPayload,
    RcdGroup,
)
from contracts.placement import PlacedDevice
from engines.circuits.common import rule_meta, stable_id
from engines.panels.assign import SPARE_GROUP
from engines.panels.main_panel import NoWallHere, check_main_panel
from engines.topology.suggest import envelope_for, topology_id
from tools.phase2.panel_drafts import PanelDraftService

FORM_PATH = "form"
G_INFO, G_POWER, G_PLACE = "Thông tin", "Cấp điện", "Vị trí"
MOUNTINGS = {"recessed": "Lắp âm", "surface": "Lắp nổi"}
IMPLEMENTATIONS = {
    "shared_rccb": "Một RCCB chung cho nhóm",
    "per_circuit_rcbo": "RCBO riêng từng mạch",
}
RCD_TYPES = ("AC", "A", "F", "B")
_LOCATION_KEYS = {"storey_id", "x_m", "y_m", "mounting"}


def _phase_key(phases: Sequence[str]) -> str:
    return ",".join(phases)


def _phase_options(phases: Sequence[str]) -> list[EditOption]:
    """1 pha trên từng pha, và cả 3 pha khi có đủ. Giá trị là chuỗi "L1,L2,L3"."""
    options = [EditOption(value=p, label=f"1 pha · {p}") for p in phases]
    if len(phases) == 3:
        options.insert(0, EditOption(value=_phase_key(phases), label="3 pha"))
    return options


def _text(values: Mapping[str, Any], key: str, label: str) -> str:
    value = values.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} không được để trống")
    return value.strip()


def _no_devices(given: Mapping[str, Any]) -> dict[str, Any]:
    """Dựng danh sách lựa chọn để kiểm tra: không để thiết bị vừa gửi tự hợp thức hóa chính nó."""
    return {k: v for k, v in given.items() if k != "device_ids"}


def face_point(panel: Panel) -> tuple[float, float] | None:
    """Điểm trên mặt tường trước tủ. Tủ âm có tâm mặt sau nằm trong tường, bấm lại đúng điểm đó có thể bắt
    nhầm sang mặt tường phòng bên, nên form dùng điểm này."""
    if panel.location is None:
        return None
    place = panel.location
    depth = panel.envelope_m.depth_m if place.mounting == "recessed" else 0.0
    yaw = math.radians(place.orientation.yaw_deg)
    return (
        round(place.position_m.x + depth * math.cos(yaw), 3),
        round(place.position_m.y + depth * math.sin(yaw), 3),
    )


class PanelForms:
    def __init__(self, service: PanelDraftService, devices: Sequence[PlacedDevice] = ()):
        self.service = service
        self.context = service.context
        latest = service.latest()
        payload = service.payload_of(latest)
        if latest is None or payload is None:
            raise KeyError("panels: chưa có draft")
        self.version = int(latest["version"])
        self.payload: PanelPlanPayload = payload
        self.names = {d.device_id: d.name for d in devices if d.name}
        self.panels = {p.panel_id: p for p in payload.panels}
        self.circuits = {c.circuit_id: c for c in payload.circuits}
        self.feeder_of = {f.downstream_panel_id: f for f in payload.feeders}
        self.storeys = sorted(self.context.storeys, key=lambda s: (s.elevation_m, s.storey_id))
        self.main = next((p for p in payload.panels if p.role == "main"), None)

    # --- form --------------------------------------------------------------------------------

    def form(
        self, entity_type: str | None, entity_id: str | None, values: Mapping[str, Any]
    ) -> EntityForm:
        if entity_type == "panel":
            return self._panel_form(entity_id, values)
        if entity_type == "circuit":
            return self._circuit_form(entity_id, values)
        if entity_type == "rcd_group" and entity_id is not None:
            return self._rcd_form(entity_id, values)
        raise ValueError("Form có cho: panel, circuit, rcd_group (nhóm RCD chỉ sửa)")

    def _get(self, items: Mapping[str, Any], entity_id: str, label: str) -> Any:
        if entity_id not in items:
            raise ValueError(f"Không có {label} {entity_id} trong bản nháp")
        return items[entity_id]

    def _entity_form(
        self,
        entity_type: str,
        entity_id: str | None,
        title: str,
        fields: list[EditField],
        values: Mapping[str, Any],
        notes: list[str] | None = None,
    ) -> EntityForm:
        keys = {f.key for f in fields}
        return EntityForm(
            entity_type=entity_type,
            entity_id=entity_id,
            title=title,
            draft_version=self.version,
            fields=fields,
            values={k: v for k, v in values.items() if k in keys},
            notes=notes or [],
        )

    # Tủ

    def _below(self, panel_id: str) -> set[str]:
        """Tủ và mọi tủ nhận điện từ nó: không được chọn làm tủ cấp nguồn (tránh vòng)."""
        found = {panel_id}
        grown = True
        while grown:
            grown = False
            for feeder in self.payload.feeders:
                if feeder.upstream_panel_id in found and feeder.downstream_panel_id not in found:
                    found.add(feeder.downstream_panel_id)
                    grown = True
        return found

    def _panel_values(self, panel: Panel | None, given: Mapping[str, Any]) -> dict[str, Any]:
        if panel is None:
            storey_id = given.get("storey_id") or (self.main.storey_id if self.main else None)
            upstream = given.get("upstream_panel_id") or (self.main.panel_id if self.main else None)
            source = self.panels.get(str(upstream))
            base: dict[str, Any] = {
                "name": self._free_panel_name(storey_id),
                "storey_id": storey_id,
                "served_storey_ids": [storey_id] if storey_id else [],
                "upstream_panel_id": upstream,
                "phases": _phase_key(source.phases) if source else None,
                "mounting": "recessed",
                "x_m": None,
                "y_m": None,
            }
        else:
            point = face_point(panel)
            feeder = self.feeder_of.get(panel.panel_id)
            base = {
                "name": panel.name,
                "storey_id": panel.storey_id,
                "served_storey_ids": list(panel.served_storey_ids),
                "upstream_panel_id": feeder.upstream_panel_id if feeder else None,
                "phases": _phase_key(panel.phases),
                "mounting": panel.location.mounting if panel.location else "recessed",
                "x_m": point[0] if point else None,
                "y_m": point[1] if point else None,
            }
        return {**base, **given}

    def _free_panel_name(self, storey_id: str | None) -> str:
        storey = next((s.name for s in self.storeys if s.storey_id == storey_id), "")
        base = f"TĐ-{storey}" if storey else "TĐ"
        used = {p.name for p in self.payload.panels}
        name, n = base, 2
        while name in used:
            name, n = f"{base}-{n}", n + 1
        return name

    def _panel_form(self, entity_id: str | None, given: Mapping[str, Any]) -> EntityForm:
        panel = self._get(self.panels, entity_id, "tủ") if entity_id else None
        if panel is None and self.main is None:
            raise ValueError("Đặt tủ tổng trước khi thêm tủ tầng")
        values = self._panel_values(panel, given)
        storeys = [EditOption(value=s.storey_id, label=s.name) for s in self.storeys]
        fields = [EditField(key="name", label="Tên tủ", kind="text", group=G_INFO, required=True)]
        served = EditField(
            key="served_storey_ids",
            label="Cấp điện cho tầng",
            kind="multiselect",
            group=G_INFO,
            options=storeys,
        )
        if panel is not None and panel.role == "main":
            note = "Đổi vị trí và cách lắp tủ tổng bằng nút Dời tủ tổng trên mặt bằng."
            return self._entity_form(
                "panel", entity_id, f"Sửa tủ tổng {panel.name}", [*fields, served], values, [note]
            )
        blocked = self._below(entity_id) if entity_id else set()
        sources = [p for p in self.payload.panels if p.panel_id not in blocked]
        source = self.panels.get(str(values["upstream_panel_id"]))
        fields += [
            served,
            EditField(
                key="upstream_panel_id",
                label="Tủ cấp nguồn",
                kind="select",
                group=G_POWER,
                required=True,
                nullable=False,
                refresh=True,
                options=[EditOption(value=p.panel_id, label=p.name) for p in sources],
            ),
            EditField(
                key="phases",
                label="Số pha",
                kind="select",
                group=G_POWER,
                required=True,
                nullable=False,
                options=_phase_options(source.phases if source else []),
            ),
            EditField(
                key="storey_id",
                label="Tầng đặt tủ",
                kind="select",
                group=G_PLACE,
                required=True,
                nullable=False,
                refresh=True,
                options=storeys,
            ),
            EditField(
                key="mounting",
                label="Cách lắp",
                kind="select",
                group=G_PLACE,
                required=True,
                nullable=False,
                refresh=True,
                options=[EditOption(value=k, label=v) for k, v in MOUNTINGS.items()],
            ),
            EditField(
                key="x_m",
                label="X",
                kind="number",
                unit="m",
                group=G_PLACE,
                refresh=True,
                step=0.01,
            ),
            EditField(
                key="y_m",
                label="Y",
                kind="number",
                unit="m",
                group=G_PLACE,
                refresh=True,
                step=0.01,
                help="Điểm trên mặt tường; hệ thống bắt vào tường gần nhất",
            ),
        ]
        notes = []
        if values["x_m"] is None or values["y_m"] is None:
            notes.append("Tủ chưa có vị trí: bấm sát mặt tường trên mặt bằng.")
        elif _LOCATION_KEYS & set(given):  # chỉ đọc hình học tầng khi kỹ sư đổi vị trí
            try:
                check = self._check(entity_id, panel, values)
            except NoWallHere as error:
                notes.append(str(error))
            else:
                placed = self._placed(check, panel)
                point = face_point(placed)
                if point:
                    values["x_m"], values["y_m"] = point
                if check.problem is not None:
                    notes.append(f"Vị trí chưa hợp lệ: {check.problem.message}")
        title = f"Sửa tủ {panel.name}" if panel else "Thêm tủ tầng"
        return self._entity_form("panel", entity_id, title, fields, values, notes)

    @staticmethod
    def _placed(check: MainPanelCheck, panel: Panel | None) -> Panel:
        return Panel.model_construct(
            location=check.location,
            envelope_m=panel.envelope_m if panel else check.envelope_m,
        )

    def _check(
        self, panel_id: str | None, panel: Panel | None, values: Mapping[str, Any]
    ) -> MainPanelCheck:
        storey_id = str(values["storey_id"])
        geometry = self.service.geometries(
            self.payload.model_copy(
                update={
                    "panels": [
                        p
                        for p in self.payload.panels
                        if p.panel_id != panel_id and p.storey_id == storey_id
                    ]
                }
            )
        )
        found = (geometry or {}).get(storey_id) or self.service.storey(storey_id)
        if found is None:
            raise ValueError("Không đọc được hình học tầng để đặt tủ")
        return check_main_panel(
            self.context,
            storey_id,
            float(values["x_m"]),
            float(values["y_m"]),
            str(values["mounting"]),
            found,
            role=panel.role if panel else "storey",
            panel_id=panel_id or "new",
            size=panel.envelope_m if panel else None,
        )

    # Mạch

    def _groups(self) -> dict[str, tuple[str, bool]]:
        """Nhóm mạch → (loại mạch, mạch riêng theo playbook)."""
        rules = {r.circuit_group: (r.kind, r.dedicated) for r in self.context.circuit_rules}
        return {**dict(sorted(rules.items())), SPARE_GROUP: ("spare", False)}

    def _circuit_values(self, circuit: Circuit | None, given: Mapping[str, Any]) -> dict[str, Any]:
        if circuit is not None:
            base: dict[str, Any] = {
                "name": circuit.name,
                "number": circuit.number,
                "panel_id": circuit.panel_id,
                "circuit_group": SPARE_GROUP if circuit.kind == "spare" else circuit.circuit_group,
                "phases": _phase_key(circuit.phases),
                "dedicated": circuit.dedicated,
                "device_ids": list(circuit.device_ids),
            }
            values = {**base, **given}
            if "panel_id" in given and "number" not in given:
                values["number"] = self._free_number(str(values["panel_id"]), circuit.circuit_id)
            return values
        panel_id = given.get("panel_id") or (self.main.panel_id if self.main else None)
        group = given.get("circuit_group")
        number = self._free_number(str(panel_id), None)
        values = {
            "number": number,
            "panel_id": panel_id,
            "circuit_group": group,
            "phases": None,
            "dedicated": self._groups().get(str(group), ("", False))[1],
            "device_ids": [],
            **given,
        }
        values.setdefault("name", f"C{values['number']} – {group}" if group else None)
        return values

    def _free_number(self, panel_id: str, circuit_id: str | None) -> int:
        circuit = self.circuits.get(circuit_id or "")
        if circuit is not None and circuit.panel_id == panel_id:
            return circuit.number
        used = [c.number for c in self.payload.circuits if c.panel_id == panel_id]
        return 1 + max(used, default=0)

    def _device_options(
        self, circuit_id: str | None, values: Mapping[str, Any]
    ) -> list[EditOption]:
        """Thiết bị cùng nhóm mạch (hoặc nhóm được đi chung), công tắc điều khiển chúng, và thiết bị đang
        có trong mạch. Nhãn nói rõ thiết bị đang ở mạch nào."""
        group = values.get("circuit_group")
        rule = next((r for r in self.context.circuit_rules if r.circuit_group == group), None)
        allowed = {group, *rule.mixable_with} if rule else set()
        chosen = set(values.get("device_ids") or [])
        if circuit_id:
            chosen |= set(self.circuits[circuit_id].device_ids)
        loads = {
            d.device_id
            for d in self.context.devices
            if d.requires_supply and d.circuit_group in allowed
        }
        owner = {i: c for c in self.payload.circuits for i in c.device_ids}
        level = {s.storey_id: (n, s.name) for n, s in enumerate(self.storeys)}

        def wanted(device: LoadDevice) -> bool:
            if device.device_id in chosen or device.device_id in loads:
                return True
            return not device.requires_supply and bool(loads & set(device.controls_device_ids))

        def label(device: LoadDevice) -> str:
            name = self.names.get(device.device_id) or (
                "Thiết bị" if device.requires_supply else "Công tắc"
            )
            parts = [name, level.get(device.storey_id, (0, ""))[1]]
            if device.p_w is not None:
                parts.append(f"{device.p_w:g} W")
            current = owner.get(device.device_id)
            if current is None and device.requires_supply:
                parts.append("chưa gán mạch")
            elif current is not None and current.circuit_id != circuit_id:
                panel = self.panels.get(current.panel_id)
                parts.append(f"đang ở {panel.name if panel else '?'} · C{current.number}")
            return " · ".join(p for p in parts if p)

        rows = [(d, label(d)) for d in self.context.devices if wanted(d)]
        rows.sort(
            key=lambda r: (
                level.get(r[0].storey_id, (0, ""))[0],
                r[0].space_id,
                r[1],
                r[0].device_id,
            )
        )
        return [EditOption(value=d.device_id, label=text, space_id=d.space_id) for d, text in rows]

    def _circuit_form(self, entity_id: str | None, given: Mapping[str, Any]) -> EntityForm:
        circuit = self._get(self.circuits, entity_id, "mạch") if entity_id else None
        values = self._circuit_values(circuit, given)
        panel = self.panels.get(str(values["panel_id"]))
        fields = [
            EditField(
                key="panel_id",
                label="Tủ",
                kind="select",
                group=G_INFO,
                required=True,
                nullable=False,
                refresh=True,
                options=[EditOption(value=p.panel_id, label=p.name) for p in self.payload.panels],
            ),
            EditField(
                key="circuit_group",
                label="Nhóm mạch",
                kind="select",
                group=G_INFO,
                required=True,
                nullable=False,
                refresh=True,
                options=[EditOption(value=g, label=g) for g in self._groups()],
                help="Quyết định hệ số nhu cầu, giới hạn mạch và thiết bị chọn được",
            ),
            EditField(key="name", label="Tên mạch", kind="text", group=G_INFO, required=True),
            EditField(
                key="number",
                label="Số thứ tự trong tủ",
                kind="number",
                group=G_INFO,
                required=True,
                minimum=1,
                step=1,
            ),
            EditField(
                key="phases",
                label="Pha",
                kind="select",
                group=G_POWER,
                required=circuit is not None,
                nullable=circuit is None,
                options=_phase_options(panel.phases if panel else []),
                help=None if circuit else "Để trống: hệ thống tự cân pha",
            ),
            EditField(
                key="dedicated", label="Mạch riêng", kind="bool", group=G_POWER, nullable=False
            ),
        ]
        if values.get("circuit_group") != SPARE_GROUP or values.get("device_ids"):
            fields.append(
                EditField(
                    key="device_ids",
                    label="Thiết bị",
                    kind="multiselect",
                    group="Thiết bị",
                    options=self._device_options(entity_id, values),
                    help="Chọn thiết bị đang ở mạch khác sẽ chuyển nó sang mạch này",
                )
            )
        title = f"Sửa mạch {circuit.name}" if circuit else "Thêm mạch"
        return self._entity_form("circuit", entity_id, title, fields, values)

    # Nhóm RCD

    def _rcd_form(self, entity_id: str, given: Mapping[str, Any]) -> EntityForm:
        groups = {g.rcd_group_id: g for g in self.payload.rcd_groups}
        group: RcdGroup = self._get(groups, entity_id, "nhóm RCD")
        values = {
            "name": group.name,
            "implementation": group.implementation,
            "required_idn_ma": group.required_idn_ma,
            "required_type": group.required_type,
            **given,
        }
        fields = [
            EditField(key="name", label="Tên nhóm", kind="text", group=G_INFO, required=True),
            EditField(
                key="implementation",
                label="Cách bảo vệ",
                kind="select",
                group=G_POWER,
                required=True,
                nullable=False,
                options=[EditOption(value=k, label=v) for k, v in IMPLEMENTATIONS.items()],
            ),
            EditField(
                key="required_idn_ma",
                label="IΔn yêu cầu",
                kind="number",
                unit="mA",
                group=G_POWER,
                minimum=1,
                step=1,
            ),
            EditField(
                key="required_type",
                label="Loại RCD",
                kind="select",
                group=G_POWER,
                options=[EditOption(value=t, label=f"Loại {t}") for t in RCD_TYPES],
            ),
        ]
        return self._entity_form(
            "rcd_group", entity_id, f"Sửa nhóm RCD {group.name}", fields, values
        )

    # --- thao tác ------------------------------------------------------------------------------

    def operations(self, operations: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for raw in operations:
            op = DraftOperation.model_validate(raw)
            if op.op == "set" and op.path == FORM_PATH:
                if not isinstance(op.value, dict) or not op.entity_id:
                    raise ValueError("Form cần entity_id và value là object các ô nhập")
                edit = {
                    "panel": self._edit_panel,
                    "circuit": self._edit_circuit,
                    "rcd_group": self._edit_rcd,
                }.get(op.entity_type)
                if edit is None:
                    raise ValueError("Form có cho: panel, circuit, rcd_group")
                out += edit(op.entity_id, dict(op.value), op.reason)
            elif op.op == "add" and self._compact(op):
                assert isinstance(op.value, dict)
                add = self._add_panel if op.entity_type == "panel" else self._add_circuit
                out += add(dict(op.value), op.reason)
            else:
                out.append(op.model_dump(mode="json"))
        return out

    @staticmethod
    def _compact(op: DraftOperation) -> bool:
        """``add`` từ form không mang trường bắt buộc của thực thể đầy đủ."""
        full = {"panel": "envelope_m", "circuit": "kind"}.get(op.entity_type)
        return full is not None and isinstance(op.value, dict) and full not in op.value

    @staticmethod
    def _set(entity_type: str, entity_id: str, path: str, value: JsonValue, reason: str) -> dict:
        return {
            "op": "set",
            "entity_type": entity_type,
            "entity_id": entity_id,
            "path": path,
            "value": value,
            "reason": reason,
        }

    def _known(self, form: EntityForm, values: Mapping[str, Any]) -> None:
        """Từ chối ô lạ, ô bắt buộc để trống và giá trị ngoài danh sách chọn."""
        fields = {f.key: f for f in form.fields}
        for key, value in values.items():
            field = fields.get(key)
            if field is None:
                raise ValueError(f"Trường không sửa được: {key}")
            if value is None or value == "":
                if field.required or not field.nullable:
                    raise ValueError(f"{field.label}: không được để trống")
            elif field.kind == "select" and value not in [o.value for o in field.options]:
                raise ValueError(f"{field.label}: lựa chọn không hợp lệ")
            elif field.kind == "multiselect" and (
                not isinstance(value, list) or not {*value} <= {o.value for o in field.options}
            ):
                raise ValueError(f"{field.label}: có lựa chọn không hợp lệ")
            elif field.kind == "number" and (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or (field.minimum is not None and value < field.minimum)
            ):
                raise ValueError(f"{field.label}: giá trị không hợp lệ")

    def _location(
        self, panel_id: str | None, panel: Panel | None, values: Mapping[str, Any]
    ) -> MainPanelCheck | None:
        x, y = values.get("x_m"), values.get("y_m")
        if x is None and y is None:
            return None
        if x is None or y is None:
            raise ValueError("Vị trí tủ cần cả X và Y")
        return self._check(panel_id, panel, values)

    def _edit_panel(self, panel_id: str, given: dict[str, Any], reason: str) -> list[dict]:
        panel: Panel = self._get(self.panels, panel_id, "tủ")
        form = self._panel_form(
            panel_id, {k: v for k, v in given.items() if k not in _LOCATION_KEYS}
        )
        self._known(form, given)
        out = []
        if "name" in given:
            name = _text(given, "name", "Tên tủ")
            if name in {p.name for p in self.payload.panels if p.panel_id != panel_id}:
                raise ValueError(f"Đã có tủ tên {name}")
            out.append(self._set("panel", panel_id, "name", name, reason))
        if "served_storey_ids" in given:
            out.append(
                self._set(
                    "panel", panel_id, "served_storey_ids", given["served_storey_ids"] or [], reason
                )
            )
        values = self._panel_values(panel, given)
        if "upstream_panel_id" in given or "phases" in given:
            out += self._supply(panel, values, given, reason)
        if _LOCATION_KEYS & set(given):
            check = self._location(panel_id, panel, values)
            if "storey_id" in given:
                out.append(self._set("panel", panel_id, "storey_id", given["storey_id"], reason))
            location = check.location.model_dump(mode="json") if check else None
            out.append(self._set("panel", panel_id, "location", location, reason))
        return out

    def _supply(
        self, panel: Panel, values: Mapping[str, Any], given: Mapping[str, Any], reason: str
    ) -> list[dict]:
        """Đổi tủ cấp nguồn hoặc số pha: feeder của tủ đổi theo."""
        source = self.panels[str(values["upstream_panel_id"])]
        phases = str(values["phases"]).split(",")
        if not {*phases} <= {*source.phases}:
            raise ValueError(f"Tủ cấp nguồn {source.name} không có pha {', '.join(phases)}")
        children = [
            self.panels[f.downstream_panel_id]
            for f in self.payload.feeders
            if f.upstream_panel_id == panel.panel_id and f.downstream_panel_id in self.panels
        ]
        for child in children:
            if not {*child.phases} <= {*phases}:
                raise ValueError(f"Tủ {child.name} nhận điện từ tủ này cần pha {child.phases}")
        out = []
        feeder = self.feeder_of.get(panel.panel_id)
        if feeder is None:
            out.append(self._add(self._feeder(panel.panel_id, panel.name, source, phases), reason))
        elif "upstream_panel_id" in given:
            out.append(
                self._set("feeder", feeder.feeder_id, "upstream_panel_id", source.panel_id, reason)
            )
        if "phases" in given:
            out.append(self._set("panel", panel.panel_id, "phases", phases, reason))
            if feeder is not None:
                out.append(self._set("feeder", feeder.feeder_id, "phases", phases, reason))
            # Mạch đang nằm trên pha không còn: đưa về pha còn lại, không khóa để engine cân lại.
            for circuit in self.payload.circuits:
                if circuit.panel_id == panel.panel_id and not {*circuit.phases} <= {*phases}:
                    if len(circuit.phases) == 3:
                        raise ValueError(f"Mạch {circuit.name} cần 3 pha")
                    out.append(
                        self._set("circuit", circuit.circuit_id, "phases", [phases[0]], reason)
                    )
        return out

    def _feeder(self, panel_id: str, name: str, source: Panel, phases: list[str]) -> Feeder:
        project_id = self.context.source_refs.project_id
        meta = rule_meta(self.context, "feeder", panel_id, [])
        return Feeder(
            feeder_id=topology_id(project_id, "feeder", panel_id),
            name=f"{source.name} → {name}",
            upstream_panel_id=source.panel_id,
            downstream_panel_id=panel_id,
            phases=phases,  # type: ignore[arg-type]
            p_installed_w=0.0,
            simultaneity_factor=None,
            p_demand_w=None,
            power_factor=None,
            ib_a=None,
            meta=meta.model_copy(
                update={"origin": "engineer", "locked_fields": ["upstream_panel_id"]}
            ),
        )

    @staticmethod
    def _add(entity: Panel | Feeder | Circuit, reason: str) -> dict:
        kind = {Panel: "panel", Feeder: "feeder", Circuit: "circuit"}[type(entity)]
        return {
            "op": "add",
            "entity_type": kind,
            "value": entity.model_dump(mode="json"),
            "reason": reason,
        }

    def _new_key(self, given: Mapping[str, Any]) -> str:
        return f"engineer:{self.version}:{canonical_hash(dict(given))[:16]}"

    def _add_panel(self, given: dict[str, Any], reason: str) -> list[dict]:
        rest = {k: v for k, v in given.items() if k not in _LOCATION_KEYS - {"storey_id"}}
        self._known(
            self._panel_form(None, {k: v for k, v in given.items() if k not in {"x_m", "y_m"}}),
            given,
        )
        values = self._panel_values(None, given)
        if values["storey_id"] is None or self.main is None:
            raise ValueError("Đặt tủ tổng trước khi thêm tủ tầng")
        name = _text(values, "name", "Tên tủ")
        if name in {p.name for p in self.payload.panels}:
            raise ValueError(f"Đã có tủ tên {name}")
        source = self.panels[str(values["upstream_panel_id"])]
        phases = str(values["phases"]).split(",")
        if not {*phases} <= {*source.phases}:
            raise ValueError(f"Tủ cấp nguồn {source.name} không có pha {', '.join(phases)}")
        panel_id = topology_id(self.context.source_refs.project_id, "panel", self._new_key(given))
        check = self._location(panel_id, None, values)
        size = check.envelope_m if check else self._default_size(str(values["mounting"]))
        locked = {k for k in rest if k != "upstream_panel_id"} | {"name", "storey_id"}
        if check:
            locked.add("location")
        meta = rule_meta(self.context, "panel", panel_id, [])
        panel = Panel(
            panel_id=panel_id,
            name=name,
            role="storey",
            storey_id=str(values["storey_id"]),
            served_storey_ids=values["served_storey_ids"] or [],
            phases=phases,  # type: ignore[arg-type]
            envelope_m=size,
            location=check.location if check else None,
            meta=meta.model_copy(update={"origin": "engineer", "locked_fields": sorted(locked)}),
        )
        return [
            self._add(panel, reason),
            self._add(self._feeder(panel_id, name, source, phases), reason),
        ]

    def _default_size(self, mounting: str) -> Any:
        found = envelope_for(
            self.context.panel_envelopes, "storey", self.context.supply.phases, mounting
        )
        if found is None:
            raise ValueError("Playbook chưa có kích thước tủ dự kiến cho tủ tầng")
        return found.dimensions_m

    def _number(self, values: Mapping[str, Any], circuit_id: str | None) -> int:
        number = values["number"]
        if int(number) != number:
            raise ValueError("Số thứ tự mạch phải là số nguyên")
        for other in self.payload.circuits:
            same = other.panel_id == values["panel_id"] and other.number == int(number)
            if same and other.circuit_id != circuit_id:
                raise ValueError(f"Số {int(number)} đã dùng cho mạch {other.name} trong tủ này")
        return int(number)

    def _phases(self, values: Mapping[str, Any], panel: Panel, devices: Sequence[str]) -> list[str]:
        known = {d.device_id: d for d in self.context.devices}
        needs3 = any(known[i].phases_required == 3 for i in devices if i in known)
        if values.get("phases"):
            phases = str(values["phases"]).split(",")
        else:
            phases = list(panel.phases) if needs3 else [panel.phases[0]]
        if not {*phases} <= {*panel.phases}:
            raise ValueError(f"Tủ {panel.name} không có pha {', '.join(phases)}")
        if needs3 and len(phases) != 3:
            raise ValueError("Mạch có thiết bị 3 pha nên phải dùng 3 pha")
        return phases

    def _device_moves(self, circuit_id: str, device_ids: Sequence[str], reason: str) -> list[dict]:
        return [
            {
                "op": "move_to",
                "entity_type": "device",
                "entity_id": device_id,
                "path": "circuit_id",
                "value": circuit_id,
                "reason": reason,
            }
            for device_id in device_ids
        ]

    def _edit_circuit(self, circuit_id: str, given: dict[str, Any], reason: str) -> list[dict]:
        circuit: Circuit = self._get(self.circuits, circuit_id, "mạch")
        self._known(self._circuit_form(circuit_id, _no_devices(given)), given)
        values = self._circuit_values(circuit, given)
        panel = self.panels[str(values["panel_id"])]
        devices = list(values["device_ids"] or [])
        kind, _ = self._groups()[str(values["circuit_group"])]
        if kind == "spare" and devices:
            raise ValueError("Mạch dự phòng không có thiết bị; bỏ chọn thiết bị trước")

        def put(path: str, value: JsonValue) -> dict:
            return self._set("circuit", circuit_id, path, value, reason)

        out: list[dict] = []
        if "panel_id" in given and panel.panel_id != circuit.panel_id:
            out.append(
                {**put("panel_id", panel.panel_id), "op": "move_to"},
            )
        if "number" in given:
            out.append(put("number", self._number(values, circuit_id)))
        if "name" in given:
            out.append(put("name", _text(given, "name", "Tên mạch")))
        if "circuit_group" in given:
            out += [put("circuit_group", values["circuit_group"]), put("kind", kind)]
        if "dedicated" in given:
            out.append(put("dedicated", bool(given["dedicated"])))
        added = [i for i in devices if i not in circuit.device_ids]
        kept = [i for i in circuit.device_ids if i in devices]
        out += self._device_moves(circuit_id, added, reason)
        if len(kept) != len(circuit.device_ids):
            out.append(put("device_ids", [*kept, *added]))
        if "phases" in given:
            out.append(put("phases", self._phases(values, panel, devices)))
        elif not {*circuit.phases} <= {*panel.phases}:
            # Tủ mới không có pha cũ của mạch.
            out.append(put("phases", self._phases({}, panel, devices)))
        return out

    def _add_circuit(self, given: dict[str, Any], reason: str) -> list[dict]:
        self._known(self._circuit_form(None, _no_devices(given)), given)
        values = self._circuit_values(None, given)
        if not values.get("circuit_group"):
            raise ValueError("Nhóm mạch: không được để trống")
        if values["panel_id"] is None:
            raise ValueError("Tủ: không được để trống")
        panel = self.panels[str(values["panel_id"])]
        kind, _ = self._groups()[str(values["circuit_group"])]
        devices = list(values["device_ids"] or [])
        if kind == "spare" and devices:
            raise ValueError("Mạch dự phòng không có thiết bị")
        circuit_id = stable_id(self.context.source_refs.project_id, "circuit", self._new_key(given))
        locked = {k for k in given if k != "phases" or given[k]} | {"name", "circuit_group"}
        meta = rule_meta(self.context, "circuit", circuit_id, devices)
        circuit = Circuit(
            circuit_id=circuit_id,
            panel_id=panel.panel_id,
            name=_text(values, "name", "Tên mạch"),
            number=self._number(values, None),
            kind=kind,  # type: ignore[arg-type]
            circuit_group=str(values["circuit_group"]),
            device_ids=[],
            phases=self._phases(values, panel, devices),  # type: ignore[arg-type]
            p_installed_w=None,
            demand_factor=None,
            p_demand_w=None,
            power_factor=None,
            ib_a=None,
            rcd_group_id=None,
            dedicated=bool(values["dedicated"]),
            meta=meta.model_copy(update={"origin": "engineer", "locked_fields": sorted(locked)}),
        )
        return [self._add(circuit, reason), *self._device_moves(circuit_id, devices, reason)]

    def _edit_rcd(self, group_id: str, given: dict[str, Any], reason: str) -> list[dict]:
        self._known(self._rcd_form(group_id, given), given)
        if "name" in given:
            given["name"] = _text(given, "name", "Tên nhóm")
        idn = given.get("required_idn_ma")
        if idn is not None:
            if int(idn) != idn:
                raise ValueError("IΔn yêu cầu phải là số nguyên mA")
            given["required_idn_ma"] = int(idn)
        return [self._set("rcd_group", group_id, k, v, reason) for k, v in given.items()]
