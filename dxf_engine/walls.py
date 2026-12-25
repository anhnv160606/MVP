"""Tường: từ vùng tô (đường bao) ra các đoạn thẳng có trục và bề dày."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from shapely import affinity, set_precision
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union
from shapely.prepared import prep

from contracts.building_draft import XY
from dxf_engine.reading import Line

MIN_THICKNESS_M, MAX_THICKNESS_M = 0.05, 0.5
MIN_LENGTH_M = 0.1
_CORNER_M = 0.02  # mẻ góc do lớp trát, bỏ qua khi kéo tường tới hết góc
GRID_M = 0.001  # mọi vùng được bắt dính về lưới 1 mm để các mảnh ghép khít nhau


@dataclass(frozen=True)
class Strip:
    """Đoạn tường thẳng hình chữ nhật."""

    start: XY
    end: XY
    thickness: float

    @property
    def length(self) -> float:
        return math.dist(self.start, self.end)

    @property
    def direction(self) -> XY:
        n = self.length
        return ((self.end[0] - self.start[0]) / n, (self.end[1] - self.start[1]) / n)

    @property
    def polygon(self) -> Polygon:
        return rectangle(self.start, self.end, self.thickness)


def rectangle(start: XY, end: XY, thickness: float) -> Polygon:
    n = math.dist(start, end)
    ux, uy = (end[0] - start[0]) / n * thickness / 2, (end[1] - start[1]) / n * thickness / 2
    return Polygon(
        [
            (start[0] + uy, start[1] - ux),
            (end[0] + uy, end[1] - ux),
            (end[0] - uy, end[1] + ux),
            (start[0] - uy, start[1] + ux),
        ]
    )


def polygons(geom: BaseGeometry) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [] if geom.is_empty else [geom]
    return [g for part in getattr(geom, "geoms", []) for g in polygons(part)]


def region(lines: Iterable[Line]) -> BaseGeometry:
    """Vùng tô của các đường bao: vòng nằm trong vòng khác là lỗ. Nét rời được khép thành dải mỏng."""
    rings: list[Polygon] = []
    loose: list[LineString] = []
    for line in lines:
        if line.closed and len(line.points) >= 3:
            rings.extend(polygons(Polygon(line.points).buffer(0)))
        else:
            loose.append(LineString(line.points))
    out: BaseGeometry = MultiPolygon()
    rings.sort(key=lambda g: -g.area)
    solid: list[Polygon] = []
    for ring in _unique(rings):
        depth = sum(o.contains(ring.representative_point()) and o.area > ring.area for o in solid)
        out = out.difference(ring) if depth % 2 else out.union(ring)
        solid.append(ring)
    if loose:
        thin = [
            g
            for g in polygonize(unary_union(loose))
            if 2 * g.area / g.exterior.length < MAX_THICKNESS_M / 2
        ]
        out = unary_union([out, *thin])
    return snapped(out)


def closed_slits(geom: BaseGeometry) -> BaseGeometry:
    """Lấp khe hẹp hơn 40 mm giữa hai mảnh tường (khe lớp trát, nét chưa khít)."""
    grown = geom.buffer(_CORNER_M, join_style="mitre")
    return snapped(unary_union([geom, grown.buffer(-_CORNER_M, join_style="mitre")]))


def snapped(geom: BaseGeometry) -> BaseGeometry:
    # lưới 0 ở lượt sau: trả về hình thường, nếu không mọi phép tính tiếp theo cũng làm tròn 1 mm
    return set_precision(set_precision(geom, GRID_M), 0)


def _unique(rings: Sequence[Polygon]) -> list[Polygon]:
    seen: dict[tuple[float, ...], Polygon] = {}
    for g in rings:
        seen.setdefault(tuple(round(v, 3) for v in (*g.bounds, g.area)), g)
    return list(seen.values())


def strips(solid: BaseGeometry) -> tuple[list[Strip], BaseGeometry]:
    """Phủ ``solid`` bằng ít đoạn tường nhất; trả thêm phần không phủ được (tường cong, xiên mặt)."""
    found = [s for g in polygons(solid) for s in _candidates(g)]
    # Đoạn lớn trước; đoạn sau chỉ giữ khi thêm được phần chưa có
    found.sort(key=lambda s: (-round(s.polygon.area, 4), -s.length, s.start, s.end))
    kept: list[Strip] = []
    rest = solid
    for s in found:
        extra = rest.intersection(s.polygon).buffer(-_CORNER_M, join_style="mitre")
        if extra.is_empty or extra.area < 0.002:
            continue
        kept.append(_trimmed(s, extra))
        rest = rest.difference(kept[-1].polygon.buffer(1e-6, join_style="mitre"))
    rest = rest.buffer(-_CORNER_M, join_style="mitre").buffer(_CORNER_M, join_style="mitre")
    return kept, rest


def _trimmed(s: Strip, extra: BaseGeometry) -> Strip:
    """Chỉ giữ khoảng dọc trục còn thêm được tường mới, để hai tường không chồng dài lên nhau."""
    ux, uy = s.direction
    points = [
        (x - s.start[0], y - s.start[1]) for g in polygons(extra) for x, y in g.exterior.coords
    ]
    along = [x * ux + y * uy for x, y in points]
    across = [y * ux - x * uy for x, y in points]
    half = s.thickness / 2
    low, high = max(min(along) - _CORNER_M, 0.0), min(max(along) + _CORNER_M, s.length)
    right, left = max(min(across) - _CORNER_M, -half), min(max(across) + _CORNER_M, half)
    if left - right < MIN_THICKNESS_M:
        right, left = -half, half
    mid = (left + right) / 2
    return Strip(
        (s.start[0] + ux * low - uy * mid, s.start[1] + uy * low + ux * mid),
        (s.start[0] + ux * high - uy * mid, s.start[1] + uy * high + ux * mid),
        left - right,
    )


def _candidates(poly: Polygon) -> list[Strip]:
    """Mỗi cặp mặt song song đối diện, có vật liệu ở giữa, kéo dài hết mức trong vùng tường."""
    edges: list[tuple[XY, XY, float]] = []
    for ring in (poly.exterior, *poly.interiors):
        points = list(ring.coords)
        for a, b in zip(points, points[1:], strict=False):
            if math.dist(a, b) >= MIN_LENGTH_M:
                edges.append(
                    ((a[0], a[1]), (b[0], b[1]), math.atan2(b[1] - a[1], b[0] - a[0]) % math.pi)
                )
    out: dict[tuple[float, ...], Strip] = {}
    loose = poly.buffer(_CORNER_M, join_style="mitre")
    inside, inside_loose = prep(poly.buffer(1e-6)), prep(loose)
    for i, (a, b, angle) in enumerate(edges):
        ux, uy = math.cos(angle), math.sin(angle)

        def local(p: XY, ux: float = ux, uy: float = uy) -> XY:
            return (p[0] * ux + p[1] * uy, -p[0] * uy + p[1] * ux)

        a0, b0 = local(a), local(b)
        for c, d, other in edges[i + 1 :]:
            turn = abs(other - angle)
            if min(turn, math.pi - turn) > 5e-3:
                continue
            c0, d0 = local(c), local(d)
            v0, v1 = sorted(((a0[1] + b0[1]) / 2, (c0[1] + d0[1]) / 2))
            low = max(min(a0[0], b0[0]), min(c0[0], d0[0]))
            high = min(max(a0[0], b0[0]), max(c0[0], d0[0]))
            if not MIN_THICKNESS_M <= v1 - v0 <= MAX_THICKNESS_M or high - low < MIN_LENGTH_M:
                continue

            def world(x0: float, x1: float, y0: float, y1: float) -> Any:
                box = Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
                return affinity.affine_transform(box, [ux, -uy, uy, ux, 0, 0])

            shrink = 1e-4
            if not inside.contains(world(low + shrink, high - shrink, v0 + shrink, v1 - shrink)):
                continue
            quarter = (v1 - v0) / 4

            def fits(x0: float, x1: float) -> bool:
                return bool(
                    inside.contains(world(x0, x1, v0 + quarter, v1 - quarter))
                    and inside_loose.contains(world(x0, x1, v0 + shrink, v1 - shrink))
                )

            low = _extend(low, -1, lambda x: fits(x, low + 0.01))
            high = _extend(high, 1, lambda x: fits(high - 0.01, x))
            if high - low < v1 - v0 - 1e-6:  # dài hơn dày; chiều kia có cặp mặt riêng
                continue
            mid = (v0 + v1) / 2
            start = (low * ux - mid * uy, low * uy + mid * ux)
            end = (high * ux - mid * uy, high * uy + mid * ux)
            start, end = sorted((start, end), key=lambda p: (round(p[0], 3), p[1]))
            key = tuple(round(v, 3) for v in (*start, *end, v1 - v0))
            out.setdefault(key, Strip(start, end, v1 - v0))
    return list(out.values())


def _extend(x: float, sign: int, fits: Any) -> float:
    """Kéo đầu tường ra xa nhất còn nằm trong vùng (tìm theo bước gấp đôi rồi chia đôi)."""
    good, step = 0.0, 0.05
    while step < 200 and fits(x + sign * (good + step)):
        good += step
        step *= 2
    bad = good + step
    while bad - good > 1e-5:
        mid = (good + bad) / 2
        good, bad = (mid, bad) if fits(x + sign * mid) else (good, mid)
    return x + sign * good
