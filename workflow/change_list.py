"""Danh sách thay đổi giữa hai bộ payload và phần cần trả lại khi hoàn tác (docs/agent-flow.md §5.2).

Hàm thuần trên payload JSON đã lưu. Chỉ nêu trường thiết kế kỹ sư đọc được, không nêu số trung gian.
Ống/máng gom lại cho cả nhà nên id sinh lại; danh sách chỉ nêu ống/máng đổi loại hoặc đổi cỡ.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from contracts.changes import ChangeCause, DesignChange, ValueChange
from contracts.common import Stage
from engines.reconcile.sizing import SHARED

Payload = Mapping[str, Any]

_NOT_DESIGN = frozenset({"meta", "device_id", "ifc_global_id"})


@dataclass(frozen=True)
class Section:
    key: str
    entity_type: str
    id_field: str
    shown: tuple[str, ...]  # trường nêu trong danh sách; rỗng = mọi trường trừ meta và id
    editable: tuple[
        str, ...
    ] = ()  # trường người dùng chọn: hoàn tác so và trả lại đúng các trường này
    regrouped: bool = False  # id sinh lại sau mỗi lần gom: không nêu thêm/bớt


_PANEL = ("name", "role", "storey_id", "phases", "location", "envelope_m")
_FEEDER = ("name", "upstream_panel_id", "phases", "simultaneity_factor")
_CIRCUIT = (
    "name",
    "panel_id",
    "kind",
    "circuit_group",
    "device_ids",
    "phases",
    "rcd_group_id",
    "dedicated",
    "demand_factor",
)
_RCD = ("name", "panel_id", "circuit_ids", "implementation", "required_idn_ma", "required_type")
_LOAD = ("p_demand_w", "ib_a")  # số tính ra, nêu để thấy feeder phía trên đổi theo
_ROUTE = ("riser_id", "stops", "via_points")
_RISER = ("kind", "axis_point_m")
_LINE = ("cable", "protection")

SECTIONS: Mapping[Stage, tuple[Section, ...]] = {
    Stage.DEVICES: (Section("devices", "device", "device_id", ()),),
    Stage.PANELS: (
        Section("panels", "panel", "panel_id", _PANEL, _PANEL),
        Section("feeders", "feeder", "feeder_id", _FEEDER + _LOAD, _FEEDER),
        Section("circuits", "circuit", "circuit_id", _CIRCUIT + _LOAD, _CIRCUIT),
        Section("rcd_groups", "rcd_group", "rcd_group_id", _RCD, _RCD),
    ),
    Stage.ROUTING: (
        Section("risers", "riser", "riser_id", _RISER, _RISER),
        Section("routes", "route", "route_id", (*_ROUTE, "path", "length_total_m"), _ROUTE),
        Section("containments", "containment", "containment_id", ("kind",), ("kind",), True),
    ),
    Stage.SIZING: (
        Section("lines", "line", "sizing_id", _LINE, _LINE),
        Section("rcd_selections", "rcd_group", "rcd_group_id", ("protection",)),
        Section(
            "panel_selections",
            "panel",
            "panel_id",
            ("main_protection", "cabinet_catalog_id"),
            ("cabinet_catalog_id",),
        ),
        Section(
            "containment_sizings",
            "containment",
            "containment_id",
            ("size_label",),
            ("catalog_id",),
            True,
        ),
    ),
}


def _by_id(payload: Payload | None, section: Section) -> dict[str, dict[str, Any]]:
    items = (payload or {}).get(section.key) or []
    return {str(e[section.id_field]): e for e in items}


def _path(route: Mapping[str, Any]) -> list[list[float]]:
    """Các đỉnh của tuyến, bỏ chỗ cắt đoạn trên cùng một đường thẳng."""
    segments = route.get("segments") or []
    if not segments:
        return []
    points = [segments[0]["start"], *(s["end"] for s in segments)]
    turns = [[round(float(p[a]), 3) for a in "xyz"] for p in points]
    result = [turns[0]]
    for now, after in zip(turns[1:], turns[2:], strict=False):
        last = result[-1]
        moved = [i for i in range(3) if now[i] != last[i]]
        next_moved = [i for i in range(3) if after[i] != now[i]]
        same = moved == next_moved and all(
            (now[i] - last[i]) * (after[i] - now[i]) > 0 for i in moved
        )
        if moved and not same:
            result.append(now)
    return [*result, turns[-1]]


def _protection(spec: Mapping[str, Any] | None) -> str | None:
    if spec is None:
        return None
    text = f"{str(spec['kind']).upper()} {spec['in_a']:g} A {spec['poles']}P"
    if spec.get("curve"):
        text += f" loại {spec['curve']}"
    if spec.get("idn_ma"):
        text += f" {spec['idn_ma']} mA"
    return text


def _shown(section: Section, entity: Mapping[str, Any], name: str) -> Any:
    if name == "path":
        return _path(entity)
    value = entity.get(name)
    if name == "cable" and value is not None:
        return value["designation"]
    if name in ("protection", "main_protection"):
        return _protection(value)
    return value


def _rounded(value: Any) -> Any:
    """Bỏ sai số cộng dồn của số thực: 45.91884057971014 và ...015 là một giá trị."""
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, Mapping):
        return {k: _rounded(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_rounded(v) for v in value]
    return value


def _identity(entity: Mapping[str, Any], name: str) -> Any:
    """Giá trị để so sánh: cáp/CB so theo catalog, không theo số tính kèm."""
    if name == "path":
        return _path(entity)
    value = entity.get(name)
    if name == "cable" and value is not None:
        return (value["catalog_id"], value["designation"])
    if name in ("protection", "main_protection") and value is not None:
        return (value["catalog_id"], _protection(value))
    return _rounded(value)


def _names(section_fields: tuple[str, ...], *entities: Mapping[str, Any]) -> tuple[str, ...]:
    if section_fields:
        return section_fields
    return tuple(sorted({k for e in entities for k in e} - _NOT_DESIGN))


def entity_names(panels: Payload | None) -> dict[str, str]:
    """Tên tủ, mạch, feeder, nhóm RCD theo id."""
    names: dict[str, str] = {}
    for section in SECTIONS[Stage.PANELS]:
        names |= {i: str(e["name"]) for i, e in _by_id(panels, section).items()}
    return names


def _label(section: Section, entity: Mapping[str, Any], names: Mapping[str, str]) -> str:
    key = str(entity[section.id_field])
    if section.key in ("routes", "lines"):
        owner = str(entity["owner_id"])
        return f"{'Tuyến' if section.key == 'routes' else 'Cáp, CB'} {names.get(owner, owner)}"
    if section.key == "risers":
        return "Trục đứng"
    if section.regrouped:
        return f"Ống/máng {key[:8]}"
    return str(entity.get("name") or names.get(key) or entity.get("proposed_id") or key)


@dataclass(frozen=True)
class StageCause:
    """Vì sao một stage có version mới trong đợt này."""

    direct: bool  # người dùng sửa chính stage này; False: tính lại theo stage trước
    # sửa trực tiếp: entity_id (hoặc owner_id) → lý do ghi trong thao tác; None: cả stage là sửa trực tiếp
    touched: Mapping[str, str] | None = None
    report: Mapping[str, Any] = field(default_factory=dict)  # ``ReconcileReport`` dạng JSON


def _changed_fields(
    section: Section, before: Mapping[str, Any], after: Mapping[str, Any], direct: bool
) -> list[ValueChange]:
    fields = [
        ValueChange(
            path=name, before=_shown(section, before, name), after=_shown(section, after, name)
        )
        for name in _names(section.shown, before, after)
        if _identity(before, name) != _identity(after, name)
    ]
    if fields or not direct:
        return fields
    locks = [sorted((e.get("meta") or {}).get("locked_fields") or []) for e in (before, after)]
    if locks[0] != locks[1]:  # chỉ khóa hoặc mở khóa
        fields.append(ValueChange(path="locked_fields", before=locks[0], after=locks[1]))
    return fields


def _why(
    cause: StageCause, ids: tuple[str, ...], kind: str, reasons: Mapping[str, str | None]
) -> tuple[ChangeCause, str]:
    if cause.direct:
        if cause.touched is None:
            return "direct", ""
        for key in ids:
            if key in cause.touched:
                return "direct", cause.touched[key]
        if kind != "modified" and not reasons:
            return "direct", next(iter(cause.touched.values()), "")
        return "dependency", "tính lại theo phần vừa sửa"
    reason = next((reasons[k] for k in ids if reasons.get(k)), None)
    if reason == SHARED:
        return "shared_containment", reason
    return "dependency", reason or "tính lại theo stage trước"


def stage_changes(
    stage: Stage,
    before: Payload | None,
    after: Payload,
    cause: StageCause,
    names: Mapping[str, str],
) -> list[DesignChange]:
    """Thay đổi của một stage; phần tử giữ khóa mà không còn đạt được nêu là ``kept_locked``."""
    entities = cause.report.get("entities") or []
    reasons = {str(e["entity_id"]): e.get("reason") for e in entities}
    result: list[DesignChange] = []
    labels: dict[str, tuple[str, str, str]] = {}
    for section in SECTIONS[stage]:
        old, new = _by_id(before, section), _by_id(after, section)
        for key in [*new, *(k for k in old if k not in new)]:
            entity = new.get(key) or old[key]
            label = _label(section, entity, names)
            ids = tuple(dict.fromkeys((key, str(entity.get("owner_id") or key))))
            for i in ids:
                labels.setdefault(i, (section.entity_type, key, label))
            fields: list[ValueChange] = []
            if key in old and key in new:
                kind = "modified"
                fields = _changed_fields(section, old[key], new[key], cause.direct)
                if not fields:
                    continue
            elif section.regrouped:
                continue
            else:
                kind = "added" if key in new else "removed"
            why, reason = _why(cause, ids, kind, reasons)
            result.append(
                DesignChange(
                    stage=stage,
                    entity_type=section.entity_type,
                    entity_id=key,
                    label=label,
                    kind=kind,  # type: ignore[arg-type]
                    fields=fields,
                    cause=why,
                    reason=reason,
                )
            )
    messages = {
        str(i.get("entity_id")): str(i.get("message")) for i in cause.report.get("issues") or []
    }
    for entity in entities:
        if entity["status"] != "lock_conflict":
            continue
        key = str(entity["entity_id"])
        entity_type, target, label = labels.get(key, (str(entity["entity_type"]), key, key))
        result.append(
            DesignChange(
                stage=stage,
                entity_type=entity_type,
                entity_id=target,
                label=label,
                kind="kept_locked",
                cause="dependency",
                reason=messages.get(key) or entity.get("reason") or "trường đã khóa không còn đạt",
            )
        )
    return result


# --- hoàn tác -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Restore:
    """``entities``: section → id → phần tử cần đặt lại (``None`` = bỏ). ``kept``: nhãn phần tử đã bị
    sửa tiếp nên giữ nguyên."""

    entities: Mapping[str, Mapping[str, dict[str, Any] | None]]
    kept: list[str]


def _locks(entity: Mapping[str, Any]) -> dict[str, list[str]]:
    meta = entity.get("meta") or {}
    keys = ("locked_fields", "agent_locked_fields")
    return {k: sorted(meta.get(k) or []) for k in keys if "meta" in entity}


def restore_entities(
    stage: Stage, before: Payload, after: Payload, current: Payload, names: Mapping[str, str]
) -> Restore:
    """Phần tử còn đúng giá trị sau của đợt thì trả về giá trị trước; đã bị sửa tiếp thì giữ."""
    entities: dict[str, dict[str, dict[str, Any] | None]] = {}
    kept: list[str] = []
    for section in SECTIONS[stage]:
        if not section.editable and section.shown:
            continue  # chỉ là kết quả tính
        old, new, now = (_by_id(p, section) for p in (before, after, current))
        chosen: dict[str, dict[str, Any] | None] = {}
        for key in [*new, *(k for k in old if k not in new)]:
            a, b, c = old.get(key), new.get(key), now.get(key)
            fields = _names(section.editable, *(e for e in (a, b) if e is not None))
            if a is not None and b is not None:
                differ = [f for f in fields if _identity(a, f) != _identity(b, f)]
                if not differ and _locks(a) == _locks(b):
                    continue
                if c is None or _locks(c) != _locks(b):
                    same = False
                else:
                    same = all(_identity(c, f) == _identity(b, f) for f in differ)
                value: dict[str, Any] | None = None
                if same and c is not None:
                    value = {**c, **{f: a[f] for f in differ}}
                    if "meta" in a:
                        value["meta"] = {**c["meta"], **_locks(a), "origin": a["meta"]["origin"]}
            elif section.regrouped:
                continue
            elif b is not None:  # đợt này thêm
                if c is None:
                    continue
                same = _locks(c) == _locks(b) and all(
                    _identity(c, f) == _identity(b, f) for f in fields
                )
                value = None
            else:  # đợt này xóa
                same, value = c is None, a
            if same:
                chosen[key] = value
            else:
                kept.append(_label(section, c or b or a or {}, names))
        if chosen:
            entities[section.key] = chosen
    return Restore(entities, kept)
