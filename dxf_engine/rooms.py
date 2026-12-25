"""Phòng: vùng kín giữa tường (đã lấp ô cửa) và nét ngăn, gán tên theo chữ nằm trong vùng."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union

from contracts.building_draft import XY
from dxf_engine.layers import plain
from dxf_engine.reading import Line, Text
from dxf_engine.walls import snapped

MIN_ROOM_M2 = 0.1
AREA_TOL = 0.03  # lệch cho phép giữa diện tích ghi trên bản vẽ và diện tích vùng kín
_WALL_GAP_M = 0.3
_AREA_TEXT = re.compile(r"^(?:S|DT)\s*[=:]|M2$|M²$")


@dataclass
class Region:
    polygon: Polygon
    names: list[str] = field(default_factory=list)
    noted_area: float | None = None  # "S = … m²" ghi cạnh tên phòng


def regions(solid: BaseGeometry, separators: list[Line]) -> list[Region]:
    x0, y0, x1, y1 = solid.bounds
    frame = box(x0 - 1, y0 - 1, x1 + 1, y1 + 1)
    cuts = [LineString(i.points) for i in separators]
    # làm tròn trước, rồi cắt nét tại giao điểm: polygonize cần các nét chỉ gặp nhau ở đầu mút
    net = unary_union([snapped(g) for g in (frame.boundary, solid.boundary, *cuts)])
    out = []
    for g in polygonize(net):
        inside = not solid.contains(g.representative_point())
        if inside and not g.touches(frame.boundary) and g.area >= MIN_ROOM_M2:
            # đầu nét ngăn thừa trong tường không tạo khe
            if not g.buffer(-0.02).is_empty:
                out.append(Region(Polygon(g.exterior, g.interiors)))
    return sorted(out, key=lambda r: (round(r.polygon.bounds[0], 2), round(r.polygon.bounds[1], 2)))


def assign_names(found: list[Region], texts: list[Text], leaders: list[Line]) -> list[Text]:
    """Gán tên vào vùng; chữ đặt ngoài có đường dẫn thì theo đầu kia. Trả các tên không thuộc vùng nào."""
    lost = []
    areas = [
        (t, float(m[1].replace(",", ".")))
        for t in texts
        if (m := re.search(r"(\d+(?:[.,]\d+)?)\s*M(?:2|²)$", plain(t.value)))
    ]
    for t in sorted(texts, key=lambda t: (-t.at[1], t.at[0])):
        if _AREA_TEXT.search(plain(t.value)) or not t.value.strip():
            continue
        at = Point(_anchor(t, leaders))
        home = next((r for r in found if r.polygon.contains(at)), None)
        if home is None:
            lost.append(t)
        elif t.value.strip() not in home.names:
            home.names.append(t.value.strip())
            near = [
                (math.dist(a.at, t.at), value)
                for a, value in areas
                if math.dist(a.at, t.at) < 3 * t.height
            ]
            home.noted_area = min(near)[1] if near else None
    return lost


def join_by_area(found: list[Region]) -> list[tuple[Region, float]]:
    """Ghép vùng không tên sát vách khi diện tích ghi trên bản vẽ cho biết phòng gồm cả vùng đó.

    Ví dụ WC có buồng tắm hoặc sảnh đệm sau một vách ngăn. Trả các vùng đã ghép và diện tích trước đó.
    """
    joined = []
    for r in list(found):
        if len(r.names) != 1 or r.noted_area is None:
            continue
        before, noted = r.polygon.area, r.noted_area
        if before >= noted * (1 - AREA_TOL):
            continue
        options = []
        for other in found:
            if other.names or other.polygon.distance(r.polygon) > _WALL_GAP_M:
                continue
            both = unary_union([r.polygon, other.polygon])
            gap = _WALL_GAP_M / 2
            whole = both.buffer(gap, join_style="mitre").buffer(-gap, join_style="mitre")
            if isinstance(whole, Polygon) and abs(whole.area - noted) <= noted * AREA_TOL:
                options.append((abs(whole.area - noted), other, whole))
        if options:
            _, other, whole = min(options, key=lambda i: i[0])
            r.polygon = whole
            found.remove(other)
            joined.append((r, before))
    return joined


def _anchor(text: Text, leaders: list[Line]) -> XY:
    near = max(2 * text.height, 0.15)
    for line in leaders:
        a, b = line.points[0], line.points[-1]
        if len(line.points) == 2 and math.dist(a, b) > near:
            for tip, far in ((a, b), (b, a)):
                if math.dist(tip, text.at) <= near < math.dist(far, text.at):
                    return far
    return text.at
