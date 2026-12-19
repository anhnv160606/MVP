"""Tên thiết bị điện tất định (docs/architecture.md §10.8, F042).

Tên gốc lấy theo thứ tự: tên Agent/kỹ sư ghi (``properties.name_base``) → tên đèn catalog (đèn, F041)
→ tên lớp phụ tải / lớp đầu cuối trong playbook → nhãn loại thiết bị. Điểm chờ: "Điểm chờ – <tên thiết
bị được cấp điện>". Trong một phòng, các thiết bị trùng tên gốc được đánh số 1, 2, ... theo
``proposed_id`` (sắp tự nhiên). Thiết bị kỹ sư đã khóa trường ``name`` giữ nguyên tên.
Nhãn dưới đây là chữ hiển thị, không phải giá trị kỹ thuật.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from contracts.placement import PlacedDevice
from engines.terminals.points import serves_of
from engines.validation.placements import SWITCH_PROPERTY

NAME_BASE_PROPERTY = "name_base"  # tên gốc do Agent/API ghi trong PlacementProposal.name
LUMINAIRE_PROPERTY = "luminaire"  # F041
TERMINAL_POINT_LABEL = "Điểm chờ"
TYPE_LABELS: dict[str, str] = {
    "outlet": "Ổ cắm",
    "light": "Đèn",
    "switch": "Công tắc",
    "junction_box": "Hộp nối",
    "appliance": "Thiết bị điện",
    "isolator": "Cầu dao cách ly",
}


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _natural(key: str) -> list[object]:
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", key)]


def base_name(
    device: PlacedDevice,
    luminaires: Mapping[str, str],
    terminals: Mapping[str, str],
    loads: Mapping[str, str],
) -> str:
    """Tên gốc (chưa đánh số) của một thiết bị không phải điểm chờ."""
    given = _text(device.properties.get(NAME_BASE_PROPERTY))
    if given:
        return given
    tc = terminals.get(device.terminal_class_id or "")
    load = loads.get(device.load_class_id or "")
    candidates: list[str | None]
    if device.device_type == "light":
        info = device.properties.get(LUMINAIRE_PROPERTY)
        lum_id = info.get("id") if isinstance(info, dict) else None
        candidates = [luminaires.get(lum_id) if isinstance(lum_id, str) else None, tc, load]
    elif device.device_type == "switch":
        info = device.properties.get(SWITCH_PROPERTY)
        own = info.get("name") if isinstance(info, dict) else None
        candidates = [own if isinstance(own, str) else None, tc]
    else:
        candidates = [load, tc]
    found = next((c for c in map(_text, candidates) if c), None)
    return found or TYPE_LABELS.get(device.device_type, TYPE_LABELS["appliance"])


def _numbered(bases: Mapping[str, tuple[str, str, str]]) -> dict[str, str]:
    """``{device_id: (space_id, base, proposed_id)}`` → tên có số thứ tự khi trùng trong phòng."""
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for device_id, (space_id, base, proposed_id) in bases.items():
        groups.setdefault((space_id, base), []).append((proposed_id, device_id))
    names: dict[str, str] = {}
    for (_space, base), members in groups.items():
        members.sort(key=lambda m: (_natural(m[0]), m[1]))
        for i, (_pid, device_id) in enumerate(members):
            names[device_id] = base if len(members) == 1 else f"{base} {i + 1}"
    return names


def assign_names(
    devices: Sequence[PlacedDevice],
    *,
    luminaires: Mapping[str, str],
    terminals: Mapping[str, str],
    loads: Mapping[str, str],
    equipment_names: Mapping[str, str],
) -> list[PlacedDevice]:
    """Gán ``name`` cho mọi thiết bị. ``luminaires``/``terminals``/``loads``: mã → tên trong
    playbook; ``equipment_names``: id thiết bị IFC cần điểm chờ → tên phần tử IFC."""
    locked = {d.device_id for d in devices if "name" in d.meta.locked_fields and d.name}
    names = {d.device_id: d.name for d in devices if d.device_id in locked}
    regular = {
        d.device_id: (d.space_id, base_name(d, luminaires, terminals, loads), d.proposed_id)
        for d in devices
        if d.device_id not in locked and serves_of(d) is None
    }
    names.update(_numbered(regular))
    points: dict[str, tuple[str, str, str]] = {}
    for d in devices:
        serves = serves_of(d)
        if d.device_id in locked or serves is None:
            continue
        served = (
            names.get(serves)
            or _text(equipment_names.get(serves))
            or _text(terminals.get(d.terminal_class_id or ""))
            or TYPE_LABELS["appliance"]
        )
        points[d.device_id] = (d.space_id, f"{TERMINAL_POINT_LABEL} – {served}", d.proposed_id)
    names.update(_numbered(points))
    return [
        d if d.name == names.get(d.device_id) else d.model_copy(update={"name": names[d.device_id]})
        for d in devices
    ]
