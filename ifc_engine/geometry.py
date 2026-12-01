"""Hình học thuần (không I/O) cho đọc IFC: đa giác sàn, khoảng cách, tường kề phòng.

Đơn vị mét, hệ tọa độ thế giới của model. Các dung sai ở đây là dung sai hình học của việc đọc
model (sai số mô hình hóa), không phải giá trị kỹ thuật điện.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence

Point2 = tuple[float, float]

# Dung sai hình học khi đọc model kiến trúc (mét).
FLAT_TOL_M = 1e-4  # mặt đáy: đỉnh có z sai khác nhỏ hơn mức này
ADJACENT_TOL_M = 0.05  # tường coi là kề phòng khi mặt tường cách cạnh phòng ≤ mức này
PARALLEL_TOL = 0.02  # |sin góc| giữa trục tường và cạnh phòng
COLLINEAR_TOL_M = 1e-6


def polygon_area(points: Sequence[Point2]) -> float:
    """Diện tích có dấu (dương khi ngược chiều kim đồng hồ)."""
    total = 0.0
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % len(points)]
        total += x1 * y2 - x2 * y1
    return total / 2.0


def _simplify(loop: list[Point2]) -> list[Point2]:
    """Bỏ đỉnh thẳng hàng; giữ thứ tự."""
    changed = True
    while changed and len(loop) > 3:
        changed = False
        for i in range(len(loop)):
            a, b, c = loop[i - 1], loop[i], loop[(i + 1) % len(loop)]
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            if abs(cross) <= COLLINEAR_TOL_M:
                del loop[i]
                changed = True
                break
    return loop


def footprint_from_mesh(
    vertices: Sequence[Sequence[float]], faces: Sequence[Sequence[int]]
) -> tuple[list[Point2], float]:
    """Đa giác sàn từ lưới tam giác của khối phòng: biên các tam giác nằm ở mặt đáy.

    Trả ``(đa giác CCW bắt đầu từ đỉnh nhỏ nhất theo (x, y), cao độ đáy)``. Hỗ trợ phòng lõm
    (chữ L). Không có mặt đáy → ``ValueError``.
    """
    floor_z = min(float(v[2]) for v in vertices)
    bottom = [
        f for f in faces if all(abs(float(vertices[i][2]) - floor_z) <= FLAT_TOL_M for i in f)
    ]
    if not bottom:
        raise ValueError("Khối phòng không có mặt đáy phẳng")
    key = [(round(float(v[0]), 6), round(float(v[1]), 6)) for v in vertices]
    edges: Counter[tuple[Point2, Point2]] = Counter()
    for face in bottom:
        for a, b in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            p, q = key[a], key[b]
            if p != q:
                edges[(p, q) if p < q else (q, p)] += 1
    boundary = [edge for edge, count in edges.items() if count == 1]
    neighbours: dict[Point2, list[Point2]] = {}
    for p, q in boundary:
        neighbours.setdefault(p, []).append(q)
        neighbours.setdefault(q, []).append(p)
    loops: list[list[Point2]] = []
    unused = set(boundary)
    while unused:
        start, nxt = min(unused)
        unused.discard((start, nxt))
        loop = [start, nxt]
        while loop[-1] != start:
            current, previous = loop[-1], loop[-2]
            options = sorted(
                n
                for n in neighbours[current]
                if n != previous and ((current, n) if current < n else (n, current)) in unused
            )
            if not options:
                break
            step = options[0]
            unused.discard((current, step) if current < step else (step, current))
            loop.append(step)
        if loop[-1] == start:
            loops.append(loop[:-1])
    if not loops:
        raise ValueError("Không dựng được biên mặt đáy")
    best = max(loops, key=lambda lp: abs(polygon_area(lp)))
    if polygon_area(best) < 0:
        best.reverse()
    best = _simplify(best)
    first = best.index(min(best))
    return best[first:] + best[:first], floor_z


def point_in_polygon(point: Point2, polygon: Sequence[Point2]) -> bool:
    x, y = point
    inside = False
    for i, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(i + 1) % len(polygon)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


INWARD_PROBE_M = 0.1  # điểm thử phía trong phòng, cách cạnh 0,1 m


def wall_contact(
    wall_start: Point2,
    wall_end: Point2,
    half_thickness_m: float,
    edge_start: Point2,
    edge_end: Point2,
) -> tuple[int, float, float] | None:
    """Cạnh phòng (đa giác CCW) nằm trên mặt tường: trả ``(phía, đầu, cuối)`` dọc trục tường.

    Điều kiện: song song, cạnh nằm trong bề dày tường (trục có thể là tim hoặc mặt tường), đoạn chồng
    lấn > dung sai. ``phía`` = dấu của điểm phía trong phòng so với trục (+1 trái, −1 phải).
    """
    wx, wy = wall_end[0] - wall_start[0], wall_end[1] - wall_start[1]
    ex, ey = edge_end[0] - edge_start[0], edge_end[1] - edge_start[1]
    wl, el = math.hypot(wx, wy), math.hypot(ex, ey)
    if wl == 0 or el == 0 or abs(wx * ey - wy * ex) / (wl * el) > PARALLEL_TOL:
        return None
    ux, uy = wx / wl, wy / wl
    mx, my = (edge_start[0] + edge_end[0]) / 2, (edge_start[1] + edge_end[1]) / 2
    if abs((mx - wall_start[0]) * uy - (my - wall_start[1]) * ux) > (
        2 * half_thickness_m + ADJACENT_TOL_M
    ):
        return None
    a = (edge_start[0] - wall_start[0]) * ux + (edge_start[1] - wall_start[1]) * uy
    b = (edge_end[0] - wall_start[0]) * ux + (edge_end[1] - wall_start[1]) * uy
    low, high = max(min(a, b), 0.0), min(max(a, b), wl)
    if high - low <= ADJACENT_TOL_M:
        return None
    # Pháp tuyến hướng vào trong của cạnh CCW là (-ey, ex).
    px, py = mx - ey / el * INWARD_PROBE_M, my + ex / el * INWARD_PROBE_M
    side = 1 if (px - wall_start[0]) * -uy + (py - wall_start[1]) * ux > 0 else -1
    return side, low, high


def segment_adjacent(
    wall_start: Point2,
    wall_end: Point2,
    half_thickness_m: float,
    edge_start: Point2,
    edge_end: Point2,
) -> bool:
    """Mặt tường trùng cạnh phòng (xem ``wall_contact``)."""
    return wall_contact(wall_start, wall_end, half_thickness_m, edge_start, edge_end) is not None


def contacts_separate(
    first: Sequence[tuple[int, float, float]], second: Sequence[tuple[int, float, float]]
) -> bool:
    """Hai phòng ở hai phía của cùng tường và chồng lấn dọc trục → tường ngăn cách hai phòng."""
    return any(
        s1 != s2 and min(h1, h2) - max(l1, l2) > ADJACENT_TOL_M
        for s1, l1, h1 in first
        for s2, l2, h2 in second
    )


def bboxes_overlap_xy(
    a_min: Sequence[float],
    a_max: Sequence[float],
    b_min: Sequence[float],
    b_max: Sequence[float],
    margin: float = 0.0,
) -> bool:
    return all(a_min[i] - margin <= b_max[i] and b_min[i] - margin <= a_max[i] for i in (0, 1))
