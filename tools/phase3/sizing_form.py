"""Form chọn cáp, CB, vỏ tủ, ống/máng từ catalog cho kỹ sư (docs/architecture.md §8.3.1, §12.6, M11).

Danh sách cáp là các tiết diện engine 3.4 dùng được cho tuyến (``cable_options``); danh sách CB là
``protection_candidates``. Lưu xong ``SizingDraftService.modify`` khóa trường và kiểm tra lại 3.4–3.8.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from contracts.common import DraftOperation
from contracts.editing import EditField, EditOption, EntityForm
from contracts.playbook import CatalogItem
from contracts.sizing import LineSizing
from engines.sizing.cable import cable_options, line_owners
from engines.sizing.protection import protection_candidates
from tools.phase3.sizing_drafts import SizingDraftService

FORM_PATH = "form"
# khóa ô nhập → path của ``SizingDraftService.modify``
PATHS = {
    "line": {
        "cable_catalog_id": "cable.catalog_id",
        "protection_catalog_id": "protection.catalog_id",
    },
    "panel": {"cabinet_catalog_id": "cabinet_catalog_id"},
    "containment": {"catalog_id": "catalog_id"},
}


class SizingForms:
    def __init__(self, service: SizingDraftService):
        self.service = service
        self.ws = service.ws
        latest = service.latest()
        payload = service.payload_of(latest)
        if latest is None or payload is None:
            raise KeyError("sizing: chưa có draft")
        self.version = int(latest["version"])
        self.payload = payload
        self.catalog = {i.catalog_id: i for i in self.ws.playbook.catalog}

    def form(
        self, entity_type: str | None, entity_id: str | None, values: Mapping[str, Any]
    ) -> EntityForm:
        if entity_id is None:
            raise ValueError("Tiết diện tính từ tuyến và tủ: không thêm được bằng form")
        if entity_type == "line":
            key, title, fields, base, notes = self._line(entity_id)
        elif entity_type == "panel":
            key, title, fields, base, notes = self._panel(entity_id)
        elif entity_type == "containment":
            key, title, fields, base, notes = self._containment(entity_id)
        else:
            raise ValueError("Form có cho: line, panel, containment")
        return EntityForm(
            entity_type=entity_type,
            entity_id=key,
            title=title,
            draft_version=self.version,
            fields=fields,
            values={**base, **{k: v for k, v in values.items() if k in base}},
            notes=notes,
        )

    def _select(
        self, key: str, label: str, options: Sequence[tuple[str, str]], current: str, text: str
    ) -> EditField:
        """Lựa chọn hợp lệ, cộng mục đang dùng khi nó không còn trong danh sách."""
        rows = list(options)
        if current not in {value for value, _ in rows}:
            rows.insert(0, (current, f"{self._name(current)} (đang dùng)"))
        return EditField(
            key=key,
            label=label,
            kind="select",
            group="Catalog",
            required=True,
            nullable=False,
            options=[EditOption(value=value, label=name) for value, name in rows],
            help=text,
        )

    def _name(self, catalog_id: str) -> str:
        item = self.catalog.get(catalog_id)
        return item.display_name if item else catalog_id

    def _owner_name(self, owner_id: str) -> str:
        plan = self.ws.panels
        names = {c.circuit_id: c.name for c in plan.circuits}
        names |= {f.feeder_id: f.name for f in plan.feeders}
        return names.get(owner_id, owner_id)

    def _line(self, entity_id: str) -> tuple[str, str, list[EditField], dict[str, Any], list[str]]:
        line: LineSizing | None = next(
            (x for x in self.payload.lines if entity_id in (x.sizing_id, x.owner_id)), None
        )
        if line is None:
            raise ValueError(f"Không có tuyến cáp {entity_id} trong bản nháp")
        owner = next((o for o in line_owners(self.ws) if o.owner_id == line.owner_id), None)
        if owner is None:
            raise ValueError(f"Tuyến {line.owner_id} không có trong phương án tủ đã duyệt")
        cables = [
            (spec.catalog_id, f"{spec.designation} · Iz bảng {iz:g} A")
            for _section, iz, spec in cable_options(self.ws, line)
        ]
        breakers = [
            (catalog_id, item.display_name)
            for _in, _poles, catalog_id, item, _curve in protection_candidates(
                self.ws.playbook.catalog, owner.kinds, len(owner.phases), owner.rule
            )
        ]
        fields = [
            self._select(
                "cable_catalog_id",
                "Cáp",
                cables,
                line.cable.catalog_id,
                "Cùng vật liệu, cách điện và phương pháp lắp của tuyến",
            ),
            self._select(
                "protection_catalog_id",
                "CB bảo vệ",
                breakers,
                line.protection.catalog_id,
                "Đúng loại, số cực và đường cong cho phép",
            ),
        ]
        load, drop = line.overload, line.voltage_drop
        notes = [
            f"Hiện tại: Ib {load.ib_a:.1f} A, In {load.in_a:g} A, Iz {load.iz_a:.1f} A, "
            f"ΔU {drop.du_total_pct:.2f} % (giới hạn {drop.limit_pct:g} %)."
        ]
        base = {
            "cable_catalog_id": line.cable.catalog_id,
            "protection_catalog_id": line.protection.catalog_id,
        }
        return line.sizing_id, f"Cáp và CB: {self._owner_name(line.owner_id)}", fields, base, notes

    def _items(self, category: str) -> list[CatalogItem]:
        items = [i for i in self.ws.playbook.catalog if i.category == category]
        return sorted(items, key=lambda i: (i.display_name, i.catalog_id))

    def _panel(self, entity_id: str) -> tuple[str, str, list[EditField], dict[str, Any], list[str]]:
        found = next((p for p in self.payload.panel_selections if p.panel_id == entity_id), None)
        if found is None:
            raise ValueError(f"Không có tủ {entity_id} trong bản nháp tiết diện")
        name = next((p.name for p in self.ws.panels.panels if p.panel_id == entity_id), entity_id)
        options = [(i.catalog_id, i.display_name) for i in self._items("cabinet")]
        field = self._select(
            "cabinet_catalog_id",
            "Vỏ tủ",
            options,
            found.cabinet_catalog_id,
            "Vỏ không đủ chỗ vẫn lưu được nhưng báo lỗi",
        )
        note = f"Đang dùng {found.modules_used:g}/{found.modules_available} module."
        base = {"cabinet_catalog_id": found.cabinet_catalog_id}
        return entity_id, f"Vỏ tủ {name}", [field], base, [note]

    def _containment(
        self, entity_id: str
    ) -> tuple[str, str, list[EditField], dict[str, Any], list[str]]:
        found = next(
            (c for c in self.payload.containment_sizings if c.containment_id == entity_id), None
        )
        if found is None:
            raise ValueError(f"Không có ống/máng {entity_id} trong bản nháp tiết diện")
        category = "conduit" if found.kind == "conduit" else "tray"
        options = [(i.catalog_id, i.display_name) for i in self._items(category)]
        field = self._select(
            "catalog_id", "Cỡ ống / máng", options, found.catalog_id, "Lấy từ catalog playbook"
        )
        note = f"Độ đầy hiện tại {found.fill_pct:.0f} % (giới hạn {found.fill_limit_pct:g} %)."
        return entity_id, "Cỡ ống / máng", [field], {"catalog_id": found.catalog_id}, [note]

    def operations(self, operations: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for raw in operations:
            op = DraftOperation.model_validate(raw)
            if op.op != "set" or op.path != FORM_PATH:
                out.append(op.model_dump(mode="json"))
                continue
            if not isinstance(op.value, dict) or not op.entity_id:
                raise ValueError("Form cần entity_id và value là object các ô nhập")
            form = self.form(op.entity_type, op.entity_id, {})
            fields = {f.key: f for f in form.fields}
            for key, value in op.value.items():
                field = fields.get(key)
                if field is None:
                    raise ValueError(f"Trường không sửa được: {key}")
                if value not in [o.value for o in field.options]:
                    raise ValueError(f"{field.label}: lựa chọn không hợp lệ")
                out.append(
                    {
                        "op": "set",
                        "entity_type": op.entity_type,
                        "entity_id": form.entity_id,
                        "path": PATHS[op.entity_type][key],
                        "value": value,
                        "reason": op.reason,
                    }
                )
        return out
