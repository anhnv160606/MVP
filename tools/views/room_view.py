"""Ảnh mặt bằng một phòng cho model (docs/agent-flow.md §6.10, M59). Hàm thuần: không đọc IFC, không I/O.

Kiến trúc vẽ từ mặt bằng 2D đã trích cho Workbench (``elements`` của một tầng, ``ifc_engine/floor_plan.py``), nên bàn
ghế có nét như mặt bằng kỹ sư đang xem.

Trên ảnh chỉ có số, chữ x, y và thước tỉ lệ; tên và id nằm ở bảng ``symbols`` trả bằng chữ. Nhờ vậy không
vướng phông tiếng Việt và chữ trong bản vẽ không bao giờ nằm trong ảnh.
"""

from __future__ import annotations

import io
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from contracts.project import Opening, Space, SpaceGeometry
from contracts.views import ViewItem, ViewRoute
from ifc_engine.floor_plan import LINE_LAYERS
from ifc_engine.geometry import point_in_polygon

XY = tuple[float, float]
Window = tuple[float, float, float, float]
Element = Mapping[str, Any]  # một phần tử trong ``storeys[].elements`` của mặt bằng

# Trình bày ảnh, không phải giá trị kỹ thuật điện.
MAX_SIDE_PX = 1_024  # vừa với IMAGE_TOKENS của ngân sách
MIN_SIDE_PX = 384
SMOOTH = 2  # vẽ to gấp đôi rồi thu nhỏ cho nét mịn
AROUND_M = 1.0  # phần sát quanh phòng
BORDER_PX = 44  # chỗ cho trục và thước
MAX_SYMBOLS = 50
BAR_STEPS_M = (0.5, 1.0, 2.0, 5.0, 10.0)
WHITE, FLOOR, NEXT_ROOM = "#ffffff", "#f3f7fb", "#c5ced6"
WALL, WINDOW, DOOR, FURNITURE, ROUTE = "#3b4650", "#2f8fd8", "#a86b12", "#8a7a5c", "#5b8def"
FURNITURE_FILL, STAIR = "#f1ebdf", "#6f8f7a"
FAINT_FILL, FAINT_LINE = "#faf8f4", "#d3ccbf"  # đồ của phòng khác
INK, FAINT = "#111820", "#aab4bd"
COLOURS = {
    "light": "#e0a800",
    "outlet": "#d1492e",
    "switch": "#7a4fc4",
    "junction_box": "#5f7a88",
    "panel": "#b3001b",
}
OTHER_COLOUR = "#0b8f8c"


@dataclass(frozen=True)
class Symbol:
    number: int
    entity_id: str
    type: str  # device_type, "panel" hoặc "furniture"
    name: str
    at: XY


@dataclass
class RoomScene:
    space_id: str
    name: str
    outline: list[XY]
    openings: list[Opening]
    neighbours: list[list[XY]] = field(default_factory=list)
    elements: list[Element] = field(default_factory=list)  # kiến trúc trong khung nhìn
    own: set[str] = field(default_factory=set)  # guid bàn ghế, thiết bị của phòng này
    symbols: list[Symbol] = field(default_factory=list)
    outside: list[tuple[str, XY]] = field(default_factory=list)  # ngoài phòng: vẽ mờ, không số
    routes: list[list[XY]] = field(default_factory=list)
    unnumbered: int = 0

    @property
    def window(self) -> Window:
        xs, ys = [p[0] for p in self.outline], [p[1] for p in self.outline]
        return (
            min(xs) - AROUND_M,
            min(ys) - AROUND_M,
            max(xs) + AROUND_M,
            max(ys) + AROUND_M,
        )

    def table(self) -> dict[str, Any]:
        """Phần chữ đi kèm ảnh: số trên ảnh ứng với phần tử nào."""
        low_x, low_y, high_x, high_y = self.window
        found: dict[str, Any] = {
            "space_id": self.space_id,
            "room": self.name,
            "shown_m": {
                "x": [round(low_x, 2), round(high_x, 2)],
                "y": [round(low_y, 2), round(high_y, 2)],
            },
            "symbols": [
                {
                    "n": s.number,
                    "entity_id": s.entity_id,
                    "type": s.type,
                    "name": s.name,
                    "x_m": round(s.at[0], 2),
                    "y_m": round(s.at[1], 2),
                }
                for s in self.symbols
            ],
            "routes_drawn": len(self.routes),
        }
        if self.unnumbered:
            found["not_numbered"] = self.unnumbered
        return found


def build_scene(
    *,
    space: Space,
    geometry: SpaceGeometry,
    openings: Sequence[Opening],
    elements: Sequence[Element],
    neighbours: Sequence[Sequence[XY]],
    items: Sequence[ViewItem],
    members: Collection[str],
    routes: Sequence[ViewRoute],
) -> RoomScene:
    """``elements``, ``items``, ``routes``: của cả tầng; ở đây chỉ giữ phần rơi vào khung nhìn. ``members``: id các phần tử
    thuộc phòng này (hai mặt của một vách có thể cách nhau vài cm nên không đoán theo vị trí). Thứ tự đánh số theo loại,
    tên, id nên cùng một bản nháp luôn ra cùng số."""
    outline = [(p.x, p.y) for p in geometry.footprint]
    if len(outline) < 3:
        low, high = space.bbox.min, space.bbox.max
        outline = [(low.x, low.y), (high.x, low.y), (high.x, high.y), (low.x, high.y)]
    scene = RoomScene(
        space_id=space.space_id,
        name=space.long_name or space.name,
        outline=outline,
        openings=list(openings),
    )
    inside: list[ViewItem] = []
    for item in items:
        at = (item.x_m, item.y_m)
        if item.entity_id in members:
            inside.append(item)
        elif _within(at, scene.window):
            scene.outside.append((_kind(item), at))
    inside.sort(key=lambda i: (i.kind != "device", i.type, i.name, i.entity_id))
    number = 0
    for item in inside:
        if number >= MAX_SYMBOLS:
            scene.unnumbered += 1
            scene.outside.append((_kind(item), (item.x_m, item.y_m)))
            continue
        number += 1
        scene.symbols.append(
            Symbol(number, item.entity_id, _kind(item), item.name, (item.x_m, item.y_m))
        )
    boxes = [(e, _box(e)) for e in elements if e["geometry"]]
    scene.elements = [e for e, box in boxes if _overlap(box, scene.window)]
    for piece, box in sorted(boxes, key=lambda b: (b[0]["name"] or "", b[0]["guid"])):
        centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        if piece["layer"] not in LINE_LAYERS or not point_in_polygon(centre, outline):
            continue
        scene.own.add(piece["guid"])
        if number >= MAX_SYMBOLS:
            scene.unnumbered += 1
            continue
        number += 1
        scene.symbols.append(
            Symbol(number, piece["guid"], "furniture", piece["name"] or "", centre)
        )
    scene.neighbours = [list(n) for n in neighbours if any(_within(p, scene.window) for p in n)]
    scene.routes = [list(r.points_m) for r in routes if _crosses(r.points_m, scene.window)]
    return scene


def _kind(item: ViewItem) -> str:
    return "panel" if item.kind == "panel" else item.type


def _box(element: Element) -> Window:
    points = [p for shape in element["geometry"] for p in shape["exterior"]]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _within(at: XY, window: Window) -> bool:
    return window[0] <= at[0] <= window[2] and window[1] <= at[1] <= window[3]


def _crosses(points: Sequence[XY], window: Window) -> bool:
    low_x, low_y, high_x, high_y = window
    return any(
        max(a[0], b[0]) >= low_x
        and min(a[0], b[0]) <= high_x
        and max(a[1], b[1]) >= low_y
        and min(a[1], b[1]) <= high_y
        for a, b in zip(points, points[1:], strict=False)
    )


def swing(opening: Opening) -> tuple[XY, XY, XY, float] | None:
    """(bản lề, hướng tay nắm, hướng mở, bề rộng) của cửa một cánh; None khi IFC không ghi đủ."""
    if opening.kind != "door" or opening.handle_dir is None or opening.open_dir is None:
        return None
    box = opening.bbox
    hx, hy = opening.handle_dir
    width = (box.max.x - box.min.x) * abs(hx) + (box.max.y - box.min.y) * abs(hy)
    cx, cy = (box.min.x + box.max.x) / 2, (box.min.y + box.max.y) / 2
    hinge = (cx - hx * width / 2, cy - hy * width / 2)
    return hinge, (hx, hy), (opening.open_dir[0], opening.open_dir[1]), width


class _Paper:
    """Đổi mét sang điểm ảnh: x sang phải, y lên trên."""

    def __init__(self, scene: RoomScene):
        low_x, low_y, high_x, high_y = scene.window
        across, up = high_x - low_x, high_y - low_y
        self.px_per_m = (MAX_SIDE_PX - 2 * BORDER_PX) / max(across, up)
        side = [
            max(MIN_SIDE_PX, round(length * self.px_per_m) + 2 * BORDER_PX)
            for length in (across, up)
        ]
        self.size = (min(side[0], MAX_SIDE_PX), min(side[1], MAX_SIDE_PX))
        self.low_x, self.high_y = low_x, high_y
        self.image = Image.new("RGB", (self.size[0] * SMOOTH, self.size[1] * SMOOTH), WHITE)
        self.draw = ImageDraw.Draw(self.image)
        self.taken: list[tuple[float, float, float, float]] = []

    def at(self, point: XY) -> XY:
        return (
            (BORDER_PX + (point[0] - self.low_x) * self.px_per_m) * SMOOTH,
            (BORDER_PX + (self.high_y - point[1]) * self.px_per_m) * SMOOTH,
        )

    def line(self, points: Sequence[XY], colour: str, width: float) -> None:
        self.draw.line(
            [self.at(p) for p in points], fill=colour, width=round(width * SMOOTH), joint="curve"
        )

    def area(self, points: Sequence[XY], fill: str | None, edge: str | None = None) -> None:
        self.draw.polygon([self.at(p) for p in points], fill=fill, outline=edge, width=SMOOTH)

    def shape(
        self, element: Element, fill: str | None, edge: str | None = None, width: float = 1
    ) -> None:
        """Hình thật của phần tử. Lỗ được chừa ra: tường khép kín quanh phòng không tô kín phòng."""
        for part in element["geometry"]:
            rings = [[self.at(p) for p in ring] for ring in (part["exterior"], *part["holes"])]
            if fill is not None:
                self._fill(rings, fill)
            if edge is not None:
                for ring in rings:
                    self.draw.line(
                        [*ring, ring[0]], fill=edge, width=round(width * SMOOTH), joint="curve"
                    )

    def _fill(self, rings: Sequence[Sequence[XY]], fill: str) -> None:
        xs, ys = [p[0] for p in rings[0]], [p[1] for p in rings[0]]
        left, top = max(0, math.floor(min(xs))), max(0, math.floor(min(ys)))
        right = min(self.image.width, math.ceil(max(xs)) + 1)
        bottom = min(self.image.height, math.ceil(max(ys)) + 1)
        if left >= right or top >= bottom:
            return
        mask = Image.new("1", (right - left, bottom - top))
        pen = ImageDraw.Draw(mask)
        for index, ring in enumerate(rings):
            pen.polygon([(x - left, y - top) for x, y in ring], fill=int(index == 0))
        self.image.paste(fill, (left, top, right, bottom), mask)

    def trim(self) -> None:
        """Xóa nét vẽ tràn ra lề, để trục và thước đọc được."""
        width, height = self.image.size
        edge = (BORDER_PX - 4) * SMOOTH
        for box in (
            (0, 0, width, edge),
            (0, height - edge, width, height),
            (0, 0, edge, height),
            (width - edge, 0, width, height),
        ):
            self.draw.rectangle(box, fill=WHITE)

    def text(self, at: XY, text: str, colour: str, size: int = 15) -> None:
        font = ImageFont.load_default(size * SMOOTH)
        self.draw.text(
            at,
            text,
            fill=colour,
            font=font,
            anchor="mm",
            stroke_width=3 * SMOOTH,
            stroke_fill=WHITE,
        )

    def label(
        self, point: XY, number: int, colour: str, gap: float, *, inside: bool = False
    ) -> None:
        """Số cạnh ký hiệu, ở phía đầu tiên không đè lên số hay ký hiệu khác. ``inside``: thử ngay giữa trước."""
        x, y = self.at(point)
        half_w, half_h = (5 + 4 * len(str(number))) * SMOOTH, 9 * SMOOTH
        spots = [(x, y)] if inside else []
        for ring in (1.0, 1.7, 2.4):
            reach = (gap + 11) * SMOOTH * ring
            spots += [
                (x + reach * math.cos(turn * math.pi / 4), y - reach * math.sin(turn * math.pi / 4))
                for turn in (1, 3, 7, 5, 0, 4, 2, 6)
            ]
        boxes = [(cx - half_w, cy - half_h, cx + half_w, cy + half_h) for cx, cy in spots]
        width, height = self.image.size
        chosen = next(
            (
                n
                for n, box in enumerate(boxes)
                if not any(_overlap(box, other) for other in self.taken)
                and box[0] >= 0
                and box[1] >= 0
                and box[2] <= width
                and box[3] <= height
            ),
            0,
        )
        self.taken.append(boxes[chosen])
        if chosen >= 8 and not inside:  # số nằm xa: nối về ký hiệu
            self.draw.line([(x, y), spots[chosen]], fill=colour, width=SMOOTH)
        self.text(spots[chosen], str(number), colour)


def _overlap(a: Sequence[float], b: Sequence[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def draw_room(scene: RoomScene) -> bytes:
    """PNG, cạnh dài tối đa ``MAX_SIDE_PX``."""
    paper = _Paper(scene)
    for outline in scene.neighbours:
        paper.area(outline, None, NEXT_ROOM)
    paper.area(scene.outline, FLOOR)
    paper.line([*scene.outline, scene.outline[0]], NEXT_ROOM, 1)
    _architecture(paper, scene)
    _openings(paper, scene)
    for points in scene.routes:
        paper.line(points, ROUTE, 2)
    _symbols(paper, scene)
    paper.trim()
    _axes(paper)
    small = paper.image.resize(paper.size, Image.Resampling.LANCZOS)
    out = io.BytesIO()
    small.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _architecture(paper: _Paper, scene: RoomScene) -> None:
    """Thứ tự như Workbench: thang và bàn ghế trước, tường đè lên. Bỏ sàn, trần và các lớp không nêu ở đây."""
    for element in scene.elements:
        if element["layer"] in ("stair", "rail"):
            paper.shape(element, None, STAIR)
    pieces = [e for e in scene.elements if e["layer"] in LINE_LAYERS]
    for piece in sorted(pieces, key=_top):
        fill, edge = (
            (FURNITURE_FILL, FURNITURE) if piece["guid"] in scene.own else (FAINT_FILL, FAINT_LINE)
        )
        lines = piece.get("lines")
        paper.shape(piece, fill, None if lines else edge)
        for line in lines or ():
            paper.line(line, edge, 1)
    for element in scene.elements:
        cut = element["geometry_mode"] == "section"
        if element["layer"] == "wall":
            paper.shape(element, WALL if cut else None, WALL)
        elif element["layer"] == "structure" and cut:  # dầm trên trần không có mặt cắt
            paper.shape(element, WALL, WALL)


def _top(piece: Element) -> float:
    """Món thấp vẽ trước; không rõ cao độ thì nằm dưới cùng (``drawSequence()`` trong ui.js)."""
    level = piece.get("z_level")
    return -math.inf if level is None else float(level)


def _openings(paper: _Paper, scene: RoomScene) -> None:
    drawn = set()
    for element in scene.elements:
        if element["layer"] in ("window", "door"):
            drawn.add(element["guid"])
            paper.shape(element, WHITE, WINDOW if element["layer"] == "window" else DOOR, 1.5)
    for opening in scene.openings:
        if opening.element_id not in drawn:  # mặt bằng không có hình của cửa này
            low, high = opening.bbox.min, opening.bbox.max
            corners = [(low.x, low.y), (high.x, low.y), (high.x, high.y), (low.x, high.y)]
            paper.area(corners, WHITE, WINDOW if opening.kind == "window" else DOOR)
        found = swing(opening)
        if found is None:
            continue
        hinge, handle, towards, width = found
        arc = [
            (
                hinge[0] + width * (handle[0] * math.cos(a) + towards[0] * math.sin(a)),
                hinge[1] + width * (handle[1] * math.cos(a) + towards[1] * math.sin(a)),
            )
            for a in (step * math.pi / 24 for step in range(13))
        ]
        paper.line(arc, DOOR, 1.5)
        paper.line([hinge, arc[-1]], DOOR, 3)


def _symbols(paper: _Paper, scene: RoomScene) -> None:
    radius = 7
    placed = [s for s in scene.symbols if s.type != "furniture"]
    for _kind_, at in scene.outside:
        _mark(paper, at, FAINT, radius - 2, square=False)
    for symbol in placed:
        colour = COLOURS.get(symbol.type, OTHER_COLOUR)
        _mark(paper, symbol.at, colour, radius, square=symbol.type in ("panel", "switch"))
        x, y = paper.at(symbol.at)
        reach = radius * SMOOTH
        paper.taken.append((x - reach, y - reach, x + reach, y + reach))
    for symbol in placed:
        paper.label(symbol.at, symbol.number, COLOURS.get(symbol.type, OTHER_COLOUR), radius)
    for symbol in scene.symbols:
        if symbol.type == "furniture":
            paper.label(symbol.at, symbol.number, FURNITURE, 0, inside=True)


def _mark(paper: _Paper, at: XY, colour: str, radius: float, *, square: bool) -> None:
    x, y = paper.at(at)
    reach = radius * SMOOTH
    box = (x - reach, y - reach, x + reach, y + reach)
    if square:
        paper.draw.rectangle(box, fill=colour, outline=WHITE, width=SMOOTH)
    else:
        paper.draw.ellipse(box, fill=colour, outline=WHITE, width=SMOOTH)


def _axes(paper: _Paper) -> None:
    """Góc dưới trái: chiều trục x, y. Góc dưới phải: thước tỉ lệ."""
    width, height = paper.image.size
    s = SMOOTH
    x, y, arm = 16 * s, height - 14 * s, 26 * s
    for tip, wings in (
        ((x + arm, y), ((-6, -4), (-6, 4))),
        ((x, y - arm), ((-4, 6), (4, 6))),
    ):
        paper.draw.line([(x, y), tip], fill=INK, width=2 * s)
        paper.draw.polygon([tip, *((tip[0] + a * s, tip[1] + b * s) for a, b in wings)], fill=INK)
    paper.text((x + arm + 10 * s, y), "x", INK)
    paper.text((x + 1 * s, y - arm - 9 * s), "y", INK)
    room = (width - 110 * s) / 2
    step = max((v for v in BAR_STEPS_M if v * paper.px_per_m * s <= room), default=BAR_STEPS_M[0])
    length = step * paper.px_per_m * s
    right, line = width - 16 * s, height - 12 * s
    paper.draw.line([(right - length, line), (right, line)], fill=INK, width=2 * s)
    for end in (right - length, right):
        paper.draw.line([(end, line - 5 * s), (end, line + 5 * s)], fill=INK, width=2 * s)
    paper.text((right - length / 2, line - 14 * s), f"{step:g} m", INK, 13)


def versions_of(drafts: Mapping[str, Mapping[str, Any] | None]) -> dict[str, int]:
    return {stage: int(row["version"]) for stage, row in drafts.items() if row}
