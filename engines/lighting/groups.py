"""Chia đèn của phòng thành nhóm công tắc (docs/architecture.md §10.14, M14). Thuần, tất định.

Tối đa ``max_per_group`` đèn → một nhóm. Nhiều hơn → gom theo hàng song song tường có cửa sổ (tắt được
hàng gần cửa sổ ban ngày); các hàng liền nhau gộp lại khi tổng không vượt ngưỡng.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from contracts.common import Point3
from contracts.project import Opening, SpaceGeometry
from engines.devices.slots import opening_labels, wall_labels, wall_length

ROW_TOL_M = 0.25  # đèn lệch ít hơn mức này (dời tránh vách) vẫn cùng hàng: độ phân giải hình học


def _window_direction(
    geometry: SpaceGeometry, openings: Sequence[Opening]
) -> tuple[float, float] | None:
    """Vector đơn vị của tường có tổng bề rộng cửa sổ lớn nhất; không có cửa sổ → None."""
    widths: dict[str, float] = {}
    for opening, label, (a, b) in opening_labels(geometry, openings).values():
        if opening.kind == "window":
            widths[label] = widths.get(label, 0.0) + (b - a)
    if not widths:
        return None
    label = min(widths, key=lambda k: (-round(widths[k], 2), k))
    wall = wall_labels(geometry)[label]
    length = wall_length(wall)
    return (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length


def _long_direction(geometry: SpaceGeometry) -> tuple[float, float]:
    points = geometry.footprint
    a, b = max(
        zip(points, [*points[1:], points[0]], strict=True),
        key=lambda e: round(math.hypot(e[1].x - e[0].x, e[1].y - e[0].y), 3),
    )
    length = math.hypot(b.x - a.x, b.y - a.y) or 1.0
    return (b.x - a.x) / length, (b.y - a.y) / length


def group_lights(
    points: Sequence[Point3],
    geometry: SpaceGeometry,
    openings: Sequence[Opening],
    max_per_group: int,
) -> list[list[int]]:
    """Các nhóm, mỗi nhóm là chỉ số trong ``points``."""
    if not points:
        return []
    if len(points) <= max_per_group:
        return [list(range(len(points)))]
    ux, uy = _window_direction(geometry, openings) or _long_direction(geometry)
    across = sorted((round(p.x * -uy + p.y * ux, 3), i) for i, p in enumerate(points))
    rows: list[list[int]] = []
    last = -math.inf
    for value, index in across:
        if value - last > ROW_TOL_M:
            rows.append([])
        rows[-1].append(index)
        last = value
    groups: list[list[int]] = []
    for row in rows:
        if groups and len(groups[-1]) + len(row) <= max_per_group:
            groups[-1] += row
        else:
            groups.append(list(row))
    return [sorted(g) for g in groups]
