"""Slot ứng viên tất định trong một phòng (docs/architecture.md §10.7, F040).

Agent không tính tọa độ: brief phòng đánh số tường ``W1..Wn`` (thứ tự ``SpaceGeometry.walls``), cửa
``D1..``/cửa sổ ``N1..`` (khoảng dọc tường), slot công tắc ``S*`` (hai bên mỗi cửa đi), slot ổ cắm
``O*`` (dọc tường, tránh góc/cửa), slot đèn ``L*`` (lưới tính toán chiếu sáng). Một vị trí trên tường
"Wk@s" (s mét từ đầu tường) được chiếu lên biên mặt bằng phòng (mặt tường phía trong phòng) nên luôn
nằm trong phòng và trên tường host. Khoảng cách lấy từ ``tham_so_thiet_ke`` nhóm ``bo_tri``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from shapely.geometry import Point, Polygon

from contracts.common import Point3
from contracts.playbook import DesignParameter
from contracts.project import Opening, SpaceGeometry, WallFace
from engines.validation.placements import GEOMETRY_TOL_M

SWITCH_OFFSET = "BO_TRI_CONG_TAC_CACH_MEP_CUA_M"
OUTLET_STEP = "BO_TRI_O_CAM_BUOC_M"
CORNER_CLEARANCE = "BO_TRI_CACH_GOC_M"
LAYOUT_PARAMETERS = (SWITCH_OFFSET, OUTLET_STEP, CORNER_CLEARANCE)
ROUND_CM = 2


def layout_parameters(
    parameters: Mapping[str, DesignParameter] | Sequence[DesignParameter],
) -> tuple[dict[str, float], list[str]]:
    """(giá trị, mã thiếu) của tham số bố trí (snapshot lưu tham số theo mã)."""
    items = parameters.values() if isinstance(parameters, Mapping) else parameters
    values = {p.code: p.value_num for p in items if p.code in LAYOUT_PARAMETERS}
    found = {k: float(v) for k, v in values.items() if v is not None}
    return found, [k for k in LAYOUT_PARAMETERS if k not in found]


def wall_labels(geometry: SpaceGeometry) -> dict[str, WallFace]:
    return {f"W{i + 1}": wall for i, wall in enumerate(geometry.walls)}


def wall_length(wall: WallFace) -> float:
    return math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y)


def opening_span(wall: WallFace, opening: Opening) -> tuple[float, float]:
    """Khoảng [a, b] (m từ đầu tường) mà hộp bao cửa chiếm dọc tường."""
    length = wall_length(wall)
    ux, uy = (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length
    box = opening.bbox
    params = [
        (x - wall.start.x) * ux + (y - wall.start.y) * uy
        for x in (box.min.x, box.max.x)
        for y in (box.min.y, box.max.y)
    ]
    return max(0.0, min(params)), min(length, max(params))


def opening_labels(
    geometry: SpaceGeometry, openings: Sequence[Opening]
) -> dict[str, tuple[Opening, str, tuple[float, float]]]:
    """``D1..`` cửa đi, ``N1..`` cửa sổ trên tường của phòng: (cửa, nhãn tường, khoảng)."""
    walls = {w.wall_id: label for label, w in wall_labels(geometry).items()}
    by_label = wall_labels(geometry)
    result: dict[str, tuple[Opening, str, tuple[float, float]]] = {}
    counters = {"door": 0, "window": 0}
    for opening in sorted(openings, key=lambda o: (o.kind, o.element_id)):
        label = walls.get(opening.host_wall_id or "")
        if label is None:
            continue
        counters[opening.kind] += 1
        prefix = "D" if opening.kind == "door" else "N"
        span = opening_span(by_label[label], opening)
        result[f"{prefix}{counters[opening.kind]}"] = (opening, label, span)
    return result


def _polygon(geometry: SpaceGeometry) -> Polygon:
    polygon = Polygon([(p.x, p.y) for p in geometry.footprint])
    return polygon if polygon.is_valid else polygon.buffer(0)


def _wall_xy(wall: WallFace, at: float) -> tuple[float, float]:
    length = wall_length(wall)
    s = max(0.0, min(length, at))
    return (
        wall.start.x + (wall.end.x - wall.start.x) * s / length,
        wall.start.y + (wall.end.y - wall.start.y) * s / length,
    )


def faces_room(geometry: SpaceGeometry, wall: WallFace, at: float) -> bool:
    """Điểm ``at`` trên tường nằm sát phòng (tường dài chạy qua nhiều phòng chỉ dùng đoạn của phòng)."""
    x, y = _wall_xy(wall, at)
    distance = float(_polygon(geometry).distance(Point(x, y)))
    return distance <= wall.thickness_m + GEOMETRY_TOL_M


def wall_point(geometry: SpaceGeometry, wall: WallFace, at: float, z: float) -> Point3:
    """Điểm cách đầu tường ``at`` m, chiếu lên biên mặt bằng phòng (mặt tường trong phòng)."""
    x, y = _wall_xy(wall, at)
    polygon = _polygon(geometry)
    if polygon.area > 0 and not polygon.covers(Point(x, y)):
        ring = polygon.exterior
        snapped = ring.interpolate(ring.project(Point(x, y)))
        x, y = snapped.x, snapped.y
    return Point3(x=round(x, 3), y=round(y, 3), z=round(z, 3))


def nearest_wall_ref(
    geometry: SpaceGeometry, x: float, y: float, wall_id: str | None = None
) -> tuple[str, float] | None:
    """(nhãn tường, at): đoạn tường giáp phòng gần điểm (x, y) nhất (F046, kỹ sư bấm thêm ổ cắm);
    ``at`` = hình chiếu của điểm lên tường (m từ đầu tường). None khi phòng không có tường giáp.
    ``wall_id``: chỉ xét tường kỹ sư đã chọn (F047)."""
    best: tuple[float, int, str, float] | None = None
    for index, (label, wall) in enumerate(wall_labels(geometry).items()):
        length = wall_length(wall)
        if length <= 0 or wall_id not in (None, wall.wall_id):
            continue
        ux, uy = (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length
        at = max(0.0, min(length, (x - wall.start.x) * ux + (y - wall.start.y) * uy))
        if not faces_room(geometry, wall, at):
            continue
        px, py = _wall_xy(wall, at)
        key = (math.hypot(x - px, y - py), index, label, round(at, 3))
        if best is None or key < best:
            best = key
    return None if best is None else (best[2], best[3])


def _fmt(label: str, at: float) -> str:
    return f"{label}@{round(at, ROUND_CM):.2f}"


def switch_slots(
    geometry: SpaceGeometry, openings: Sequence[Opening], params: Mapping[str, float]
) -> dict[str, str]:
    """Slot công tắc hai bên mỗi cửa đi: ``{"S1": "W2@0.45", ...}``."""
    offset = params[SWITCH_OFFSET]
    walls = wall_labels(geometry)
    slots: list[str] = []
    for _label, (opening, wall_label, (a, b)) in opening_labels(geometry, openings).items():
        if opening.kind != "door":
            continue
        length = wall_length(walls[wall_label])
        for at in (a - offset, b + offset):
            if 0 <= at <= length and faces_room(geometry, walls[wall_label], at):
                slots.append(_fmt(wall_label, at))
    unique = list(dict.fromkeys(slots))
    return {f"S{i + 1}": slot for i, slot in enumerate(unique)}


def outlet_slots(
    geometry: SpaceGeometry,
    openings: Sequence[Opening],
    params: Mapping[str, float],
    outlet_top_z: float,
) -> dict[str, str]:
    """Slot ổ cắm dọc mỗi tường, bước ``OUTLET_STEP``, cách góc/mép cửa ``CORNER_CLEARANCE``.
    Cửa sổ chỉ chặn khi đáy cửa sổ thấp hơn đỉnh ổ cắm (``outlet_top_z``, cao độ thế giới)."""
    step, clear = params[OUTLET_STEP], params[CORNER_CLEARANCE]
    blocked: dict[str, list[tuple[float, float]]] = {}
    for _label, (opening, wall_label, (a, b)) in opening_labels(geometry, openings).items():
        if opening.kind == "window" and opening.bbox.min.z > outlet_top_z:
            continue
        blocked.setdefault(wall_label, []).append((a - clear, b + clear))
    slots: list[str] = []
    for label, wall in wall_labels(geometry).items():
        length = wall_length(wall)
        if length < 2 * clear:
            continue
        count = max(1, math.floor((length - 2 * clear) / step) + 1)
        used = (count - 1) * step
        start = (length - used) / 2  # căn giữa dãy slot trên tường
        for i in range(count):
            at = start + i * step
            if any(lo <= at <= hi for lo, hi in blocked.get(label, ())):
                continue
            if not faces_room(geometry, wall, at):
                continue
            slots.append(_fmt(label, at))
    return {f"O{i + 1}": slot for i, slot in enumerate(slots)}


def parse_wall_ref(ref: str) -> tuple[str, float]:
    """``"W2@1.25"`` → (``"W2"``, 1.25)."""
    label, _, at = ref.partition("@")
    if not label.startswith("W") or not at:
        raise ValueError(f"Vị trí tường không hợp lệ: {ref!r} (dạng 'W2@1.25')")
    return label, float(at)
