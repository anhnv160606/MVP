"""Xuất mặt bằng 2D kiểu AutoCAD (DXF R2010, mm) từ IFC kiến trúc, làm file mẫu cho DXF → IFC4.

Công cụ tạo dữ liệu mẫu, không chạy trong server:

    uv run python scripts/ifc_to_dxf_sample.py <file.ifc> <thư mục ra>

Phần tử được chọn theo **cao độ** chứ không theo tầng gán trong IFC (Revit gán tường tầng 1 vào "SÂN").
Gốc tọa độ bản vẽ là giao hai trục đầu tiên (1–A); độ dời so với IFC được in ra khi chạy.
"""

from __future__ import annotations

import argparse
import json
import math
import pickle
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import ezdxf
import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.placement as P
import ifcopenshell.util.unit as U
import numpy as np
from ezdxf.enums import TextEntityAlignment as Align
from shapely.geometry import LineString, MultiPolygon, Polygon, box
from shapely.ops import linemerge, unary_union
from shapely.strtree import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ifc_engine.floor_plan import (  # noqa: E402
    LINE_LAYERS,
    category_of,
    elements_in_storey,
    footprint_polygons,
    layer_of,
    section_polygons,
    storey_elevation,
)
from ifc_engine.plan_lines import PlanLines  # noqa: E402

MESH_TYPES = (
    "IfcWall", "IfcSlab", "IfcColumn", "IfcBeam", "IfcStairFlight",
    "IfcRailing", "IfcSpace", "IfcDoor", "IfcWindow",
)  # fmt: skip
CUT_M = 1.2  # mặt cắt trên sàn hoàn thiện
ROOF_CUT_M = 0.5  # mái: cắt qua tường chắn mái
TOL_M = 0.02

# tên: (màu ACI, nét, bề dày 1/100 mm)
LAYERS = {
    "A-TRUC": (8, "CENTER", 13),
    "A-TUONG": (2, "CONTINUOUS", 50),
    "A-TUONG-THAP": (3, "CONTINUOUS", 18),
    "A-TUONG-HATCH": (8, "CONTINUOUS", 9),
    "A-COT": (1, "CONTINUOUS", 50),
    "A-COT-HATCH": (8, "CONTINUOUS", 9),
    "A-CUA-DI": (4, "CONTINUOUS", 25),
    "A-CUA-SO": (5, "CONTINUOUS", 25),
    "A-THANG": (3, "CONTINUOUS", 18),
    "A-THANG-KHUAT": (8, "DASHED", 13),
    "A-LAN-CAN": (6, "CONTINUOUS", 18),
    "A-SAN": (9, "CONTINUOUS", 13),
    "A-THONG-TANG": (8, "DASHED", 13),
    "A-MAI-KHUAT": (8, "DASHED", 13),
    "A-HOAN-THIEN": (9, "CONTINUOUS", 9),
    "S-DAM": (30, "DASHED", 13),
    "A-NOI-THAT": (9, "CONTINUOUS", 13),
    "A-TB-VE-SINH": (140, "CONTINUOUS", 13),
    "A-CAY-XANH": (82, "CONTINUOUS", 9),
    "A-TEN-PHONG": (7, "CONTINUOUS", 25),
    "A-RANH-PHONG": (6, "DASHED", 18),
    "A-GHI-CHU": (7, "CONTINUOUS", 18),
    "A-KICH-THUOC": (3, "CONTINUOUS", 13),
    "A-KHUNG-TEN": (7, "CONTINUOUS", 35),
}
FURNITURE_LAYER = {"sanitary": "A-TB-VE-SINH", "plant": "A-CAY-XANH"}


@dataclass
class Item:
    element: Any
    verts: np.ndarray
    faces: np.ndarray

    @property
    def z0(self) -> float:
        return float(self.verts[:, 2].min())

    @property
    def z1(self) -> float:
        return float(self.verts[:, 2].max())

    def section(self, z: float) -> list[Any]:
        return section_polygons(self.verts, self.faces, z)

    def footprint(self) -> list[Any]:
        return footprint_polygons(self.verts, self.faces)


@dataclass
class Opening:
    """Cửa đi / cửa sổ trong hệ tọa độ riêng: x dọc tường 0..width, y từ y0 đến y1 qua bề dày tường."""

    kind: str
    tag: str
    width: float
    height: float
    sill: float
    origin: np.ndarray
    x_axis: np.ndarray
    y0: float
    y1: float
    frame: tuple[float, float]
    hinge_right: bool = False
    double: bool = False
    z0: float = 0.0

    def world(self, x: float, y: float) -> tuple[float, float]:
        p = self.origin + self.x_axis * x + np.array([-self.x_axis[1], self.x_axis[0]]) * y
        return float(p[0]), float(p[1])

    @property
    def angle(self) -> float:
        return math.degrees(math.atan2(self.x_axis[1], self.x_axis[0]))

    @property
    def rect(self) -> Polygon:
        w, a, b = self.width, self.y0, self.y1
        return Polygon([self.world(*c) for c in ((0, a), (w, a), (w, b), (0, b))])

    @property
    def swing(self) -> Polygon:
        """Vùng cánh cửa quét qua (hình chữ nhật bao)."""
        w, b = self.width, self.y1
        d = b + (w / 2 if self.double else w)
        return Polygon([self.world(*c) for c in ((0, b), (w, b), (w, d), (0, d))])


@dataclass
class Model:
    ifc: Any
    scale: float
    items: dict[str, list[Item]] = field(default_factory=dict)
    furniture: list[dict[str, Any]] = field(default_factory=list)
    storeys: list[tuple[str, float]] = field(default_factory=list)
    axes: list[tuple[str, tuple[float, float], tuple[float, float]]] = field(default_factory=list)
    openings: list[Opening] = field(default_factory=list)


def build_meshes(ifc: Any) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    wanted = [e for t in MESH_TYPES for e in ifc.by_type(t) if e.Representation]
    iterator = ifcopenshell.geom.iterator(settings, ifc, 4, include=wanted)
    out: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    if iterator.initialize():
        while True:
            shape = iterator.get()
            out[shape.guid] = (
                np.array(shape.geometry.verts).reshape(-1, 3),
                np.array(shape.geometry.faces).reshape(-1, 3),
            )
            if not iterator.next():
                break
    missing = [e.GlobalId for e in wanted if e.GlobalId not in out]
    if missing:
        raise SystemExit(f"Không dựng được hình học của {len(missing)} phần tử: {missing[:5]}")
    return out


def read_opening(item: Item, meshes: dict[str, Any], scale: float) -> Opening:
    e = item.element
    matrix = np.array(P.get_local_placement(e.ObjectPlacement), dtype=float)
    origin, rot = matrix[:3, 3] * scale, matrix[:3, :3]
    local = (item.verts - origin) @ rot
    host = e.FillsVoids[0].RelatingOpeningElement.VoidsElements[0].RelatingBuildingElement
    wall = (meshes[host.GlobalId][0] - origin) @ rot
    width = float(e.OverallWidth) * scale
    parts = (e.Name or "").split(":")
    op = Opening(
        kind="door" if e.is_a("IfcDoor") else "window",
        tag=parts[1] if len(parts) > 1 else parts[0],
        width=width,
        height=float(e.OverallHeight) * scale,
        sill=0.0,
        origin=origin[:2],
        x_axis=rot[:2, 0],
        y0=float(wall[:, 1].min()),
        y1=float(wall[:, 1].max()),
        frame=(float(local[:, 1].min()), float(local[:, 1].max())),
        z0=item.z0,
    )
    if op.kind == "door":
        kind = getattr(e.IsTypedBy[0].RelatingType, "OperationType", "") if e.IsTypedBy else ""
        op.double = "DOUBLE" in (kind or "")
        # Bản lề ở phía đối diện tay nắm. Không dùng OperationType: file mẫu ghi ngược ở cửa D2.
        band = local[(local[:, 2] > 0.8) & (local[:, 2] < 1.25)]
        knob = band[np.abs(band[:, 1] - op.frame[1]) < 0.03]
        op.hinge_right = bool(len(knob) and knob[:, 0].mean() < width / 2)
    return op


def read_model(path: Path, cache: Path | None) -> Model:
    ifc = ifcopenshell.open(str(path))
    scale = U.calculate_unit_scale(ifc)
    if cache and cache.exists():
        meshes = pickle.loads(cache.read_bytes())
    else:
        meshes = build_meshes(ifc)
        if cache:
            cache.write_bytes(pickle.dumps(meshes))
    m = Model(ifc, scale)
    for t in MESH_TYPES:
        m.items[t] = [Item(e, *meshes[e.GlobalId]) for e in ifc.by_type(t) if e.Representation]
    m.openings = [
        read_opening(i, meshes, scale) for t in ("IfcDoor", "IfcWindow") for i in m.items[t]
    ]
    storeys = sorted(ifc.by_type("IfcBuildingStorey"), key=lambda s: storey_elevation(s, scale))
    m.storeys = [(s.Name, storey_elevation(s, scale)) for s in storeys]
    lines = PlanLines(scale)
    for s in storeys:
        for e in elements_in_storey(s):
            cat = category_of(e)
            if cat and layer_of(e, cat) in LINE_LAYERS | {"other"}:
                got = lines.of(e).get("lines")
                if got:
                    m.furniture.append(
                        {"name": e.Name, "layer": layer_of(e, cat), "storey": s.Name, "lines": got}
                    )
    grid = ifc.by_type("IfcGrid")[0]
    gm = np.array(P.get_local_placement(grid.ObjectPlacement), dtype=float)
    for axis in [*grid.UAxes, *grid.VAxes, *(grid.WAxes or [])]:
        c = axis.AxisCurve
        pts = (
            c.Points.CoordList
            if c.is_a("IfcIndexedPolyCurve")
            else [p.Coordinates for p in c.Points]
        )
        ends = [
            tuple(((gm @ np.array([p[0], p[1], 0, 1]))[:2] * scale).tolist())
            for p in (pts[0], pts[-1])
        ]
        m.axes.append((axis.AxisTag, ends[0], ends[1]))
    return m


def polys(geom: Any) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom] if not geom.is_empty else []
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]


def clean(geoms: list[Any]) -> Any:
    """Hợp và khép khe < 2 mm giữa các tường nối nhau."""
    if not geoms:
        return MultiPolygon()
    g = unary_union(geoms).buffer(0.001, join_style="mitre").buffer(-0.001, join_style="mitre")
    return g.simplify(0.0008)


def treads(item: Item) -> list[tuple[float, Any]]:
    """(cao độ, mặt bậc) từ thấp lên cao: các mặt ngang hướng lên cùng cao độ.

    Lớp hoàn thiện nằm trên bê tông có cùng hình chiếu nên chỉ giữ mặt cao hơn."""
    tri = item.verts[item.faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    up = n[:, 2] > 0.99 * np.maximum(np.linalg.norm(n, axis=1), 1e-12)
    out: list[tuple[float, Any]] = []
    for z in np.unique(tri[up][:, 0, 2].round(3)):
        faces = tri[up & (np.abs(tri[:, 0, 2] - z) < 0.002)]
        shape = unary_union([Polygon(f[:, :2]) for f in faces]).buffer(0)
        if out and z - out[-1][0] < 0.05:
            out.pop()
        out.append((float(z), shape))
    return out


def free_spot(room: Any, half: tuple[float, float], busy: list[Any]) -> tuple[float, float]:
    """Chỗ đặt tên phòng: ít đè nét nhất, rồi gần tâm phòng nhất."""
    tree = STRtree(busy)
    solid = [b for b in busy if isinstance(b, Polygon)]  # thang, vùng quét cửa: không đặt chữ
    allowed = room.difference(unary_union(solid))
    x0, y0, x1, y1 = room.bounds
    c = room.centroid
    best = None
    for x in np.arange(x0 + half[0], x1 - half[0] + 1e-9, 0.1):
        for y in np.arange(y0 + half[1], y1 - half[1] + 1e-9, 0.1):
            area = box(x - half[0], y - half[1], x + half[0], y + half[1])
            if not allowed.contains(area):
                continue
            hits = len(tree.query(area, predicate="intersects"))
            score = (hits, math.hypot(x - c.x, y - c.y), float(x), float(y))
            if best is None or score < best:
                best = score
    if best is None:
        p = room.representative_point()
        return p.x, p.y
    return best[2], best[3]


class Drawing:
    """Vẽ vào một modelspace; đầu vào là mét hệ IFC, đầu ra mm so với gốc trục 1–A."""

    def __init__(self, model: Model) -> None:
        self.m = model
        self.doc = ezdxf.new("R2010", setup=["linetypes"])
        self.doc.header["$INSUNITS"] = 4
        self.doc.header["$MEASUREMENT"] = 1
        self.doc.header["$LTSCALE"] = 20
        self.msp = self.doc.modelspace()
        self.doc.styles.new("VN", dxfattribs={"font": "arial.ttf"})
        for name, (color, ltype, weight) in LAYERS.items():
            self.doc.layers.add(name, color=color, linetype=ltype, lineweight=weight)
        dim = self.doc.dimstyles.new("TL100")
        dim.dxf.dimtxsty = "VN"
        for key, value in {
            "dimtxt": 200, "dimasz": 120, "dimtsz": 80, "dimexe": 100, "dimexo": 150,
            "dimgap": 60, "dimdec": 0, "dimtad": 1, "dimlfac": 1, "dimdle": 80, "dimrnd": 1,
            "dimclrd": 3, "dimclre": 8, "dimclrt": 7,
        }.items():  # fmt: skip
            dim.set_dxf_attrib(key, value)
        vertical = [a for a in model.axes if abs(a[1][0] - a[2][0]) < 1e-6]
        horizontal = [a for a in model.axes if abs(a[1][1] - a[2][1]) < 1e-6]
        self.vertical = sorted((a[1][0], a[0]) for a in vertical)
        self.horizontal = sorted((a[1][1], a[0]) for a in horizontal)
        self.origin = (self.vertical[0][0], self.horizontal[0][0])
        self.shift_mm = 0.0
        self.counts: Counter[str] = Counter()

    # --- nguyên thủy -------------------------------------------------------------------------

    def pt(self, p: Any) -> tuple[float, float]:
        return (
            round((p[0] - self.origin[0]) * 1000, 1),
            round((p[1] - self.origin[1]) * 1000 + self.shift_mm, 1),
        )

    def poly(self, geom: Any, layer: str, hatch: tuple[str, str, float] | None = None) -> None:
        for g in polys(geom):
            rings = [[self.pt(c) for c in r.coords[:-1]] for r in (g.exterior, *g.interiors)]
            for ring in rings:
                self.msp.add_lwpolyline(ring, close=True, dxfattribs={"layer": layer})
            if hatch:
                h = self.msp.add_hatch(dxfattribs={"layer": hatch[0]})
                if hatch[1] != "SOLID":
                    h.set_pattern_fill(hatch[1], scale=hatch[2])
                for i, ring in enumerate(rings):
                    h.paths.add_polyline_path(ring, is_closed=True, flags=1 if i == 0 else 16)

    def line(self, points: Any, layer: str) -> None:
        self.msp.add_lwpolyline([self.pt(p) for p in points], dxfattribs={"layer": layer})

    def text(self, value: str, p: Any, layer: str, height: float = 200, rotation: float = 0) -> Any:
        t = self.msp.add_text(
            value,
            height=height,
            rotation=rotation,
            dxfattribs={"layer": layer, "style": "VN"},
        )
        t.set_placement(self.pt(p), align=Align.MIDDLE_CENTER)
        return t

    def dim(self, a: Any, b: Any, base: Any, angle: float) -> None:
        self.msp.add_linear_dim(
            base=self.pt(base), p1=self.pt(a), p2=self.pt(b), angle=angle, dimstyle="TL100",
            dxfattribs={"layer": "A-KICH-THUOC"},
        ).render()  # fmt: skip

    # --- cửa ---------------------------------------------------------------------------------

    def door_block(self, op: Opening) -> str:
        """Gốc block ở góc bản lề, trên mặt tường phía mở; cánh vẽ mở 90° về +Y."""
        w = round(op.width * 1000)
        name = f"{op.tag}_{w}x{round(op.height * 1000)}"
        if name in self.doc.blocks:
            return name
        b = self.doc.blocks.new(name)
        attr = {"layer": "0"}
        leaf = w / 2 if op.double else w
        for x, sign in ((0, 1), (w, -1)) if op.double else ((0, 1),):
            b.add_lwpolyline(
                [(x, 0), (x + sign * 40, 0), (x + sign * 40, leaf), (x, leaf)],
                close=True,
                dxfattribs=attr,
            )
            start, end = (0, 90) if sign > 0 else (90, 180)
            b.add_arc((x, 0), leaf, start, end, dxfattribs=attr)
        for x in (0, w - 40):
            b.add_lwpolyline(
                [(x, 0), (x + 40, 0), (x + 40, -100), (x, -100)], close=True, dxfattribs=attr
            )
        self._attdefs(b)
        return name

    def window_block(self, op: Opening) -> str:
        w, t = round(op.width * 1000), round((op.y1 - op.y0) * 1000)
        name = f"{op.tag}_{w}x{round(op.height * 1000)}_T{t}"
        if name in self.doc.blocks:
            return name
        b = self.doc.blocks.new(name)
        attr = {"layer": "0"}
        a, c = ((v - op.y0) * 1000 for v in op.frame)
        a, c = max(a, 0), min(c, t)
        mid = (a + c) / 2
        for y in (0, t):
            b.add_line((0, y), (w, y), dxfattribs=attr)
        b.add_lwpolyline([(0, a), (w, a), (w, c), (0, c)], close=True, dxfattribs=attr)
        for y in (mid - 10, mid + 10):
            b.add_line((0, y), (w, y), dxfattribs=attr)
        self._attdefs(b)
        return name

    def _attdefs(self, block: Any) -> None:
        for tag in ("MA", "RONG", "CAO", "CAO_BE"):
            block.add_attdef(
                tag, (0, 0), dxfattribs={"height": 150, "style": "VN", "layer": "A-GHI-CHU"}
            )

    def opening(self, op: Opening) -> None:
        door = op.kind == "door"
        layer = "A-CUA-DI" if door else "A-CUA-SO"
        mirrored = door and op.hinge_right and not op.double
        at = op.world(op.width if mirrored else 0, op.y1 if door else op.y0)
        ref = self.msp.add_blockref(
            self.door_block(op) if door else self.window_block(op),
            self.pt(at),
            dxfattribs={"layer": layer, "rotation": op.angle, "xscale": -1 if mirrored else 1},
        )
        # Mã cửa: cửa đi đặt trong cung mở, cửa sổ đặt ngoài tường.
        label = op.world(op.width / 2, op.y1 + (0.35 if door else 0.22))
        values = {
            "MA": op.tag,
            "RONG": str(round(op.width * 1000)),
            "CAO": str(round(op.height * 1000)),
            "CAO_BE": str(round(op.sill * 1000)),
        }
        for tag, value in values.items():
            attrib = ref.add_attrib(
                tag, value, dxfattribs={"height": 150, "style": "VN", "layer": "A-GHI-CHU"}
            )
            attrib.set_placement(self.pt(label), align=Align.MIDDLE_CENTER)
            attrib.is_invisible = tag != "MA"
        if door:
            for y in (op.y0, op.y1):
                self.line([op.world(0, y), op.world(op.width, y)], "A-SAN")
        self.counts[op.kind] += 1

    # --- mặt bằng ----------------------------------------------------------------------------

    def plan(self, index: int, *, ground: bool, roof: bool) -> tuple[float, float, float, float]:
        m = self.m
        name, elev = m.storeys[index]
        nxt = m.storeys[index + 1][1] if index + 1 < len(m.storeys) else math.inf
        cut = elev + (ROOF_CUT_M if roof else CUT_M)
        low = elev - 0.5
        openings = [o for o in m.openings if elev - TOL_M <= o.z0 < nxt - 0.5]
        for o in openings:
            o.sill = max(0.0, round(o.z0 - elev, 3))

        walls, tiles, low_walls = [], [], []
        for i in m.items["IfcWall"]:
            is_tile = "Gạch ốp" in (i.element.Name or "")
            if i.z0 < cut < i.z1:
                (tiles if is_tile else walls).extend(i.section(cut))
            elif not is_tile and low <= i.z0 and elev - TOL_M <= i.z1 <= cut:
                self.poly(clean(i.footprint()), "A-TUONG-THAP")
                low_walls.extend(i.footprint())
        # Cửa có bệ cao hơn mặt cắt vẫn thể hiện ô cửa trên tường, như thói quen bản vẽ 2D.
        wall = clean(walls).difference(unary_union([o.rect.buffer(1e-4) for o in openings]))
        wall = unary_union([g for g in polys(wall) if g.area > 0.002])
        self.poly(wall, "A-TUONG", ("A-TUONG-HATCH", "ANSI31", 25))
        for tile in polys(clean(tiles)):
            self.poly(tile, "A-HOAN-THIEN")
        for i in m.items["IfcColumn"]:
            if i.z0 < cut < i.z1:
                self.poly(clean(i.section(cut)), "A-COT", ("A-COT-HATCH", "SOLID", 1))
                self.counts["column"] += 1
        for o in openings:
            self.opening(o)
        columns = [p for i in m.items["IfcColumn"] if i.z0 < cut < i.z1 for p in i.section(cut)]
        solid = unary_union([wall, *low_walls, *columns, *(o.rect for o in openings)])
        self.room_boundaries([i for i in m.items["IfcSpace"] if elev - TOL_M <= i.z0 < cut], solid)

        extent = [wall]
        # Sàn, nền ngoài nhà, thông tầng.
        slabs = [i for i in m.items["IfcSlab"] if low <= i.z0 and i.z1 <= elev + TOL_M]
        structural = clean(
            [p for i in slabs if "Sàn BTCT" in i.element.Name for p in i.footprint()]
        )
        if not ground:
            holes = [Polygon(r) for g in polys(structural) for r in g.interiors]
            for h in holes:
                if h.area > 0.05:
                    self.void(h)
        extent.append(structural)
        self.poly(MultiPolygon([Polygon(g.exterior) for g in polys(structural)]), "A-SAN")
        for i in slabs:
            if "Nền" in i.element.Name:
                fp = clean(i.footprint())
                self.poly(
                    fp, "A-SAN", ("A-CAY-XANH", "GRASS", 15) if "cỏ" in i.element.Name else None
                )
                extent.append(fp)
        for i in m.items["IfcSlab"]:
            if roof and i.z0 > cut:
                self.poly(clean(i.footprint()), "A-MAI-KHUAT")
        # Dầm đỡ sàn tầng trên (nhìn lên): nét khuất kèm tiết diện.
        for i in m.items["IfcBeam"]:
            if elev + 2.0 < i.z0 < nxt:
                for g in polys(clean(i.footprint())):
                    self.poly(g, "S-DAM")
                size = re.search(r"(\d+x\d+)", i.element.Name or "")
                x0, y0, x1, y1 = unary_union(i.footprint()).bounds
                if size:
                    vertical = y1 - y0 > x1 - x0
                    t = self.text(
                        f"D{size[1]}", ((x0 + x1) / 2, (y0 + y1) / 2), "S-DAM", 100,
                        90 if vertical else 0,
                    )  # fmt: skip
                    t.dxf.linetype = "CONTINUOUS"
        for i in m.items["IfcRailing"]:
            if i.z0 < cut < i.z1:
                shape = clean(i.section(cut)) if ground else clean(i.footprint())
                self.poly(shape, "A-LAN-CAN")
            elif elev - TOL_M <= i.z0 < cut:
                self.poly(clean(i.footprint()), "A-LAN-CAN")
        for i in m.items["IfcStairFlight"]:
            if low <= i.z0 < cut:
                self.stair(i, cut, nxt if i.z1 > cut else elev, going_up=True)
                extent.append(unary_union(i.footprint()))
            elif index and i.z0 >= m.storeys[index - 1][1] - TOL_M and elev - 0.3 < i.z1 <= elev:
                self.stair(i, cut, elev, going_up=False)
        self.furniture(name)
        busy = [LineString(x) for f in m.furniture if f["storey"] == name for x in f["lines"]]
        busy += [o.swing for o in openings if o.kind == "door"]
        busy += [b for i in m.items["IfcStairFlight"]
                 if i.z1 > elev - 0.3 and i.z0 < cut for b in i.footprint()]  # fmt: skip
        for i in m.items["IfcSpace"]:
            if elev - TOL_M <= i.z0 < cut:
                self.room(i, busy)

        bounds = unary_union(extent).bounds
        self.axes_and_dims(bounds, openings)
        return self.titles(name, elev, nxt, bounds, openings, roof)

    def room_boundaries(self, spaces: list[Item], solid: Any) -> None:
        """Nét ngăn ở chỗ mở: phần biên IfcSpace không nằm trên tường, tường lửng, cột, ô cửa."""
        near, drawn = solid.buffer(0.03), []
        for i in spaces:
            for g in polys(clean(i.footprint())):
                rest = g.exterior.difference(near)
                rest = linemerge(rest) if rest.geom_type == "MultiLineString" else rest
                for part in getattr(rest, "geoms", [rest]):
                    if part.length < 0.1 or (
                        drawn and part.within(unary_union(drawn).buffer(0.05))
                    ):
                        continue
                    drawn.append(part)
                    c = [np.array(p[:2]) for p in part.coords]
                    # kéo hai đầu chạm vào mặt tường (biên đã bị cắt lùi 30 mm)
                    c[0] = c[0] + (c[0] - c[1]) / np.linalg.norm(c[0] - c[1]) * 0.05
                    c[-1] = c[-1] + (c[-1] - c[-2]) / np.linalg.norm(c[-1] - c[-2]) * 0.05
                    self.line(c, "A-RANH-PHONG")

    def void(self, hole: Polygon) -> None:
        self.poly(hole, "A-THONG-TANG")
        r = hole.minimum_rotated_rectangle
        if hole.area > 0.95 * r.area:
            c = list(r.exterior.coords)
            for a, b in ((0, 2), (1, 3)):
                self.line([c[a], c[b]], "A-THONG-TANG")
        if hole.area > 2:
            p = hole.representative_point()
            self.text("THÔNG TẦNG", (p.x, p.y), "A-GHI-CHU", 150)
        self.counts["void"] += 1

    def stair(self, item: Item, cut: float, top: float, *, going_up: bool) -> None:
        steps = treads(item)
        below = [s for s in steps if s[0] <= cut] if going_up else steps
        above = steps[len(below) :]
        for group, layer in ((below, "A-THANG"), (above, "A-THANG-KHUAT")):
            for _, shape in group:
                self.poly(shape.simplify(0.001), layer)
        centers = [np.array(s[1].centroid.coords[0]) for s in steps]
        d = (centers[-1] - centers[0]) / np.linalg.norm(centers[-1] - centers[0])
        side = np.array([-d[1], d[0]])
        if above:  # nét cắt zíc-zắc ở mép bậc cuối dưới mặt cắt
            x0, y0, x1, y1 = below[-1][1].bounds
            c = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
            half = abs(np.dot([x1 - x0, y1 - y0], side)) / 2 + 0.1
            edge = c + d * abs(np.dot([x1 - x0, y1 - y0], d)) / 2
            ts = [(-half, 0), (-0.08, 0), (-0.03, 0.12), (0.03, -0.12), (0.08, 0), (half, 0)]
            self.line([edge + side * a + d * b for a, b in ts], "A-THANG")
        start, end = centers[0] - d * 0.05, centers[-1] + d * 0.05
        if not going_up:
            start, end = end, start
        layer = "A-GHI-CHU"
        self.line([start, end], layer)
        back = (start - end) / np.linalg.norm(start - end)
        self.line([end + back * 0.2 + side * 0.07, end, end + back * 0.2 - side * 0.07], layer)
        rise = (steps[-1][0] - steps[0][0]) / max(len(steps) - 1, 1)
        risers = len(steps) + (1 if top - steps[-1][0] > rise / 2 else 0)
        x0, y0, x1, y1 = steps[-1][1].bounds
        run = abs(np.dot([x1 - x0, y1 - y0], d))
        label = f"{'LÊN' if going_up else 'XUỐNG'} {risers} BẬC {round(run * 1000)}x{round(rise * 1000)}"
        rotation = 90 if abs(d[1]) > abs(d[0]) else 0
        middle = (centers[0] + centers[-1]) / 2 + side * (0.12 if len(steps) < 4 else 0.25)
        self.text(label, middle, layer, 90 if len(steps) < 4 else 130, rotation)
        self.counts["stair"] += 1

    def furniture(self, storey: str) -> None:
        for f in self.m.furniture:
            if f["storey"] != storey:
                continue
            xs = [p for line in f["lines"] for p in line]
            anchor = np.min(np.array(xs), axis=0)
            base = re.sub(
                r"[^\w\-]+",
                "_",
                (f["name"] or "KHAC").split(":")[-2 if ":" in (f["name"] or "") else 0],
            )
            name = f"NT_{base}_{sum(b.name.startswith('NT_') for b in self.doc.blocks) + 1}"
            block = self.doc.blocks.new(name)
            for line in f["lines"]:
                shape = LineString(line).simplify(0.003) if len(line) > 2 else LineString(line)
                block.add_lwpolyline(
                    [
                        tuple(np.round((np.array(p) - anchor) * 1000, 1).tolist())
                        for p in shape.coords
                    ],
                    dxfattribs={"layer": "0"},
                )
            layer = FURNITURE_LAYER.get(f["layer"], "A-NOI-THAT")
            if f["layer"] == "other":
                layer = "A-HOAN-THIEN"  # phào, gờ trang trí mặt tiền
            self.msp.add_blockref(name, self.pt(anchor), dxfattribs={"layer": layer})
            self.counts["furniture"] += 1

    def room(self, item: Item, busy: list[Any]) -> None:
        fp = unary_union(item.footprint())
        label = (item.element.LongName or item.element.Name or "").upper()
        small = fp.area < 1
        height = 200 if fp.area > 6 else 110
        half = (len(label) * height * 0.0004 + 0.05, height * 0.0018)
        x, y = fp.centroid.x, fp.centroid.y
        if not small:
            x, y = free_spot(fp, half, busy)
        if small:  # hộp kỹ thuật: gạch chéo, ghi tên ra ngoài
            x0, y0, x1, y1 = fp.bounds
            self.line([(x0, y0), (x1, y1)], "A-THONG-TANG")
            self.line([(x0, y1), (x1, y0)], "A-THONG-TANG")
            self.line([(x, y), (x, y0 - 0.35)], "A-GHI-CHU")
            self.text(label, (x, y0 - 0.45), "A-TEN-PHONG", 110)
        else:
            self.text(label, (x, y + height * 0.0008), "A-TEN-PHONG", height)
            self.text(
                f"S = {fp.area:.2f} m²", (x, y - height * 0.0008), "A-TEN-PHONG", height * 0.75
            )
        self.counts["room"] += 1

    def axes_and_dims(self, bounds: Any, openings: list[Opening]) -> None:
        x0, y0, x1, y1 = bounds
        gx = [v for v, _ in self.vertical]
        gy = [v for v, _ in self.horizontal]
        x0, x1, y0, y1 = min(x0, gx[0]), max(x1, gx[-1]), min(y0, gy[0]), max(y1, gy[-1])
        bottom, top, left, right = y0 - 2.6, y1 + 2.6, x0 - 2.2, x1 + 2.2
        r = 0.25
        for v, tag in self.vertical:
            self.line([(v, bottom), (v, top)], "A-TRUC")
            for y in (bottom - r, top + r):
                self.bubble((v, y), tag, r)
        for v, tag in self.horizontal:
            self.line([(left, v), (right, v)], "A-TRUC")
            for x in (left - r, right + r):
                self.bubble((x, v), tag, r)
        # Lớp trong: ô cửa trên hai mặt dài; giữa: trục; ngoài: tổng.
        for face, base in ((gy[0], y0 - 0.8), (gy[-1], y1 + 0.8)):
            cuts = {gx[0], gx[-1]}
            for o in openings:
                a, b = o.world(0, o.y0), o.world(o.width, o.y0)
                if abs(a[1] - b[1]) < 1e-3 and abs(a[1] - face) < 0.4:
                    cuts |= {a[0], b[0]}
            chain = sorted(cuts)
            if len(chain) > 2:
                for a, b in zip(chain, chain[1:], strict=False):
                    self.dim((a, face), (b, face), (a, base), 0)
        for face, sign in ((y0, -1), (y1, 1)):
            for a, b in zip(gx, gx[1:], strict=False):
                self.dim((a, face), (b, face), (a, face + sign * 1.4), 0)
            self.dim((gx[0], face), (gx[-1], face), (gx[0], face + sign * 2.0), 0)
        for face, sign in ((x0, -1), (x1, 1)):
            cuts = {gy[0], gy[-1]}
            grid = gx[0] if sign < 0 else gx[-1]
            for o in openings:
                a, b = o.world(0, o.y0), o.world(o.width, o.y0)
                if abs(a[0] - b[0]) < 1e-3 and abs(a[0] - grid) < 0.4:
                    cuts |= {a[1], b[1]}
            chain = sorted(cuts)
            if len(chain) > 2:
                for a, b in zip(chain, chain[1:], strict=False):
                    self.dim((face, a), (face, b), (face + sign * 0.8, a), 90)
            self.dim((face, gy[0]), (face, gy[-1]), (face + sign * 1.4, gy[0]), 90)

    def bubble(self, p: Any, tag: str, r: float) -> None:
        self.msp.add_circle(
            self.pt(p), r * 1000, dxfattribs={"layer": "A-TRUC", "linetype": "CONTINUOUS"}
        )
        self.text(tag, p, "A-TRUC", 250).dxf.linetype = "CONTINUOUS"

    def level_mark(self, p: Any, elev: float) -> None:
        if "CAO_DO" not in self.doc.blocks:
            b = self.doc.blocks.new("CAO_DO")
            b.add_lwpolyline([(0, 0), (-120, 170), (120, 170)], close=True)
            b.add_line((-250, 0), (250, 0))
            b.add_line((120, 170), (900, 170))
            b.add_attdef("CAO_DO", (150, 200), dxfattribs={"height": 170, "style": "VN"})
        sign = "%%p" if abs(elev) < 5e-4 else ("+" if elev > 0 else "-")
        ref = self.msp.add_blockref("CAO_DO", self.pt(p), dxfattribs={"layer": "A-GHI-CHU"})
        ref.add_auto_attribs({"CAO_DO": f"{sign}{abs(elev):.3f}"})

    def titles(
        self, name: str, elev: float, nxt: float, bounds: Any, openings: list[Opening], roof: bool
    ) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = bounds
        cx = (self.vertical[0][0] + self.vertical[-1][0]) / 2
        ty = min(y0, self.horizontal[0][0]) - 3.9
        self.text(f"MẶT BẰNG {name.upper()}", (cx, ty), "A-KHUNG-TEN", 400)
        self.line([(cx - 2.8, ty - 0.35), (cx + 2.8, ty - 0.35)], "A-KHUNG-TEN")
        self.text("TỈ LỆ 1:100 - ĐƠN VỊ: mm", (cx, ty - 0.6), "A-KHUNG-TEN", 180)
        gx, gy = self.vertical, self.horizontal
        self.level_mark((gx[1][0] + 0.6, gy[0][0] + 3.6), elev)
        if self.m.storeys[0][1] < elev and self.m.storeys[1][1] == elev:
            self.level_mark((gx[2][0] + 1.0, gy[0][0] - 1.35), self.m.storeys[0][1])
        # Bảng thống kê cửa và ghi chú cao độ: phần chiều cao mà mặt bằng không thể hiện.
        tx, y = x1 + 4.0, max(y1, gy[-1][0]) + 1.5
        widths = (1.2, 1.5, 1.5, 1.7, 1.2)
        rows = [("KÝ HIỆU", "RỘNG", "CAO", "CAO BỆ", "SL")]
        table = Counter(
            (o.tag, round(o.width * 1000), round(o.height * 1000), round(o.sill * 1000))
            for o in openings
        )
        rows += [tuple(str(v) for v in (*k, n)) for k, n in sorted(table.items())]
        if openings:
            total = sum(widths)
            self.text("BẢNG THỐNG KÊ CỬA (mm)", (tx + total / 2, y + 0.35), "A-GHI-CHU", 200)
            for r, row in enumerate(rows):
                yy = y - 0.4 * r
                self.line([(tx, yy), (tx + total, yy)], "A-GHI-CHU")
                x = tx
                for w, value in zip(widths, row, strict=True):
                    self.text(value, (x + w / 2, yy - 0.2), "A-GHI-CHU", 150)
                    x += w
            yb = y - 0.4 * len(rows)
            self.line([(tx, yb), (tx + total, yb)], "A-GHI-CHU")
            x = tx
            for w in (0, *widths):
                x += w
                self.line([(x, y), (x, yb)], "A-GHI-CHU")
            y = yb
        notes = [f"CAO ĐỘ SÀN HOÀN THIỆN: {elev:+.3f} m"]
        if math.isfinite(nxt):
            notes.append(f"CHIỀU CAO TẦNG: {round((nxt - elev) * 1000)} mm")
        else:
            tops = sorted(
                {
                    round((i.z1 - elev) * 1000)
                    for i in self.m.items["IfcWall"]
                    if elev - TOL_M <= i.z0 <= elev + ROOF_CUT_M < i.z1 - elev + elev
                }
            )
            notes.append("CAO TƯỜNG CHẮN MÁI: " + ", ".join(map(str, tops)) + " mm")
        notes.append("SÀN BTCT DÀY 120 mm")
        notes.append("TƯỜNG THỂ HIỆN CẢ LỚP TRÁT")
        for i, n in enumerate(notes):
            t = self.text(n, (tx, y - 0.6 - 0.35 * i), "A-GHI-CHU", 160)
            t.set_placement(self.pt((tx, y - 0.6 - 0.35 * i)), align=Align.MIDDLE_LEFT)
        return (min(x0, gx[0][0]) - 3, ty - 1, tx + sum(widths) + 0.3, max(y1, gy[-1][0]) + 3.4)

    def sheet(self, title: str, bounds: tuple[float, float, float, float]) -> None:
        """Trang in A3 tỉ lệ 1:100."""
        layout = self.doc.layouts.get("Layout1")
        layout.page_setup(size=(420, 297), margins=(0, 0, 0, 0), units="mm")
        attr = {"layer": "A-KHUNG-TEN"}
        layout.add_lwpolyline(
            [(25, 5), (415, 5), (415, 292), (25, 292)], close=True, dxfattribs=attr
        )
        layout.add_line((25, 25), (415, 25), dxfattribs=attr)
        layout.add_text(
            f"MẶT BẰNG {title.upper()} - TL 1:100 - BẢN VẼ MẪU SINH TỪ IFC",
            height=5,
            dxfattribs={**attr, "style": "VN"},
        ).set_placement((220, 15), align=Align.MIDDLE_CENTER)
        a, b = self.pt(bounds[:2]), self.pt(bounds[2:])
        layout.add_viewport(
            center=(220, 158), size=(388, 264), view_height=26400,
            view_center_point=((a[0] + b[0]) / 2, (a[1] + b[1]) / 2),
        )  # fmt: skip


def expected(m: Model, levels: list[int], origin: tuple[float, float]) -> dict[str, Any]:
    """Số liệu đối chiếu rút từ IFC gốc (mét, so với giao trục 1–A) cho unit test phần DXF."""

    def pt(p: Any) -> list[float]:
        return [round(float(p[0]) - origin[0], 4), round(float(p[1]) - origin[1], 4)]

    def rings(geom: Any) -> list[list[list[list[float]]]]:
        return [
            [[pt(c) for c in r.coords[:-1]] for r in (g.exterior, *g.interiors)]
            for g in polys(geom)
        ]

    storeys = []
    for i in levels:
        name, elev = m.storeys[i]
        nxt = m.storeys[i + 1][1] if i + 1 < len(m.storeys) else math.inf
        cut = elev + (ROOF_CUT_M if i == levels[-1] else CUT_M)
        openings = [o for o in m.openings if elev - TOL_M <= o.z0 < nxt - 0.5]
        walls = clean(
            [p for w in m.items["IfcWall"] if w.z0 < cut < w.z1
             and "Gạch ốp" not in (w.element.Name or "") for p in w.section(cut)]
        )  # fmt: skip
        storeys.append({
            "name": name,
            "elevation_m": round(elev, 4),
            "walls": rings(walls),
            "columns": rings(clean([p for c in m.items["IfcColumn"] if c.z0 < cut < c.z1
                                    for p in c.section(cut)])),
            "openings": [
                {"global_id": it.element.GlobalId, "kind": o.kind, "tag": o.tag,
                 "width_m": round(o.width, 4), "height_m": round(o.height, 4),
                 "sill_m": max(0.0, round(o.z0 - elev, 4)), "rect": [pt(c) for c in o.rect.exterior.coords[:-1]],
                 "opens_to": pt(o.world(o.width / 2, o.y1 + 0.3)),
                 "hinge": None if o.kind == "window" else "double" if o.double
                 else "right" if o.hinge_right else "left"}
                for it, o in zip([*m.items["IfcDoor"], *m.items["IfcWindow"]], m.openings, strict=True)
                if any(o is x for x in openings)
            ],
            "rooms": [
                {"global_id": s.element.GlobalId,
                 "name": (s.element.LongName or s.element.Name or "").upper(),
                 "area_m2": round(clean(s.footprint()).area, 4), "outline": rings(clean(s.footprint()))}
                for s in m.items["IfcSpace"] if elev - TOL_M <= s.z0 < cut
            ],
        })  # fmt: skip
    axes = {
        tag: round((a[0] - origin[0]) if abs(a[0] - b[0]) < 1e-6 else (a[1] - origin[1]), 4)
        for tag, a, b in m.axes
    }
    return {"origin_ifc_m": [round(v, 6) for v in origin], "axes": axes, "storeys": storeys}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ifc", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cache", type=Path, help="file lưới đã dựng (dùng lại khi sửa nét vẽ)")
    args = parser.parse_args()
    model = read_model(args.ifc, args.cache)
    args.out.mkdir(parents=True, exist_ok=True)
    # Tầng sân (cao độ âm) nằm chung bản vẽ tầng 1.
    levels = [i for i, (_, z) in enumerate(model.storeys) if z >= -1e-6]
    slug = {levels[0]: "tang_1", levels[-1]: "mai"}

    def draw(drawing: Drawing, i: int) -> Any:
        return drawing.plan(i, ground=i == levels[0], roof=i == levels[-1])

    def save(drawing: Drawing, name: str, bounds: Any) -> None:
        a, b = drawing.pt(bounds[:2]), drawing.pt(bounds[2:])
        height = max(b[1] - a[1], (b[0] - a[0]) / 1.6)
        drawing.doc.set_modelspace_vport(height, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        errors = drawing.doc.audit().errors
        if errors:
            raise SystemExit(f"{name}: DXF có lỗi {errors[:3]}")
        drawing.doc.saveas(args.out / name)
        print(name, dict(drawing.counts))

    for n, i in enumerate(levels):
        drawing = Drawing(model)
        bounds = draw(drawing, i)
        drawing.sheet(model.storeys[i][0], bounds)
        save(drawing, f"{n + 1:02d}_mat_bang_{slug.get(i, f'tang_{n + 1}')}.dxf", bounds)
    combined = Drawing(model)
    for n, i in enumerate(levels):
        combined.shift_mm = -20000.0 * n
        bounds = draw(combined, i)
        if n == 0:
            first = bounds
    low = (bounds[0], bounds[1] - 20 * (len(levels) - 1))
    combined.shift_mm = 0.0
    save(combined, "00_mat_bang_tong_hop.dxf", (*low, *first[2:]))
    (args.out / "expected.json").write_text(
        json.dumps(expected(model, levels, combined.origin), ensure_ascii=False), encoding="utf-8"
    )
    print("gốc bản vẽ (0,0) = IFC", [round(v, 6) for v in combined.origin], "m")


if __name__ == "__main__":
    main()
