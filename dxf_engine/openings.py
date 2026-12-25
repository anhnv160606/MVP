"""Cửa đi, cửa sổ: block hoặc cung tròn → vị trí trên tường, kích thước, phía bản lề."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from shapely.geometry import LineString, Polygon
from shapely.geometry.base import BaseGeometry

from contracts.building_draft import XY, Measure
from dxf_engine import defaults
from dxf_engine.layers import plain
from dxf_engine.reading import Block, Line, Text
from dxf_engine.walls import MAX_THICKNESS_M, MIN_THICKNESS_M, rectangle

Hinge = Literal["left", "right", "double"]
_JAMB_M = 0.03  # khoảng dò tường ngay ngoài mép ô cửa
_FACE_TOL_M = 0.06


@dataclass
class Found:
    """Ô cửa: ``start`` → ``end`` trên trục tường, cánh mở về bên trái."""

    kind: Literal["door", "window"]
    tag: str
    start: XY
    end: XY
    thickness: float | None  # None: không tìm được tường hai bên
    height: Measure
    sill: Measure
    hinge: Hinge | None
    drawn_width: float
    at: XY

    @property
    def polygon(self) -> Polygon:
        return rectangle(self.start, self.end, self.thickness or 0.1)

    @property
    def filling(self) -> Polygon:
        """Ô cửa lấn 2 mm vào tường hai bên để khép kín, không lấn theo bề dày tường."""
        n = math.dist(self.start, self.end)
        dx = (self.end[0] - self.start[0]) / n * 0.002
        dy = (self.end[1] - self.start[1]) / n * 0.002
        a, b = self.start, self.end
        return rectangle((a[0] - dx, a[1] - dy), (b[0] + dx, b[1] + dy), self.thickness or 0.1)


@dataclass(frozen=True)
class Size:
    width: float | None = None
    height: float | None = None
    sill: float | None = None


def door_table(texts: list[Text]) -> dict[str, Size]:
    """Bảng thống kê cửa: hàng tiêu đề có KÝ HIỆU, RỘNG, CAO, CAO BỆ (mm)."""
    out: dict[str, Size] = {}
    for head in texts:
        if plain(head.value) not in ("KY HIEU", "MA CUA", "MA"):
            continue
        row = [t for t in texts if abs(t.at[1] - head.at[1]) < head.height]
        columns: dict[str, float] = {}
        for t in row:
            name = {"RONG": "width", "CAO": "height", "CAO BE": "sill", "BE": "sill"}.get(
                plain(t.value)
            )
            if name:
                columns[name] = t.at[0]
        if "width" not in columns:
            continue
        pitch = min(abs(x - head.at[0]) for x in columns.values()) / 2
        for tag in texts:
            if tag.at[1] >= head.at[1] - head.height or abs(tag.at[0] - head.at[0]) > pitch:
                continue
            cells = [t for t in texts if abs(t.at[1] - tag.at[1]) < tag.height]
            values = {
                name: _mm(t.value)
                for name, x in columns.items()
                for t in cells
                if abs(t.at[0] - x) < pitch
            }
            if values.get("width"):
                out.setdefault(tag.value.strip().upper(), Size(**values))
    return out


def _mm(value: str | None) -> float | None:
    try:
        return float((value or "").replace(",", ".")) / 1000
    except ValueError:
        return None


def from_block(
    block: Block, kind: Literal["door", "window"], walls: BaseGeometry, table: Mapping[str, Size]
) -> Found | None:
    points = [p for i in block.lines for p in i.points]
    if not points:
        return None
    tag = next((block.attribs[k] for k in ("MA", "TAG", "MARK") if block.attribs.get(k)), "")
    listed = table.get(tag.upper(), Size())

    def size(name: str, column: float | None) -> float | None:
        value = _mm(block.attribs.get(name))
        return column if value is None else value

    given = Size(
        size("RONG", listed.width), size("CAO", listed.height), size("CAO_BE", listed.sill)
    )
    arcs = [i for i in block.lines if i.center]
    if kind == "door" and arcs:
        return _door(arcs, block.x_axis, tag, given, walls)
    along = [_dot(p, block.x_axis) for p in points]
    across = [_dot(p, block.y_axis) for p in points]
    origin = _at(block.x_axis, block.y_axis, min(along), min(across))
    width = max(along) - min(along)
    # Cửa sổ vẽ đủ hai mặt tường: bề dày lấy theo block, tường ngoài có thể còn lớp ốp dày thêm
    depth = max(across) - min(across) if kind == "window" else None
    return _place(
        kind,
        tag,
        origin,
        block.x_axis,
        block.y_axis,
        given.width or width,
        given,
        walls,
        None,
        width,
        depth,
    )


def from_arc(arc: Line, walls: BaseGeometry) -> Found | None:
    """Cửa vẽ rời: phương đóng cánh là phương có tường ở cả hai đầu."""
    if arc.center is None:
        return None
    options = []
    for end in (arc.points[0], arc.points[-1]):
        axis = _unit(arc.center, end)
        found = _door([arc], axis, "", Size(), walls)
        options.append((found is None or found.thickness is None, found))
    return min(options, key=lambda i: i[0])[1]


def _door(arcs: list[Line], axis: XY, tag: str, given: Size, walls: BaseGeometry) -> Found | None:
    main = max(arcs, key=lambda a: a.radius)
    hinge = main.center
    if hinge is None:
        return None
    ends = sorted(
        (main.points[0], main.points[-1]), key=lambda p: -abs(_dot(_unit(hinge, p), axis))
    )
    closed, opened = _unit(hinge, ends[0]), _unit(hinge, ends[1])
    double = [a for a in arcs if a is not main and a.center and a.radius > main.radius * 0.5]
    width = main.radius
    if double and double[0].center:
        width = math.dist(hinge, double[0].center)
        closed = _unit(hinge, double[0].center)
    side = (-closed[1], closed[0])
    left = _dot(opened, side) > 0
    normal = side if left else (-side[0], -side[1])
    found = _place(
        "door", tag, hinge, closed, normal, given.width or width, given, walls,
        "double" if double else "left" if left else "right", width,
    )  # fmt: skip
    if found and not left:  # chiều start → end luôn có phía mở ở bên trái
        found.start, found.end = found.end, found.start
    return found


def _place(
    kind: Literal["door", "window"],
    tag: str,
    corner: XY,
    axis: XY,
    normal: XY,
    width: float,
    given: Size,
    walls: BaseGeometry,
    hinge: Hinge | None,
    drawn_width: float,
    depth: float | None = None,
) -> Found:
    """``corner`` nằm trên một mặt tường; dò bề dày tường ở hai mép ô cửa."""
    spans = [
        s
        for x in (-_JAMB_M, width + _JAMB_M)
        if (s := _wall_span(corner, axis, normal, x, walls)) is not None
    ]
    spans.sort(key=lambda s: s[1] - s[0])
    thin = [s for s in spans if s[1] - s[0] <= MAX_THICKNESS_M]
    low, high = thin[0] if thin and len(spans) == 2 else (0.0, 0.0)
    if depth and MIN_THICKNESS_M <= depth and low - 0.005 <= 0 and depth <= high + 0.005:
        low, high = 0.0, depth
    mid = (low + high) / 2
    base = (corner[0] + normal[0] * mid, corner[1] + normal[1] * mid)
    end = (base[0] + axis[0] * width, base[1] + axis[1] * width)
    default_height = defaults.DOOR_HEIGHT_M if kind == "door" else defaults.WINDOW_HEIGHT_M
    default_sill = 0.0 if kind == "door" else defaults.WINDOW_SILL_M

    def measure(value: float | None, default: float) -> Measure:
        if value is None:
            return Measure(value_m=default, source="assumed")
        return Measure(value_m=value, source="drawing")

    sill = Measure(value_m=0.0, source="drawing") if kind == "door" and given.sill is None else None
    return Found(
        kind, tag, base, end, high - low if high > low else None,
        measure(given.height, default_height), sill or measure(given.sill, default_sill),
        hinge, drawn_width, ((base[0] + end[0]) / 2, (base[1] + end[1]) / 2),
    )  # fmt: skip


def _wall_span(
    corner: XY, axis: XY, normal: XY, x: float, walls: BaseGeometry
) -> tuple[float, float] | None:
    """Khoảng tường (theo phương ngang tường) chứa hoặc chạm mặt ``corner`` tại hoành độ x."""
    p = (corner[0] + axis[0] * x, corner[1] + axis[1] * x)
    reach = 3.0
    ray = LineString(
        [(p[0] + normal[0] * v, p[1] + normal[1] * v) for v in (-reach, reach)]
    ).intersection(walls)
    best: tuple[float, float] | None = None
    for part in getattr(ray, "geoms", [ray]):
        if part.is_empty or part.geom_type != "LineString":
            continue
        v = sorted((q[0] - p[0]) * normal[0] + (q[1] - p[1]) * normal[1] for q in part.coords)
        if v[0] <= _FACE_TOL_M and v[-1] >= -_FACE_TOL_M and v[-1] - v[0] > 0.03:
            if best is None or v[-1] - v[0] > best[1] - best[0]:
                best = (v[0], v[-1])
    return best


def _dot(a: XY, b: XY) -> float:
    return a[0] * b[0] + a[1] * b[1]


def _at(ax: XY, ay: XY, x: float, y: float) -> XY:
    return (ax[0] * x + ay[0] * y, ax[1] * x + ay[1] * y)


def _unit(a: XY, b: XY) -> XY:
    n = math.dist(a, b) or 1.0
    return ((b[0] - a[0]) / n, (b[1] - a[1]) / n)
