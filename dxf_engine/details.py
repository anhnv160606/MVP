"""Thang, dầm, nội thất và thiết bị vệ sinh (docs/dxf-import-plan.md §2)."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence
from typing import Literal

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from contracts.building_draft import XY, Measure
from dxf_engine import defaults
from dxf_engine.layers import plain
from dxf_engine.reading import Block, Line, Text

Group = Literal["bed", "table", "counter", "wardrobe", "other"]
_TOUCH_M = 0.05
_LABEL_REACH_M = 0.5
_FLIGHT = re.compile(r"\b(LEN|XUONG)\s+(\d+)\s*BAC(?:\s+(\d+)\s*X\s*(\d+))?")
_BEAM = re.compile(r"(\d{2,4})\s*X\s*(\d{2,4})")
_GROUPS: tuple[tuple[Group, str], ...] = (
    ("table", r"\bTAB\b|\bTAD\b|NIGHTSTAND"),
    ("bed", r"GIUONG|\bBED\b"),
    ("wardrobe", r"\bTU\b|WARDROBE|FRIDGE|CABINET"),
    ("counter", r"\bBEP\b|CHAU|LAVABO|SINK|BASIN"),
    ("table", r"\bBAN\b|TABLE|DESK"),
)


class Flight:
    def __init__(self, treads: list[tuple[Polygon, float]], rise: float) -> None:
        self.treads = treads  # (mặt bậc, cao độ mặt bậc so với sàn tầng), từ thấp lên cao
        self.rise = rise


def flights(
    visible: list[Polygon],
    hidden: list[Polygon],
    notes: list[Text],
    arrows: list[Line],
    height: float,
) -> tuple[list[Flight], int]:
    """Các vế thang đi lên từ tầng này và số vế không rõ chiều đi. Vế ghi XUỐNG đã vẽ ở tầng dưới."""
    out, unclear = [], 0
    for group in _clusters([*visible, *hidden]):
        area = unary_union(group)
        labels = [
            (area.distance(Point(t.at)), m)
            for t in notes
            if (m := _FLIGHT.search(plain(t.value))) and area.distance(Point(t.at)) < _LABEL_REACH_M
        ]
        label = min(labels, key=lambda i: i[0])[1] if labels else None
        if label and label[1] == "XUONG":
            continue
        up = _direction(group, hidden, arrows)
        if up is None:
            unclear += 1
            continue
        group.sort(key=lambda g: g.centroid.x * up[0] + g.centroid.y * up[1])
        risers = int(label[2]) if label else len(group) + 1
        written = float(label[4]) / 1000 if label and label[4] else None
        # Vế ngắn (bậc thềm) đi tới sàn tầng này; vế dài đi lên sàn tầng trên
        porch = written is not None and risers * written < height / 2
        rise = written if porch and written else height / risers
        base = -risers * rise if porch else 0.0
        out.append(Flight([(g, base + rise * (i + 1)) for i, g in enumerate(group)], rise))
    return out, unclear


def _clusters(shapes: list[Polygon]) -> list[list[Polygon]]:
    groups: list[list[Polygon]] = []
    for s in shapes:
        near = [g for g in groups if any(s.distance(o) < _TOUCH_M for o in g)]
        groups = [g for g in groups if not any(g is n for n in near)]
        groups.append([s, *(o for g in near for o in g)])
    return groups


def _direction(group: list[Polygon], hidden: list[Polygon], arrows: list[Line]) -> XY | None:
    """Chiều đi lên: từ phần dưới mặt cắt tới phần khuất; không có phần khuất thì theo mũi tên."""
    above = [g for g in group if any(g is h for h in hidden)]
    below = [g for g in group if not any(g is h for h in hidden)]
    if above and below:
        a, b = unary_union(below).centroid, unary_union(above).centroid
        return _unit((a.x, a.y), (b.x, b.y))
    area = unary_union(group).buffer(0.1)
    heads = [i.points[1] for i in arrows if len(i.points) == 3]
    for line in arrows:
        if len(line.points) == 2 and all(area.contains(Point(p)) for p in line.points):
            a_, b_ = line.points
            if any(math.dist(h, b_) < 0.01 for h in heads):
                return _unit(a_, b_)
            if any(math.dist(h, a_) < 0.01 for h in heads):
                return _unit(b_, a_)
    return None


def _unit(a: XY, b: XY) -> XY | None:
    n = math.dist(a, b)
    return None if n < 1e-6 else ((b[0] - a[0]) / n, (b[1] - a[1]) / n)


def beam_depths(beams: Sequence[Polygon], texts: Sequence[Text]) -> list[Measure]:
    """Chiều cao dầm từ chữ tiết diện "D220x400" nằm trên dầm; dầm không ghi thì theo dầm cùng tầng."""
    marks = [
        (Point(t.at), float(m[2]) / 1000) for t in texts if (m := _BEAM.search(plain(t.value)))
    ]
    common = Counter(d for _, d in marks).most_common(1)
    fallback = common[0][0] if common else defaults.BEAM_DEPTH_M
    out = []
    for beam in beams:
        near = [(beam.distance(p), d) for p, d in marks if beam.distance(p) < 0.15]
        out.append(
            Measure(value_m=min(near)[1], source="drawing")
            if near
            else Measure(value_m=fallback, source="assumed")
        )
    return out


def furniture_name(block: Block) -> str:
    """Tên để engine ổ cắm nhận loại: bỏ tiền tố NT_ và số thứ tự, gạch dưới thành khoảng trắng."""
    name = block.name
    if name.startswith("NT_"):
        name = re.sub(r"_\d+$", "", name[3:])
    return name.replace("_", " ").strip() or block.name


def furniture_group(name: str) -> Group:
    # "TuLanh2Canh" → "Tu Lanh 2 Canh"
    words = plain(re.sub(r"(?<=[a-zà-ỹ])(?=[A-Z0-9])", " ", name).replace("-", " "))
    return next((g for g, pattern in _GROUPS if re.search(pattern, words)), "other")


def footprint(block: Block) -> Polygon | None:
    """Hình chữ nhật bao theo hướng của block."""
    points = [p for i in block.lines for p in i.points]
    if not points:
        return None
    (ax, ay), (bx, by) = block.x_axis, (-block.x_axis[1], block.x_axis[0])
    u = [x * ax + y * ay for x, y in points]
    v = [x * bx + y * by for x, y in points]
    corners = ((min(u), min(v)), (max(u), min(v)), (max(u), max(v)), (min(u), max(v)))
    shape = Polygon([(p * ax + q * bx, p * ay + q * by) for p, q in corners])
    return shape if min(max(u) - min(u), max(v) - min(v)) > 0.02 else None
