"""Bảng chiều cao cho kỹ sư xác nhận và cách áp phần đã xác nhận vào bản nhận dạng."""

from __future__ import annotations

import math

from contracts.building_draft import (
    BuildingDraft,
    DraftBeam,
    DraftRoom,
    DraftStorey,
    DraftValue,
    DxfConfirmation,
    Measure,
)
from dxf_engine.reading import DxfError

_SAME_M = 1e-6
_MAX_M = 100.0
_GROUPS = {
    "bed": "Giường",
    "table": "Bàn, tủ đầu giường",
    "counter": "Bàn bếp, chậu rửa",
    "wardrobe": "Tủ",
    "other": "Đồ đạc khác",
}


def value_table(draft: BuildingDraft) -> list[DraftValue]:
    rows = []
    for n, s in enumerate(draft.storeys):
        for key, label, measure, _ in _entries(s, first=n == 0):
            rows.append(
                DraftValue(
                    key=key, storey_key=s.storey_key, label=label,
                    value_m=measure.value_m, source=measure.source,
                )
            )  # fmt: skip
        for r in _ceiling_rooms(s):
            rows.append(
                DraftValue(
                    key=f"{r.room_key}.ceiling", storey_key=s.storey_key, label=f"Trần {r.name or 'vùng chưa có tên'} {r.area_m2:.1f} m²",
                    value_m=None, source=None,
                )
            )  # fmt: skip
    return rows


def _entries(s: DraftStorey, *, first: bool) -> list[tuple[str, str, Measure, list[Measure]]]:
    """(khóa, nhãn, giá trị đại diện, mọi chỗ dùng giá trị đó)."""
    out: list[tuple[str, str, Measure, list[Measure]]] = []
    if first:
        out.append((f"{s.storey_key}.elevation", "Cao độ sàn", s.elevation, [s.elevation]))
    label = "Cao tường chắn mái" if s.roof else "Chiều cao tầng"
    tall = [w.height for w in s.walls if not w.low]
    out.append((f"{s.storey_key}.height", label, s.height, [s.height, *tall]))
    slab = s.slab_thickness
    out.append((f"{s.storey_key}.slab", "Dày sàn", slab, [slab]))
    low = [w.height for w in s.walls if w.low]
    if low:
        out.append((f"{s.storey_key}.low_wall", "Cao tường lửng", low[0], low))
    groups: dict[tuple[str, str, float, float], list[int]] = {}
    for i, o in enumerate(s.openings):
        key = (o.kind, o.tag, o.height.value_m, o.sill.value_m)
        groups.setdefault(key, []).append(i)
    for (kind, tag, _, _), items in groups.items():
        same = [s.openings[i] for i in items]
        name = f"{'Cửa đi' if kind == 'door' else 'Cửa sổ'} {tag or 'không mã'}"
        key_ = same[0].opening_key
        out.append((f"{key_}.height", f"{name}: cao", same[0].height, [o.height for o in same]))
        if kind == "window":
            out.append((f"{key_}.sill", f"{name}: bệ", same[0].sill, [o.sill for o in same]))
    depths: dict[tuple[float, str], list[DraftBeam]] = {}
    for beam in s.beams:
        depths.setdefault((beam.depth.value_m, beam.depth.source), []).append(beam)
    for (_, source), beams in depths.items():
        label = "Dầm: cao" if source == "drawing" else f"{len(beams)} dầm không ghi tiết diện: cao"
        out.append((f"{beams[0].beam_key}.depth", label, beams[0].depth, [b.depth for b in beams]))
    for group, label in _GROUPS.items():
        same_kind = [f.height for f in s.furniture if f.group == group]
        if same_kind:
            out.append((f"{s.storey_key}.{group}", f"{label}: cao", same_kind[0], same_kind))
    return out


def _ceiling_rooms(s: DraftStorey) -> list[DraftRoom]:
    """Vùng có thể có trần; hộp kỹ thuật (dưới 1 m²) thì không."""
    return [r for r in s.rooms if r.area_m2 >= 1]


def apply_confirmation(draft: BuildingDraft, confirmation: DxfConfirmation) -> BuildingDraft:
    """Áp số kỹ sư xác nhận hoặc nhập. Còn giả định chưa xác nhận → ``VALUES_UNCONFIRMED``."""
    done = draft.model_copy(deep=True)
    values = dict(confirmation.values)
    waiting = []
    for n, s in enumerate(done.storeys):
        for key, label, measure, targets in _entries(s, first=n == 0):
            if key not in values:
                if measure.source == "assumed":
                    waiting.append(f"{s.name} – {label}")
                continue
            value = round(values.pop(key), 4)
            least = -_MAX_M if key.endswith(".elevation") else 0.0
            if (
                not math.isfinite(value)
                or not least <= value <= _MAX_M
                or (value == 0 and not key.endswith((".elevation", ".sill")))
            ):
                raise DxfError("VALUE_INVALID", f"{s.name} – {label}: giá trị không hợp lệ.")
            for target in targets:
                if target.source != "drawing" or abs(target.value_m - value) > _SAME_M:
                    target.value_m, target.source = value, "engineer"
        for r in _ceiling_rooms(s):
            if (key := f"{r.room_key}.ceiling") in values:
                value = round(values.pop(key), 4)
                if not math.isfinite(value) or not 0 < value < s.height.value_m:
                    raise DxfError(
                        "VALUE_INVALID",
                        f"{s.name} – trần {r.name or r.room_key} phải thấp hơn chiều cao tầng.",
                    )
                r.ceiling = Measure(value_m=value, source="engineer")
    if values:
        raise DxfError("VALUE_UNKNOWN", f"Không có dòng chiều cao: {', '.join(sorted(values))}.")
    if waiting:
        raise DxfError(
            "VALUES_UNCONFIRMED",
            f"Còn {len(waiting)} giá trị giả định chưa xác nhận: {'; '.join(waiting)}.",
        )
    for below, above in zip(done.storeys, done.storeys[1:], strict=False):
        level = round(below.elevation.value_m + below.height.value_m, 4)
        if above.elevation.source == "assumed" or abs(above.elevation.value_m - level) > _SAME_M:
            above.elevation = Measure(value_m=level, source="engineer")
    for s in done.storeys:
        for o in s.openings:
            if o.sill.value_m + o.height.value_m > s.height.value_m + _SAME_M:
                raise DxfError(
                    "OPENING_TOO_TALL",
                    f"{s.name}: cửa {o.tag or 'không mã'} cao tới {o.sill.value_m + o.height.value_m:g} m,"
                    f" vượt chiều cao tầng {s.height.value_m:g} m.",
                )
    rooms = {r.room_key: r for s in done.storeys for r in s.rooms}
    for key, name in confirmation.room_names.items():
        if key not in rooms:
            raise DxfError("ROOM_UNKNOWN", f"Không có vùng {key} trong bản vẽ.")
        rooms[key].name = name.strip()
    return done
