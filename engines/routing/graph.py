"""Đồ thị đi tuyến trực giao (docs/architecture.md §12.3).

Engine thuần: nhận working model (kiến trúc + thiết bị + tủ + trục đứng) dưới dạng contract,
tham số playbook ``tham_so_thiet_ke`` và quy tắc ``quy_tac_tuyen_day``; trả ``RoutingGraph``
(networkx ``Graph``) có mọi cạnh song song một trục X/Y/Z. Không I/O.

Không hard-code giá trị kỹ thuật: khoảng hở trần ``KHOANG_HO_TRAN_M``, khoảng cách tới đáy sàn trên
``CACH_DAY_SAN_M``, bước lưới ``BUOC_LUOI_TUYEN_M``, khoảng cách tới tường ``CACH_TUONG_M``, khoảng
cách vật cản ``KHOANG_CACH_VAT_CAN_M`` và hệ số chi phí vùng/loại phòng lấy từ playbook.
``COORD_DECIMALS``/``GEOMETRY_TOL_M``/``AXIS_TOL``/``UNMODELED_GAP_M`` chỉ là dung sai mô hình hóa hình học.

M23 (§12.3): tường có không gian ở cả hai phía là tường trong, bất kể cờ ``IsExternal`` của IFC
(Revit hay xuất mọi tường là tường ngoài); phần sàn không có IfcSpace (hành lang, cầu thang) được suy
ra thành vùng đi tuyến; hai phòng chạm nhau không có tường (không gian mở) nối thẳng qua biên;
mặt phẳng đi ngang hạ xuống dưới đáy dầm (không thấp hơn trần) thay vì xuyên dầm.

M24 (§12.3): khoảng thông tầng (``CeilingZone.kind = "thong_tang"``) không có trần hay sàn để đỡ ống:
không cạnh nào băng qua, chỉ được đi ngang âm tường (``wall_horizontal``) sát tường quanh nó; phần đó
cũng không phải sàn của tầng trên. Hộp kỹ thuật có lỗ sàn không phải thông tầng: trục đứng đi trong nó.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

import networkx as nx
import shapely
from shapely.geometry import Polygon

from contracts.common import BBox3, ErrorCode, Issue, MissingData, Point3, Severity, canonical_hash
from contracts.panels import Panel
from contracts.placement import PlacedDevice
from contracts.playbook import DesignParameter
from contracts.project import ElementRef, Opening, Space, SpaceGeometry, Storey, WallFace
from contracts.routing import RiserCandidate
from engines.ceiling import through_voids
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter

CEILING_GAP = "KHOANG_HO_TRAN_M"
SLAB_GAP = "CACH_DAY_SAN_M"
GRID_STEP = "BUOC_LUOI_TUYEN_M"
WALL_OFFSET = "CACH_TUONG_M"
OBSTACLE_CLEARANCE = "KHOANG_CACH_VAT_CAN_M"
ROUTING_PARAMETERS = (CEILING_GAP, SLAB_GAP, GRID_STEP, WALL_OFFSET, OBSTACLE_CLEARANCE)
OBSTACLE_CLASSES = ("IfcBeam", "IfcColumn")
SPACE_RULE_PREFIX = "space:"
SHAFT_SPACE_TYPE = "hop_ky_thuat"

COORD_DECIMALS = 3  # khóa nút làm tròn 1 mm (dung sai mô hình hóa)
COORD_EPS_M = 10.0**-COORD_DECIMALS
GEOMETRY_TOL_M = 0.05  # dung sai mô hình hóa hình học (như placement_validate)
AXIS_TOL = 1e-3  # tường coi là song song trục khi lệch ≤ 0,1 % chiều dài
# bề rộng tối đa của khe giữa các phòng (hành lang/cầu thang không có IfcSpace) được lấp thành
# vùng đi tuyến suy ra — dung sai mô hình hóa kiến trúc, không phải thông số kỹ thuật điện
UNMODELED_GAP_M = 3.0
UNMODELED_MIN_WIDTH_M = 0.6  # khe hẹp hơn (dải tường, hộp gen mỏng) không thành vùng đi tuyến
DETOUR_TRIES = 8  # số đường lưới thử mỗi phía khi thiết bị phải đi vòng vật cản trong tường
GRAPH_ALGORITHM = "m24.2"  # đổi khi cách dựng đồ thị đổi → revision đồ thị đổi theo

Node = tuple[float, float, float]
Vec = tuple[float, float]


def _r(value: float) -> float:
    rounded = round(value, COORD_DECIMALS)
    return 0.0 if rounded == 0 else rounded


def _node(x: float, y: float, z: float) -> Node:
    return (_r(x), _r(y), _r(z))


def panel_node(panel: Panel) -> Node | None:
    """Nút của tủ trong đồ thị: tâm đỉnh tủ."""
    if panel.location is None:
        return None
    p = panel.location.position_m
    return _node(p.x, p.y, p.z + panel.envelope_m.height_m / 2)


# --- đầu vào ---------------------------------------------------------------------------------


@dataclass
class RoutingModel:
    """Working model đã ghim theo ``model_revision`` (kiến trúc + layer devices + layer panels)."""

    model_revision: str
    storeys: Sequence[Storey]
    spaces: Sequence[Space]
    geometries: Mapping[str, SpaceGeometry]
    openings: Mapping[str, Sequence[Opening]] = field(default_factory=dict)
    obstacles: Sequence[ElementRef] = ()  # dầm, cột (bbox thế giới)
    devices: Sequence[PlacedDevice] = ()
    panels: Sequence[Panel] = ()
    risers: Sequence[RiserCandidate] = ()
    layer_hashes: Mapping[str, str] = field(default_factory=dict)  # tên layer → hash nội dung
    # M36: đầu đoạn của các tuyến giữ lại; lưới có đường qua các điểm này nên tuyến cũ còn trên đồ thị
    kept_points: Sequence[Node] = ()


@dataclass(frozen=True)
class ZoneRule:
    """Một dòng ``quy_tac_tuyen_day``: ``vung`` là SegmentZone hoặc ``space:<loai_khong_gian>``."""

    zone: str
    allowed: bool
    cost: float | None


def parse_routing_rules(rows: Sequence[Mapping[str, Any]]) -> dict[str, ZoneRule]:
    rules: dict[str, ZoneRule] = {}
    for row in rows:
        zone = row.get("vung")
        if not isinstance(zone, str) or not zone:
            continue
        cost = row.get("he_so_chi_phi")
        rules[zone] = ZoneRule(
            zone=zone,
            allowed=bool(row.get("cho_phep")),
            cost=None if cost is None else float(cost),
        )
    return rules


# --- kết quả ---------------------------------------------------------------------------------


@dataclass
class VoidSpan:
    """Phần khoảng thông tầng mà tuyến không được đi qua: đã trừ dải sát tường."""

    space_id: str
    lo_z: float
    hi_z: float
    shape: Any  # shapely

    def crossed_m(self, a: Node, b: Node) -> float:
        """Chiều dài đoạn [a, b] nằm trong khoảng trống."""
        if a[2] == b[2]:
            if not self.lo_z < a[2] < self.hi_z:
                return 0.0
            line = shapely.LineString([a[:2], b[:2]])
            return float(shapely.length(shapely.intersection(self.shape, line)))
        if not self.shape.covers(shapely.Point(a[:2])):
            return 0.0
        lo, hi = sorted((a[2], b[2]))
        return max(min(hi, self.hi_z) - max(lo, self.lo_z), 0.0)


@dataclass
class RoutingGraph:
    revision: str  # routing_graph_revision (Sha256)
    base_revision: str  # routing_base_revision
    graph: nx.Graph
    z_route_m: dict[str, float]  # storey_id → cao độ mặt phẳng đi ngang
    issues: list[Issue]
    device_nodes: dict[str, Node]
    panel_nodes: dict[str, Node]
    riser_nodes: dict[str, dict[str, Node]]  # riser_id → storey_id → nút
    # hộp vật cản (dầm/cột/lỗ mở, đã cộng KHOANG_CACH_VAT_CAN_M) và zone bị cấm (cho_phep=false);
    # routing_validate dùng để bắt ROUTE_THROUGH_FORBIDDEN_ZONE.
    obstacles: list[tuple[Node, Node, str]] = field(default_factory=list)
    forbidden_zones: frozenset[str] = frozenset()
    # cạnh nối thiết bị sát cột/dầm được miễn đúng vật cản đó: (đầu, cuối, element_id);
    # routing_validate phải dùng cùng miễn trừ này.
    exempt_spans: list[tuple[Node, Node, str]] = field(default_factory=list)
    voids: list[VoidSpan] = field(default_factory=list)  # tuyến không được băng qua (M24)


class GraphCache:
    """Cache đồ thị trong bộ nhớ process theo ``routing_graph_revision`` (LRU)."""

    def __init__(self, max_entries: int = 8):
        self.max_entries = max_entries
        self._items: OrderedDict[str, RoutingGraph] = OrderedDict()

    def get(self, revision: str) -> RoutingGraph | None:
        item = self._items.get(revision)
        if item is not None:
            self._items.move_to_end(revision)
        return item

    def put(self, item: RoutingGraph) -> None:
        self._items[item.revision] = item
        self._items.move_to_end(item.revision)
        while len(self._items) > self.max_entries:
            self._items.popitem(last=False)

    def __len__(self) -> int:
        return len(self._items)


# --- tham số, revision -----------------------------------------------------------------------


def routing_parameters(parameters: Sequence[DesignParameter]) -> dict[str, float]:
    values: dict[str, float] = {}
    missing: list[MissingData] = []
    for code in ROUTING_PARAMETERS:
        value = num_parameter(parameters, code)
        if value is None:
            missing.append(missing_parameter(code, "Thiếu tham số dựng đồ thị đi tuyến"))
        elif value < 0 or (code == GRID_STEP and value <= 0):
            missing.append(missing_parameter(code, "Giá trị tham số đi tuyến không hợp lệ"))
        else:
            values[code] = value
    if missing:
        raise PlaybookBlocked(missing)
    return values


def _base_inputs(
    model_revision: str, values: Mapping[str, float], rules: Mapping[str, ZoneRule]
) -> dict[str, Any]:
    return {
        "algorithm": GRAPH_ALGORITHM,
        "model_revision": model_revision,
        "parameters": {code: float(values[code]) for code in sorted(values)},
        "routing_rules": [
            {"zone": r.zone, "allowed": r.allowed, "cost": r.cost}
            for r in sorted(rules.values(), key=lambda r: r.zone)
        ],
    }


def routing_base_revision(
    model_revision: str,
    parameters: Sequence[DesignParameter],
    routing_rules: Sequence[Mapping[str, Any]],
) -> str:
    """Phần đầu vào chung của mọi tuyến: kiến trúc và quy tắc đi tuyến, không gồm thiết bị, tủ, trục
    (M36: vào fingerprint từng tuyến thay cho ``routing_graph_revision``)."""
    return canonical_hash(
        _base_inputs(
            model_revision, routing_parameters(parameters), parse_routing_rules(routing_rules)
        )
    )


def routing_graph_revision(
    model: RoutingModel, values: Mapping[str, float], rules: Mapping[str, ZoneRule]
) -> str:
    """hash(model_revision, hash các layer đầu vào, tham số tuyến, trục đứng, đường lưới giữ lại)
    — §12.3 mục 9."""
    inputs = {
        **_base_inputs(model.model_revision, values, rules),
        "layers": dict(sorted(model.layer_hashes.items())),
        "risers": [
            r.model_dump(mode="json") for r in sorted(model.risers, key=lambda r: r.riser_id)
        ],
    }
    if model.kept_points:
        inputs["kept_points"] = [list(p) for p in sorted(set(model.kept_points))]
    return canonical_hash(inputs)


def build_routing_graph(
    model: RoutingModel,
    parameters: Sequence[DesignParameter],
    routing_rules: Sequence[Mapping[str, Any]],
    cache: GraphCache | None = None,
) -> RoutingGraph:
    """Dựng đồ thị §12.3. Thiếu tham số hoặc hệ số vùng → ``PlaybookBlocked``."""
    values = routing_parameters(parameters)
    rules = parse_routing_rules(routing_rules)
    model = infer_internal_walls(model)
    revision = routing_graph_revision(model, values, rules)
    if cache is not None:
        hit = cache.get(revision)
        if hit is not None:
            return hit
    result = _Builder(model, values, rules, revision).build()
    if cache is not None:
        cache.put(result)
    return result


# --- hình học --------------------------------------------------------------------------------


def _footprint(geometry: SpaceGeometry) -> Any:
    polygon = Polygon([(p.x, p.y) for p in geometry.footprint])
    return polygon if polygon.is_valid else polygon.buffer(0)


def _wall_line(wall: WallFace) -> Any:
    return shapely.LineString([(wall.start.x, wall.start.y), (wall.end.x, wall.end.y)])


def shaft_area(spaces: Sequence[Space], geometries: Mapping[str, SpaceGeometry]) -> Any:
    """Mặt bằng các hộp kỹ thuật: lỗ sàn ở đây để đi trục đứng, không phải thông tầng."""
    return shapely.union_all(
        [
            _footprint(geometries[s.space_id])
            for s in sorted(spaces, key=lambda s: s.space_id)
            if s.space_type == SHAFT_SPACE_TYPE and s.space_id in geometries
        ]
    )


def void_at(geometries: Mapping[str, SpaceGeometry], elevation_m: float, shafts: Any) -> Any:
    """Khoảng thông tầng của các phòng bên dưới xuyên qua sàn ở cao độ này (chỗ không có sàn),
    trừ hộp kỹ thuật (``shaft_area()``)."""
    voids = shapely.union_all(
        [
            shape
            for _sid, g in sorted(geometries.items())
            if g.floor_z_m < elevation_m - GEOMETRY_TOL_M
            for shape, bottom in through_voids(g)
            if bottom > elevation_m + GEOMETRY_TOL_M
        ]
    )
    return voids.difference(shafts)


@dataclass
class InferredArea:
    """Vùng sàn không có IfcSpace, suy ra từ các phòng quanh nó."""

    space: Space
    polygon: Any
    walls: list[WallFace]


def _covered(geometry: SpaceGeometry) -> bool:
    return geometry.ceiling_z_m is not None or geometry.slab_above_bottom_z_m is not None


def inferred_areas(
    geometries: Mapping[str, SpaceGeometry],
    storey: Storey,
    spaces: Sequence[Space],
    below: Sequence[Space],
    z: float,
) -> list[InferredArea]:
    """Vùng sàn không có IfcSpace (hành lang, cầu thang, phòng thiếu) của một tầng.

    Vùng = khe giữa các phòng có che phía trên rộng ≤ ``UNMODELED_GAP_M`` (đóng hình thái) ∪ phần
    bao lồi của các phòng nằm trên phòng của tầng dưới (có sàn); trừ mọi phòng và dải tường.
    Đồ thị đi tuyến và ứng viên trục đứng (M24) dùng chung.
    """
    rooms = [s for s in spaces if _covered(geometries[s.space_id])]
    if not rooms:
        return []
    footprints = {s.space_id: _footprint(geometries[s.space_id]) for s in spaces}
    union = shapely.union_all([footprints[s.space_id] for s in rooms])
    half = UNMODELED_GAP_M / 2
    hull = union.convex_hull
    area = union.buffer(half, join_style="mitre").buffer(-half, join_style="mitre")
    area = area.intersection(hull)
    floor_below = [
        _footprint(geometries[s.space_id]) for s in below if _covered(geometries[s.space_id])
    ]
    if floor_below:
        area = area.union(hull.intersection(shapely.union_all(floor_below)))
    shafts = shaft_area([*spaces, *below], geometries)
    area = area.difference(void_at(geometries, storey.elevation_m, shafts))  # M24: không có sàn
    walls = sorted(
        {w.wall_id: w for s in spaces for w in geometries[s.space_id].walls}.values(),
        key=lambda w: w.wall_id,
    )
    strip = max(
        max((w.thickness_m for w in walls), default=0.0) / 2 + GEOMETRY_TOL_M,
        UNMODELED_MIN_WIDTH_M / 2,
    )
    free = (
        area.difference(shapely.union_all(list(footprints.values())))
        .buffer(-strip, join_style="mitre")
        .buffer(strip, join_style="mitre")
    )
    pieces = [p for p in getattr(free, "geoms", [free]) if isinstance(p, Polygon) and p.area > 0]
    result: list[InferredArea] = []
    for piece in sorted(pieces, key=lambda p: (_r(p.bounds[0]), _r(p.bounds[1]))):
        ring = [[_r(x), _r(y)] for x, y in piece.exterior.coords]
        minx, miny, maxx, maxy = piece.bounds
        space = Space(
            space_id=canonical_hash({"unmodeled": storey.storey_id, "ring": ring})[:22],
            storey_id=storey.storey_id,
            name="Vùng không có phòng IFC",
            long_name=None,
            space_type=None,
            area_m2=round(piece.area, 3),
            bbox=BBox3(min=Point3(x=minx, y=miny, z=z), max=Point3(x=maxx, y=maxy, z=z)),
        )
        near = [
            w for w in walls if _wall_line(w).distance(piece) <= w.thickness_m / 2 + GEOMETRY_TOL_M
        ]
        result.append(InferredArea(space=space, polygon=piece, walls=near))
    return result


def _wall_axis(wall: WallFace) -> str | None:
    dx, dy = abs(wall.end.x - wall.start.x), abs(wall.end.y - wall.start.y)
    length = max(dx, dy)
    if length <= COORD_EPS_M:
        return None
    if dy <= AXIS_TOL * length:
        return "x"
    if dx <= AXIS_TOL * length:
        return "y"
    return None


def _wall_coord(wall: WallFace) -> float:
    """Tọa độ trục tường theo phương vuông góc với tường."""
    if _wall_axis(wall) == "x":
        return (wall.start.y + wall.end.y) / 2
    return (wall.start.x + wall.end.x) / 2


def _wall_span(wall: WallFace) -> tuple[float, float]:
    if _wall_axis(wall) == "x":
        return min(wall.start.x, wall.end.x), max(wall.start.x, wall.end.x)
    return min(wall.start.y, wall.end.y), max(wall.start.y, wall.end.y)


def _lines(geometry: Any) -> list[Any]:
    """Các đoạn thẳng (đã nối) của một hình học tuyến; bỏ điểm/đa giác."""
    if geometry.is_empty:
        return []
    merged = shapely.line_merge(geometry) if geometry.geom_type != "LineString" else geometry
    parts = getattr(merged, "geoms", [merged])
    result: list[Any] = []
    for part in parts:
        if part.geom_type == "LineString":
            coords = list(part.coords)
            result.extend(
                shapely.LineString([p, q]) for p, q in zip(coords, coords[1:], strict=False)
            )
        elif part.geom_type in ("MultiLineString", "GeometryCollection"):
            result.extend(_lines(part))
    return result


def infer_internal_walls(model: RoutingModel) -> RoutingModel:
    """Tường có không gian cùng tầng ở cả hai phía → ``is_external = False`` (M23).

    IFC xuất từ Revit hay đặt ``IsExternal = True`` cho mọi tường; hình học (phòng hai bên) đáng
    tin hơn cờ. Tường chỉ có phòng một phía giữ nguyên cờ.
    """
    storey_of = {s.space_id: s.storey_id for s in model.spaces}
    sides: dict[tuple[str | None, str], set[int]] = {}
    for space_id, geometry in sorted(model.geometries.items()):
        if len(geometry.footprint) < 3:
            continue
        point = _footprint(geometry).representative_point()
        for wall in geometry.walls:
            dx, dy = wall.end.x - wall.start.x, wall.end.y - wall.start.y
            cross = dx * (point.y - wall.start.y) - dy * (point.x - wall.start.x)
            if abs(cross) > COORD_EPS_M:
                sides.setdefault((storey_of.get(space_id), wall.wall_id), set()).add(
                    1 if cross > 0 else -1
                )
    internal = {wall_id for (_storey, wall_id), signs in sides.items() if len(signs) == 2}
    if not internal:
        return model
    geometries = {
        space_id: geometry.model_copy(
            update={
                "walls": [
                    w.model_copy(update={"is_external": False})
                    if w.wall_id in internal and w.is_external is not False
                    else w
                    for w in geometry.walls
                ]
            }
        )
        for space_id, geometry in model.geometries.items()
    }
    return replace(model, geometries=geometries)


def segment_hits_box(a: Node, b: Node, lo: Node, hi: Node) -> bool:
    """Đoạn song song trục [a, b] giao phần trong (mở) của hộp [lo, hi]."""
    for k in range(3):
        s0, s1 = (a[k], b[k]) if a[k] <= b[k] else (b[k], a[k])
        if s1 <= lo[k] or s0 >= hi[k]:
            return False
    return True


def axis_parallel(a: Node, b: Node) -> bool:
    return sum(1 for k in range(3) if a[k] != b[k]) == 1


@dataclass
class _Grid:
    space: Space
    storey_id: str
    z: float
    polygon: Any  # đa giác sàn (shapely)
    test: Any  # đa giác co vào CACH_TUONG_M (shapely, đã prepare)
    wall_ids: set[str]
    xs: set[float] = field(default_factory=set)
    ys: set[float] = field(default_factory=set)
    by_x: dict[float, list[float]] = field(default_factory=dict)
    by_y: dict[float, list[float]] = field(default_factory=dict)
    points: set[Vec] = field(default_factory=set)
    inferred: bool = False  # vùng không có IfcSpace (M23): nút/cạnh mang space_id None

    @property
    def node_space_id(self) -> str | None:
        return None if self.inferred else self.space.space_id


@dataclass
class _Crossing:
    wall: WallFace | None  # None: biên mở giữa hai vùng chạm nhau (không gian mở)
    storey_id: str
    a: str
    b: str
    along_x: bool  # tường song song trục X → cạnh xuyên chạy theo Y tại x = coord
    line: float  # tọa độ trục tường theo phương vuông góc
    coord: float
    hosts: list[str] | None = None  # tường kép: mọi tường cạnh xuyên qua


@dataclass
class _Edge:
    a: Node
    b: Node
    zone: str
    storey_id: str
    space_id: str | None
    space_types: tuple[str | None, ...]
    host_ids: list[str]
    kind: str
    exempt: tuple[str, ...] = ()  # vật cản đỡ chính thiết bị (thiết bị gắn trên mặt cột/dầm)


class _Builder:
    def __init__(
        self,
        model: RoutingModel,
        values: Mapping[str, float],
        rules: Mapping[str, ZoneRule],
        revision: str,
    ):
        self.model = model
        self.values = values
        self.rules = rules
        self.revision = revision
        self.issues: list[Issue] = []
        self.nodes: dict[Node, dict[str, Any]] = {}
        self.edges: dict[tuple[Node, Node], _Edge] = {}
        self.grids: dict[str, _Grid] = {}
        self.z_route: dict[str, float] = {}
        self.device_nodes: dict[str, Node] = {}
        self.panel_nodes: dict[str, Node] = {}
        self.riser_nodes: dict[str, dict[str, Node]] = {}
        self.extra_walls: dict[str, list[WallFace]] = {}  # tường quanh vùng suy ra
        self._obstacle_boxes: list[tuple[Node, Node, str]] | None = None
        self._void_spans: list[VoidSpan] | None = None
        self.open_sides: Any = shapely.Polygon()  # thông tầng tại sàn của tầng đang dựng lưới
        self._void_walls: list[tuple[Any, float, float, WallFace, Any]] = []

    # --- tiện ích ---------------------------------------------------------------------

    def _issue(self, code: ErrorCode, severity: Severity, message: str, **kw: Any) -> None:
        self.issues.append(Issue(code=code.value, severity=severity, message=message, **kw))

    def _allowed(self, zone: str) -> bool:
        rule = self.rules.get(zone)
        return rule is None or rule.allowed

    def _add_node(self, node: Node, kind: str, storey_id: str, space_id: str | None) -> None:
        self.nodes.setdefault(node, {"kind": kind, "storey_id": storey_id, "space_id": space_id})

    def _add_edge(
        self, a: Node, b: Node, zone: str, owner: _Grid | str, kind: str, **kw: Any
    ) -> None:
        if a == b or not self._allowed(zone):
            return
        if not axis_parallel(a, b):
            raise ValueError(f"Cạnh không song song trục: {a} → {b}")
        if isinstance(owner, _Grid):
            storey_id = owner.storey_id
            space_id: str | None = owner.node_space_id
            types: tuple[str | None, ...] = (owner.space.space_type,)
        else:
            storey_id, space_id, types = owner, None, ()
        key = (a, b) if a <= b else (b, a)
        self.edges.setdefault(
            key,
            _Edge(
                a=key[0],
                b=key[1],
                zone=zone,
                storey_id=storey_id,
                space_id=kw.get("space_id", space_id),
                space_types=kw.get("space_types", types),
                host_ids=list(kw.get("host_ids", [])),
                kind=kind,
                exempt=tuple(kw.get("exempt", ())),
            ),
        )

    # --- 1. mặt phẳng đi ngang -------------------------------------------------------

    def _route_plane(self, storey: Storey, spaces: Sequence[Space]) -> float | None:
        z = self._plane_above(storey, spaces)
        if z is None:
            return None
        raw = [
            g.ceiling_z_m
            for s in spaces
            if (g := self.model.geometries[s.space_id]).ceiling_z_m is not None
        ]
        return self._under_beams(storey, z, max(raw) if raw else storey.elevation_m)

    def _under_beams(self, storey: Storey, z: float, floor: float) -> float:
        """Mặt phẳng nằm trong chiều cao dầm → hạ xuống dưới đáy dầm (cách ``KHOANG_CACH_VAT_CAN_M``),
        không thấp hơn trần cao nhất của tầng; không hạ được thì giữ nguyên (dầm chặn, cảnh báo)."""
        clearance = self.values[OBSTACLE_CLEARANCE]
        beams = [
            o.bbox for o in self.model.obstacles if o.ifc_class == "IfcBeam" and o.bbox is not None
        ]
        start = current = _r(z)
        while True:
            hits = [
                b.min.z
                for b in beams
                if _r(b.min.z - clearance) < current < _r(b.max.z + clearance)
            ]
            if not hits:
                break
            lowered = _r(min(hits) - clearance)
            if lowered < _r(floor):
                self._issue(
                    ErrorCode.GEOMETRY_MISSING,
                    Severity.WARNING,
                    f"Tầng '{storey.name}': mặt phẳng đi tuyến {start:.2f} m nằm trong chiều cao dầm "
                    "mà khoảng giữa trần và đáy dầm không đủ; dầm chặn tuyến.",
                    entity_type="storey",
                    entity_id=storey.storey_id,
                    data={"field": "z_route_m", "z_m": start},
                )
                return start
            current = lowered
        if current != start:
            self._issue(
                ErrorCode.GEOMETRY_MISSING,
                Severity.INFO,
                f"Tầng '{storey.name}': hạ mặt phẳng đi tuyến từ {start:.2f} m xuống {current:.2f} m "
                "để đi dưới đáy dầm (không xuyên dầm).",
                entity_type="storey",
                entity_id=storey.storey_id,
                data={"field": "z_route_m", "from_m": start, "to_m": current},
            )
        return current

    def _plane_above(self, storey: Storey, spaces: Sequence[Space]) -> float | None:
        ceiling_gap, slab_gap = self.values[CEILING_GAP], self.values[SLAB_GAP]
        ceilings: list[float] = []
        limits: list[float] = []
        for space in spaces:
            geometry = self.model.geometries[space.space_id]
            if geometry.slab_above_bottom_z_m is not None:
                limits.append(geometry.slab_above_bottom_z_m - slab_gap)
            if geometry.ceiling_z_m is not None:
                ceilings.append(geometry.ceiling_z_m + ceiling_gap)
                continue
            self._issue(
                ErrorCode.GEOMETRY_MISSING,
                Severity.WARNING,
                f"Phòng '{space.name}' không có trần: tuyến đi ngang dưới sàn trên (dự phòng).",
                entity_type="space",
                entity_id=space.space_id,
                data={"field": "ceiling_z_m", "fallback": "slab_above_bottom_z_m"},
            )
        if ceilings:  # một mặt phẳng mỗi tầng: phía trên mọi trần của tầng
            return max(ceilings)
        if limits:
            return min(limits)
        if storey.height_m is not None:
            return storey.elevation_m + storey.height_m - slab_gap
        self._issue(
            ErrorCode.GEOMETRY_MISSING,
            Severity.WARNING,
            f"Tầng '{storey.name}' không xác định được mặt phẳng đi tuyến (thiếu trần và sàn trên).",
            entity_type="storey",
            entity_id=storey.storey_id,
            data={"field": "z_route_m"},
        )
        return None

    # --- dựng -----------------------------------------------------------------------

    def build(self) -> RoutingGraph:
        storeys = sorted(self.model.storeys, key=lambda s: (s.elevation_m, s.storey_id))
        by_storey: dict[str, list[Space]] = {}
        for space in sorted(self.model.spaces, key=lambda s: s.space_id):
            if space.space_id not in self.model.geometries:
                self._issue(
                    ErrorCode.GEOMETRY_MISSING,
                    Severity.WARNING,
                    f"Phòng '{space.name}' không có hình học: bỏ khỏi đồ thị đi tuyến.",
                    entity_type="space",
                    entity_id=space.space_id,
                )
                continue
            if space.space_type is not None and not self._allowed(
                SPACE_RULE_PREFIX + space.space_type
            ):
                continue  # loại phòng cấm đi tuyến (playbook)
            by_storey.setdefault(space.storey_id, []).append(space)

        below: list[Space] = []
        for storey in storeys:
            spaces = by_storey.get(storey.storey_id, [])
            if not spaces:
                below = []
                continue
            z = self._route_plane(storey, spaces)
            if z is None:
                below = spaces
                continue
            self.z_route[storey.storey_id] = _r(z)
            shafts = shaft_area([*spaces, *below], self.model.geometries)
            # nới để dính vào mép phòng (sai số hình học vài mm); có tường ngăn thì vẫn cách xa
            self.open_sides = void_at(self.model.geometries, storey.elevation_m, shafts).buffer(
                2 * COORD_EPS_M, join_style="mitre"
            )
            for space in spaces:
                grid = self._grid(space, storey.storey_id, self.z_route[storey.storey_id])
                if grid is not None:
                    self.grids[space.space_id] = grid
            self._add_unmodeled(storey, spaces, below, self.z_route[storey.storey_id])
            below = spaces

        crossings = self._crossings() + self._double_crossings() + self._open_crossings()
        steps = self._register_points()
        for grid in self.grids.values():
            self._fill_grid(grid)
        for crossing in crossings:
            self._connect_crossing(crossing)
        for step in steps:
            step()
        self._connect_risers()
        return self._finish()

    # --- 2. lưới trong phòng ---------------------------------------------------------

    def _add_unmodeled(
        self, storey: Storey, spaces: Sequence[Space], below: Sequence[Space], z: float
    ) -> None:
        """Vùng ``inferred_areas()`` → lưới đi tuyến suy ra."""
        for area in inferred_areas(self.model.geometries, storey, spaces, below, z):
            space = area.space
            grid = self._grid(space, storey.storey_id, z, polygon=area.polygon, walls=area.walls)
            if grid is None:
                continue
            grid.inferred = True
            self.grids[space.space_id] = grid
            self.extra_walls[space.space_id] = area.walls
            minx, miny, maxx, maxy = area.polygon.bounds
            self._issue(
                ErrorCode.GEOMETRY_MISSING,
                Severity.INFO,
                f"Tầng '{storey.name}': vùng {area.polygon.area:.1f} m² không có IfcSpace (hành "
                "lang/cầu thang?) được suy ra để đi tuyến.",
                entity_type="storey",
                entity_id=storey.storey_id,
                data={"bbox_xy": [_r(minx), _r(miny), _r(maxx), _r(maxy)]},
            )

    def _walls(self, space_id: str) -> Sequence[WallFace]:
        if space_id in self.extra_walls:
            return self.extra_walls[space_id]
        return self.model.geometries[space_id].walls

    def _grid(
        self,
        space: Space,
        storey_id: str,
        z: float,
        polygon: Any = None,
        walls: Sequence[WallFace] | None = None,
    ) -> _Grid | None:
        if polygon is None:
            geometry = self.model.geometries[space.space_id]
            polygon = _footprint(geometry)
            walls = geometry.walls
        offset = self.values[WALL_OFFSET]
        # chỉ cách mép có tường: mép giáp thông tầng để hở, nên lối hẹp ven thông tầng vẫn đi được
        solid = polygon.union(self.open_sides) if polygon.intersects(self.open_sides) else polygon
        test = solid.buffer(-offset + COORD_EPS_M, join_style="mitre")
        inner = solid.buffer(-offset, join_style="mitre")
        if solid is not polygon:
            test, inner = test.intersection(polygon), inner.intersection(polygon)
        if test.is_empty or inner.is_empty:
            self._issue(
                ErrorCode.GEOMETRY_MISSING,
                Severity.INFO,
                f"Phòng '{space.name}' quá hẹp để đặt lưới đi tuyến.",
                entity_type="space",
                entity_id=space.space_id,
            )
            return None
        shapely.prepare(test)
        grid = _Grid(
            space=space,
            storey_id=storey_id,
            z=z,
            polygon=polygon,
            test=test,
            wall_ids={w.wall_id for w in walls or ()},
        )
        step = self.values[GRID_STEP]
        minx, miny, maxx, maxy = inner.bounds
        for lo, hi, target in ((minx, maxx, grid.xs), (miny, maxy, grid.ys)):
            count = int((hi - lo) / step)
            target.update(_r(lo + i * step) for i in range(count + 1))
            target.add(_r(hi))
        # nút dọc mặt tường: đường lưới qua mọi đỉnh của đa giác đã co (đi sát tường)
        for x, y in shapely.get_coordinates(inner):
            grid.xs.add(_r(float(x)))
            grid.ys.add(_r(float(y)))
        return grid

    def _fill_grid(self, grid: _Grid) -> None:
        xs, ys = sorted(grid.xs), sorted(grid.ys)
        candidates = [(x, y) for x in xs for y in ys]
        inside = shapely.covers(grid.test, shapely.points(candidates))
        for (x, y), ok in zip(candidates, inside, strict=True):
            if ok:
                grid.points.add((x, y))
                grid.by_x.setdefault(x, []).append(y)
                grid.by_y.setdefault(y, []).append(x)
                self._add_node((x, y, grid.z), "grid", grid.storey_id, grid.node_space_id)
        for line in grid.by_y.values():
            line.sort()
        pairs: list[tuple[Vec, Vec]] = []
        for x, ys_line in grid.by_x.items():
            pairs.extend(((x, y0), (x, y1)) for y0, y1 in zip(ys_line, ys_line[1:], strict=False))
        for y, xs_line in grid.by_y.items():
            pairs.extend(((x0, y), (x1, y)) for x0, x1 in zip(xs_line, xs_line[1:], strict=False))
        if not pairs:
            return
        covered = shapely.covers(grid.test, shapely.linestrings([list(p) for p in pairs]))
        for (p, q), ok in zip(pairs, covered, strict=True):
            if ok:
                self._add_edge((*p, grid.z), (*q, grid.z), "ceiling", grid, "grid")

    def _attach(self, grid: _Grid, point: Node, zone: str, kind: str) -> bool:
        """Nối ``point`` (trên mặt phẳng z của lưới) vào nút lưới gần nhất cùng x hoặc cùng y."""
        x, y = point[0], point[1]
        if (x, y) in grid.points:
            return True
        options: list[tuple[float, Node]] = []
        voids = self._voids()
        for gy in grid.by_x.get(x, []):
            options.append((abs(gy - y), (x, gy, grid.z)))
        for gx in grid.by_y.get(y, []):
            options.append((abs(gx - x), (gx, y, grid.z)))
        options = [
            o for o in options if not any(v.crossed_m(point, o[1]) > COORD_EPS_M for v in voids)
        ]
        if not options:
            return False
        _distance, target = min(options)
        self._add_edge(point, target, zone, grid, kind)
        return True

    def _space_at(self, storey_id: str, x: float, y: float) -> _Grid | None:
        point = shapely.Point(x, y)
        for _space_id, grid in sorted(self.grids.items()):
            if grid.storey_id == storey_id and grid.polygon.buffer(GEOMETRY_TOL_M).covers(point):
                return grid
        return None

    # --- 3. xuyên tường giữa phòng ---------------------------------------------------

    def _crossings(self) -> list[_Crossing]:
        shared: dict[tuple[str, str], list[tuple[str, WallFace]]] = {}
        for space_id, grid in sorted(self.grids.items()):
            for wall in self._walls(space_id):
                shared.setdefault((grid.storey_id, wall.wall_id), []).append((space_id, wall))
        doors: dict[str, list[Opening]] = {}
        for space_id in sorted(self.grids):
            for opening in self.model.openings.get(space_id, ()):
                if opening.kind == "door" and opening.host_wall_id:
                    doors.setdefault(opening.host_wall_id, []).append(opening)
        offset = self.values[WALL_OFFSET]
        result: list[_Crossing] = []
        for (storey_id, wall_id), entries in sorted(shared.items()):
            wall = entries[0][1]
            if len(entries) < 2:
                continue  # tường chỉ có một không gian: không xuyên ra ngoài
            # M23: không xét cờ IsExternal — cạnh chỉ nối hai lưới nằm hai phía tường (_connect_crossing)
            dx, dy = wall.end.x - wall.start.x, wall.end.y - wall.start.y
            length = (dx * dx + dy * dy) ** 0.5
            if length == 0:
                continue
            if abs(dy) <= AXIS_TOL * length:
                along_x, line = True, (wall.start.y + wall.end.y) / 2
                span = (min(wall.start.x, wall.end.x), max(wall.start.x, wall.end.x))
            elif abs(dx) <= AXIS_TOL * length:
                along_x, line = False, (wall.start.x + wall.end.x) / 2
                span = (min(wall.start.y, wall.end.y), max(wall.start.y, wall.end.y))
            else:
                self._issue(
                    ErrorCode.GEOMETRY_MISSING,
                    Severity.INFO,
                    "Tường xiên: không tạo cạnh xuyên tường trực giao.",
                    entity_type="wall",
                    entity_id=wall_id,
                )
                continue
            door_coords = sorted(
                {
                    _r(
                        (d.bbox.min.x + d.bbox.max.x) / 2
                        if along_x
                        else (d.bbox.min.y + d.bbox.max.y) / 2
                    )
                    for d in doors.get(wall_id, [])
                }
            )
            for i, (a, _wall_a) in enumerate(entries):
                for b, _wall_b in entries[i + 1 :]:
                    lo, hi = span
                    for space_id in (a, b):
                        bounds = self.grids[space_id].polygon.bounds
                        lo = max(lo, bounds[0] if along_x else bounds[1])
                        hi = min(hi, bounds[2] if along_x else bounds[3])
                    lo, hi = lo + offset, hi - offset
                    if hi < lo:
                        continue
                    coords = [c for c in door_coords if lo <= c <= hi]
                    # ưu tiên xuyên phía trên cửa đi; tường không có cửa → giữa đoạn tường chung
                    for coord in coords or [_r((lo + hi) / 2)]:
                        result.append(_Crossing(wall, storey_id, a, b, along_x, line, coord))
        for crossing in result:
            for space_id in (crossing.a, crossing.b):
                grid = self.grids[space_id]
                (grid.xs if crossing.along_x else grid.ys).add(crossing.coord)
        return result

    def _double_crossings(self) -> list[_Crossing]:
        """Tường kép (M23): hai tường song song sát nhau, mỗi tường thuộc phòng một phía (thường gặp
        khi Revit dựng tường riêng cho từng phòng, hoặc tường nhà ghép tường bể/sân) → xuyên qua cả hai."""
        offset = self.values[WALL_OFFSET]
        faces: dict[tuple[str, str], tuple[WallFace, set[str]]] = {}
        for space_id, grid in sorted(self.grids.items()):
            for wall in self._walls(space_id):
                faces.setdefault((grid.storey_id, wall.wall_id), (wall, set()))[1].add(space_id)
        items = sorted(faces.items(), key=lambda kv: kv[0])
        result: list[_Crossing] = []
        for i, ((storey_id, id1), (w1, s1)) in enumerate(items):
            axis1 = _wall_axis(w1)
            if axis1 is None:
                continue
            along_x = axis1 == "x"
            for (storey_2, id2), (w2, s2) in items[i + 1 :]:
                if storey_2 != storey_id or s1 & s2 or _wall_axis(w2) != axis1:
                    continue
                l1, l2 = _wall_coord(w1), _wall_coord(w2)
                if abs(l1 - l2) > (w1.thickness_m + w2.thickness_m) / 2 + GEOMETRY_TOL_M:
                    continue
                (a1, b1), (a2, b2) = _wall_span(w1), _wall_span(w2)
                lo, hi = max(a1, a2), min(b1, b2)
                if hi - lo <= 2 * offset:
                    continue
                line = (l1 + l2) / 2
                thickness = abs(l1 - l2) + (w1.thickness_m + w2.thickness_m) / 2
                start = (
                    Point3(x=lo, y=line, z=w1.start.z)
                    if along_x
                    else Point3(x=line, y=lo, z=w1.start.z)
                )
                end = (
                    Point3(x=hi, y=line, z=w1.start.z)
                    if along_x
                    else Point3(x=line, y=hi, z=w1.start.z)
                )
                merged = WallFace.model_construct(
                    wall_id=id1,
                    start=start,
                    end=end,
                    thickness_m=thickness,
                    height_m=max(w1.height_m, w2.height_m),
                    is_external=None,
                    openings=[],
                )
                for a in sorted(s1):
                    for b in sorted(s2):
                        span_lo, span_hi = lo, hi
                        for space_id in (a, b):
                            bounds = self.grids[space_id].polygon.bounds
                            span_lo = max(span_lo, bounds[0] if along_x else bounds[1])
                            span_hi = min(span_hi, bounds[2] if along_x else bounds[3])
                        span_lo, span_hi = span_lo + offset, span_hi - offset
                        if span_hi < span_lo:
                            continue
                        coord = _r((span_lo + span_hi) / 2)
                        result.append(
                            _Crossing(merged, storey_id, a, b, along_x, line, coord, [id1, id2])
                        )
        for crossing in result:
            for space_id in (crossing.a, crossing.b):
                grid = self.grids[space_id]
                (grid.xs if crossing.along_x else grid.ys).add(crossing.coord)
        return result

    def _open_crossings(self) -> list[_Crossing]:
        """Hai vùng cùng tầng chạm nhau mà biên chung không có tường (không gian mở) → cạnh nối thẳng."""
        offset = self.values[WALL_OFFSET]
        ids = sorted(self.grids)
        result: list[_Crossing] = []
        for i, a in enumerate(ids):
            grid_a = self.grids[a]
            for b in ids[i + 1 :]:
                grid_b = self.grids[b]
                if grid_a.storey_id != grid_b.storey_id:
                    continue
                if grid_a.polygon.distance(grid_b.polygon) > GEOMETRY_TOL_M:
                    continue
                shared = grid_a.polygon.boundary.intersection(
                    grid_b.polygon.buffer(GEOMETRY_TOL_M, join_style="mitre")
                )
                blockers = [
                    _wall_line(w).buffer(w.thickness_m / 2 + GEOMETRY_TOL_M, cap_style="flat")
                    for w in {
                        **{w.wall_id: w for w in self._walls(a)},
                        **{w.wall_id: w for w in self._walls(b)},
                    }.values()
                ]
                if blockers:
                    shared = shared.difference(shapely.union_all(blockers))
                for line in _lines(shared):
                    (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
                    if abs(y1 - y0) <= GEOMETRY_TOL_M / 5:
                        along_x, at, span = True, (y0 + y1) / 2, (min(x0, x1), max(x0, x1))
                    elif abs(x1 - x0) <= GEOMETRY_TOL_M / 5:
                        along_x, at, span = False, (x0 + x1) / 2, (min(y0, y1), max(y0, y1))
                    else:
                        continue
                    lo, hi = span[0] + offset, span[1] - offset
                    if hi < lo:
                        continue
                    coord = _r((lo + hi) / 2)
                    result.append(_Crossing(None, grid_a.storey_id, a, b, along_x, at, coord))
        for crossing in result:
            for space_id in (crossing.a, crossing.b):
                grid = self.grids[space_id]
                (grid.xs if crossing.along_x else grid.ys).add(crossing.coord)
        return result

    def _connect_crossing(self, crossing: _Crossing) -> None:
        ends: list[tuple[_Grid, float]] = []
        for space_id in (crossing.a, crossing.b):
            grid = self.grids[space_id]
            line = (grid.by_x if crossing.along_x else grid.by_y).get(crossing.coord, [])
            if not line:
                return
            ends.append((grid, min(line, key=lambda v: (abs(v - crossing.line), v))))
        (grid_a, va), (grid_b, vb) = ends
        if (va - crossing.line) * (vb - crossing.line) >= 0:
            return
        thickness = crossing.wall.thickness_m if crossing.wall is not None else 0.0
        reach = thickness + 2 * self.values[WALL_OFFSET] + 2 * GEOMETRY_TOL_M
        if abs(va - vb) > reach:
            return
        z = grid_a.z
        if crossing.along_x:
            a, b = (crossing.coord, va, z), (crossing.coord, vb, z)
        else:
            a, b = (va, crossing.coord, z), (vb, crossing.coord, z)
        self._add_edge(
            a,
            b,
            "ceiling",
            crossing.storey_id,
            "wall_crossing" if crossing.wall is not None else "open_boundary",
            space_types=(grid_a.space.space_type, grid_b.space.space_type),
            host_ids=crossing.hosts
            or ([crossing.wall.wall_id] if crossing.wall is not None else []),
        )

    # --- 5, 6. thiết bị và tủ --------------------------------------------------------

    def _register_points(self) -> list[Callable[[], None]]:
        """Đưa tọa độ thiết bị/tủ/trục vào đường lưới; trả các bước nối chạy sau khi có lưới."""
        steps: list[Callable[[], None]] = []
        self._register_kept()
        for device in sorted(self.model.devices, key=lambda d: d.device_id):
            grid = self.grids.get(device.space_id)
            if grid is None:
                self._unreachable("device", device.device_id, "phòng không thuộc đồ thị")
                continue
            grid.xs.add(_r(device.position_m.x))
            grid.ys.add(_r(device.position_m.y))
            steps.append(partial(self._connect_device, device, grid))
        for panel in sorted(self.model.panels, key=lambda p: p.panel_id):
            location = panel.location
            grid = self.grids.get(location.space_id) if location is not None else None
            if grid is None and location is not None:  # tủ ở hành lang không có IfcSpace
                # tâm mặt trước tủ: tủ lắp âm có mặt sau nằm trong tường, ngoài vùng hành lang
                yaw, depth = math.radians(location.orientation.yaw_deg), panel.envelope_m.depth_m
                grid = self._space_at(
                    panel.storey_id,
                    location.position_m.x + depth * math.cos(yaw),
                    location.position_m.y + depth * math.sin(yaw),
                )
            if location is None or grid is None:
                self._unreachable("panel", panel.panel_id, "tủ chưa có vị trí trong đồ thị")
                continue
            grid.xs.add(_r(location.position_m.x))
            grid.ys.add(_r(location.position_m.y))
            steps.append(partial(self._connect_panel, panel, grid))
        for riser in sorted(self.model.risers, key=lambda r: r.riser_id):
            point = riser.axis_point_m
            for storey_id in riser.storey_ids:
                grid = self._riser_grid(riser, storey_id)
                if grid is None:
                    continue
                grid.xs.add(_r(point.x))
                grid.ys.add(_r(point.y))
                self.riser_nodes.setdefault(riser.riser_id, {})[storey_id] = _node(
                    point.x, point.y, grid.z
                )
        return steps

    def _register_kept(self) -> None:
        """M36: đường lưới qua các điểm của tuyến giữ lại, chỉ trong phòng có điểm đó."""
        reach = self.values[WALL_OFFSET] + GEOMETRY_TOL_M
        by_z: dict[float, list[Vec]] = {}
        for x, y, z in sorted(set(self.model.kept_points)):
            by_z.setdefault(z, []).append((x, y))
        for _space_id, grid in sorted(self.grids.items()):
            points = by_z.get(grid.z)
            if not points:
                continue
            near = shapely.dwithin(grid.polygon, shapely.points(points), reach)
            for (x, y), ok in zip(points, near, strict=True):
                if ok:
                    grid.xs.add(x)
                    grid.ys.add(y)

    def _riser_grid(self, riser: RiserCandidate, storey_id: str) -> _Grid | None:
        own = self.grids.get(riser.space_id) if riser.space_id else None
        if own is not None and own.storey_id == storey_id:
            return own
        return self._space_at(storey_id, riser.axis_point_m.x, riser.axis_point_m.y)

    def _unreachable(self, entity_type: str, entity_id: str, reason: str) -> None:
        self._issue(
            ErrorCode.NO_ROUTE,
            Severity.WARNING,
            f"Không nối được {entity_type} vào đồ thị đi tuyến: {reason}.",
            entity_type=entity_type,
            entity_id=entity_id,
        )

    def _connect_device(self, device: PlacedDevice, grid: _Grid) -> None:
        p = device.position_m
        node, top = _node(p.x, p.y, p.z), _node(p.x, p.y, grid.z)
        self._add_node(node, "device", grid.storey_id, grid.node_space_id)
        self.nodes[node]["device_id"] = device.device_id
        self.device_nodes[device.device_id] = node
        self._add_node(top, "device_top", grid.storey_id, grid.node_space_id)
        # thiết bị trên tường: đi đứng âm tường host; thiết bị trần/sàn: nối thẳng tại z_route
        zone = "wall_chase" if device.host_id in grid.wall_ids else "device_entry"
        # vật cản chứa chính thiết bị (gắn trên mặt cột/dầm) là kết cấu đỡ, không chặn đoạn của nó
        exempt = self._containing(node)
        self._add_edge(
            node, top, zone, grid, "device_drop", host_ids=[device.host_id], exempt=exempt
        )
        attached = self._attach(grid, top, "device_entry", "device_stub")
        if zone == "wall_chase" and self._segment_blocked(node, top):
            attached = self._detour(device, grid, node, exempt) or attached
        if not attached:
            self._unreachable("device", device.device_id, "không có nút lưới cùng trục")

    def _boxes(self) -> list[tuple[Node, Node, str]]:
        if self._obstacle_boxes is None:
            self._obstacle_boxes = self._obstacles()
        return self._obstacle_boxes

    def _containing(self, node: Node) -> tuple[str, ...]:
        return tuple(oid for lo, hi, oid in self._boxes() if segment_hits_box(node, node, lo, hi))

    def _segment_blocked(self, a: Node, b: Node, exempt: Sequence[str] = ()) -> bool:
        return any(
            segment_hits_box(a, b, lo, hi) for lo, hi, oid in self._boxes() if oid not in exempt
        )

    def _detour(
        self, device: PlacedDevice, grid: _Grid, node: Node, exempt: Sequence[str] = ()
    ) -> bool:
        """Đường đi đứng bị cửa sổ/cột/dầm chặn → đi ngang âm tường host tới đường lưới gần nhất
        (mỗi phía) mà đoạn ngang và đoạn đứng lên mặt phẳng đều thông, rồi mới lên (M23)."""
        wall = next(
            (w for w in self._walls(grid.space.space_id) if w.wall_id == device.host_id), None
        )
        if wall is None:
            return False
        along_x = abs(wall.end.y - wall.start.y) <= AXIS_TOL * max(
            abs(wall.end.x - wall.start.x), COORD_EPS_M
        )
        lo, hi = (
            sorted((wall.start.x, wall.end.x)) if along_x else sorted((wall.start.y, wall.end.y))
        )
        here = node[0] if along_x else node[1]
        # đường lưới của mọi vùng cùng tầng có tường host (phòng hai phía tường, vùng mở liền kề)
        owners = [grid] + [
            g
            for _sid, g in sorted(self.grids.items())
            if g is not grid and g.storey_id == grid.storey_id and device.host_id in g.wall_ids
        ]
        found = False
        kept = set(self.model.kept_points)  # M36: tuyến giữ lại phải đi vòng đúng chỗ cũ
        for side in (-1.0, 1.0):
            coords = sorted(
                {
                    (c, i)
                    for i, owner in enumerate(owners)
                    for c in (owner.by_x if along_x else owner.by_y)
                    if (c - here) * side > COORD_EPS_M and lo <= c <= hi
                },
                key=lambda ci: (
                    (_node(ci[0], node[1], node[2]) if along_x else _node(node[0], ci[0], node[2]))
                    not in kept,
                    abs(ci[0] - here),
                    ci[1],
                ),
            )
            for c, i in coords[: DETOUR_TRIES * len(owners)]:
                target = owners[i]
                side_node = _node(c, node[1], node[2]) if along_x else _node(node[0], c, node[2])
                side_top = _node(side_node[0], side_node[1], grid.z)
                # đoạn ngang rời khỏi vật cản đỡ thiết bị (miễn); đoạn đứng phải thông hoàn toàn
                if self._segment_blocked(node, side_node, exempt) or self._segment_blocked(
                    side_node, side_top
                ):
                    continue
                self._add_node(side_node, "device_detour", grid.storey_id, grid.node_space_id)
                self._add_node(side_top, "device_top", grid.storey_id, grid.node_space_id)
                host = [device.host_id] if device.host_id else []
                self._add_edge(
                    node,
                    side_node,
                    "wall_chase",
                    grid,
                    "device_detour",
                    host_ids=host,
                    exempt=exempt,
                )
                self._add_edge(
                    side_node, side_top, "wall_chase", grid, "device_drop", host_ids=host
                )
                found = self._attach(target, side_top, "device_entry", "device_stub") or found
                break
        return found

    def _connect_panel(self, panel: Panel, grid: _Grid) -> None:
        location = panel.location
        assert location is not None
        p = location.position_m
        node = panel_node(panel)
        assert node is not None
        top = _node(p.x, p.y, grid.z)
        self._add_node(node, "panel", grid.storey_id, grid.node_space_id)
        self.nodes[node]["panel_id"] = panel.panel_id
        self.panel_nodes[panel.panel_id] = node
        self._add_node(top, "panel_top", grid.storey_id, grid.node_space_id)
        self._add_edge(node, top, "panel_entry", grid, "panel_riser", host_ids=[location.host_id])
        if not self._attach(grid, top, "panel_entry", "panel_stub"):
            self._unreachable("panel", panel.panel_id, "không có nút lưới cùng trục")

    # --- 7. trục đứng ----------------------------------------------------------------

    def _connect_risers(self) -> None:
        elevation = {s.storey_id: (s.elevation_m, s.storey_id) for s in self.model.storeys}
        for riser in sorted(self.model.risers, key=lambda r: r.riser_id):
            nodes = self.riser_nodes.get(riser.riser_id, {})
            ordered = sorted(nodes, key=lambda s: elevation.get(s, (0.0, s)))
            for storey_id in ordered:
                node = nodes[storey_id]
                grid = self._riser_grid(riser, storey_id)
                assert grid is not None
                self._add_node(node, "riser", storey_id, grid.node_space_id)
                self.nodes[node].setdefault("riser_id", riser.riser_id)
                self._attach(grid, node, "ceiling", "riser_stub")
            # chỉ trục nằm trong hộp kỹ thuật mới có space_id
            zone = "shaft" if riser.space_id is not None else "wall_chase"
            for lower, upper in zip(ordered, ordered[1:], strict=False):
                self._add_edge(
                    nodes[lower],
                    nodes[upper],
                    zone,
                    lower,
                    "riser",
                    space_id=riser.space_id,
                    host_ids=[riser.host_id] if riser.host_id else [],
                )

    # --- 4, 8. vật cản, trọng số -----------------------------------------------------

    def _obstacles(self) -> list[tuple[Node, Node, str]]:
        clearance = self.values[OBSTACLE_CLEARANCE]
        boxes: dict[str, tuple[Node, Node, str]] = {}
        refs = [(o.element_id, o.bbox) for o in self.model.obstacles]
        for openings in self.model.openings.values():
            refs.extend((o.element_id, o.bbox) for o in openings)
        for element_id, bbox in refs:
            if bbox is None or element_id in boxes:
                continue
            # cao độ làm tròn như nút (1 mm): mặt phẳng hạ đúng đáy dầm − khoảng cách không chạm dầm
            lo = (bbox.min.x - clearance, bbox.min.y - clearance, _r(bbox.min.z - clearance))
            hi = (bbox.max.x + clearance, bbox.max.y + clearance, _r(bbox.max.z + clearance))
            boxes[element_id] = (lo, hi, element_id)
        return [boxes[k] for k in sorted(boxes)]

    def _voids(self) -> list[VoidSpan]:
        """M24: khoảng thông tầng trừ dải sát tường (nơi ống đi âm tường được)."""
        if self._void_spans is not None:
            return self._void_spans
        self._void_spans = []
        storey_of = {s.space_id: s.storey_id for s in self.model.spaces}
        shafts = shaft_area(self.model.spaces, self.model.geometries)
        for space_id, geometry in sorted(self.model.geometries.items()):
            voids = [
                (rest, bottom)
                for shape, bottom in through_voids(geometry)
                if not (rest := shape.difference(shafts)).is_empty
            ]
            if not voids:
                continue
            walls = {
                w.wall_id: w
                for sid, g in sorted(self.model.geometries.items())
                if storey_of.get(sid) == storey_of.get(space_id)
                for w in g.walls
            }
            strips = [
                (w, _wall_line(w).buffer(w.thickness_m / 2 + self.values[WALL_OFFSET] + 0.005))
                for _wid, w in sorted(walls.items())
            ]
            beside = shapely.union_all([strip for _w, strip in strips])
            for shape, bottom in voids:
                middle = shape.difference(beside).buffer(-2 * COORD_EPS_M, join_style="mitre")
                if not middle.is_empty:
                    shapely.prepare(middle)
                    self._void_spans.append(VoidSpan(space_id, geometry.floor_z_m, bottom, middle))
                self._void_walls += [
                    (shape, geometry.floor_z_m, bottom, w, strip)
                    for w, strip in strips
                    if strip.intersects(shape)
                ]
        return self._void_spans

    def _apply_voids(self) -> None:
        """Bỏ cạnh băng qua khoảng trống; cạnh ngang sát tường trong thông tầng là đi âm tường."""
        voids = self._voids()
        for key in sorted(self.edges):
            edge = self.edges[key]
            if any(v.crossed_m(edge.a, edge.b) > COORD_EPS_M for v in voids):
                del self.edges[key]
                continue
            if edge.zone != "ceiling" or edge.a[2] != edge.b[2]:
                continue
            middle = shapely.Point((edge.a[0] + edge.b[0]) / 2, (edge.a[1] + edge.b[1]) / 2)
            wall = next(
                (
                    w
                    for shape, lo, hi, w, strip in self._void_walls
                    if lo < edge.a[2] < hi and shape.covers(middle) and strip.covers(middle)
                ),
                None,
            )
            if wall is None:
                continue
            if not self._allowed("wall_horizontal"):
                del self.edges[key]
                continue
            edge.zone, edge.host_ids = "wall_horizontal", [wall.wall_id]

    def _check_zone_costs(self) -> None:
        missing = sorted(
            {
                e.zone
                for e in self.edges.values()
                if self.rules.get(e.zone) is None or self.rules[e.zone].cost is None
            }
        )
        if missing:
            raise PlaybookBlocked(
                [
                    MissingData(
                        entity_type="routing_rule",
                        entity_id=zone,
                        field="he_so_chi_phi",
                        source="playbook",
                        reason="Thiếu hệ số chi phí vùng đi tuyến (quy_tac_tuyen_day)",
                    )
                    for zone in missing
                ]
            )

    def _finish(self) -> RoutingGraph:
        self._apply_voids()
        self._check_zone_costs()
        obstacles = self._obstacles()
        by_plane: dict[float, list[tuple[Node, Node, str]]] = {}

        def blocked(a: Node, b: Node, exempt: tuple[str, ...] = ()) -> bool:
            if a[2] == b[2]:
                if a[2] not in by_plane:
                    by_plane[a[2]] = [o for o in obstacles if o[0][2] < a[2] < o[1][2]]
                candidates = by_plane[a[2]]
            else:
                candidates = obstacles
            return any(
                segment_hits_box(a, b, lo, hi) for lo, hi, oid in candidates if oid not in exempt
            )

        removed = {
            n for n, attrs in self.nodes.items() if attrs["kind"] == "grid" and blocked(n, n)
        }
        boxes = {oid: (lo, hi) for lo, hi, oid in obstacles}
        exempt_spans: list[tuple[Node, Node, str]] = []
        graph = nx.Graph(routing_graph_revision=self.revision)
        for node in sorted(self.nodes):
            if node not in removed:
                graph.add_node(node, **self.nodes[node])
        for key in sorted(self.edges):
            edge = self.edges[key]
            if edge.a in removed or edge.b in removed or blocked(edge.a, edge.b, edge.exempt):
                continue
            exempt_spans.extend(
                (edge.a, edge.b, oid)
                for oid in edge.exempt
                if segment_hits_box(edge.a, edge.b, *boxes[oid])
            )
            length = max(abs(edge.a[k] - edge.b[k]) for k in range(3))
            zone_cost = self.rules[edge.zone].cost
            assert zone_cost is not None
            graph.add_edge(
                edge.a,
                edge.b,
                zone=edge.zone,
                kind=edge.kind,
                storey_id=edge.storey_id,
                space_id=edge.space_id,
                host_ids=edge.host_ids,
                length_m=length,
                weight=length * zone_cost * self._space_cost(edge.space_types),
            )
        isolated = [
            n for n, kind in graph.nodes(data="kind") if kind == "grid" and graph.degree(n) == 0
        ]
        graph.remove_nodes_from(isolated)
        for entity_type, nodes in (("device", self.device_nodes), ("panel", self.panel_nodes)):
            for entity_id, node in sorted(nodes.items()):
                if graph.degree(node) == 0:
                    self._unreachable(
                        entity_type,
                        entity_id,
                        "mọi cạnh nối bị vật cản hoặc khoảng thông tầng chặn",
                    )
        return RoutingGraph(
            revision=self.revision,
            base_revision=canonical_hash(
                _base_inputs(self.model.model_revision, self.values, self.rules)
            ),
            graph=graph,
            z_route_m=dict(self.z_route),
            issues=self.issues,
            device_nodes=dict(self.device_nodes),
            panel_nodes=dict(self.panel_nodes),
            riser_nodes={k: dict(v) for k, v in self.riser_nodes.items()},
            obstacles=obstacles,
            forbidden_zones=frozenset(z for z, rule in self.rules.items() if not rule.allowed),
            exempt_spans=exempt_spans,
            voids=self._voids(),
        )

    def _space_cost(self, space_types: tuple[str | None, ...]) -> float:
        """Hệ số loại phòng ``space:<loại>``; phòng không có quy tắc → 1 (không đổi trọng số)."""
        costs = [
            rule.cost
            for space_type in space_types
            if space_type is not None
            and (rule := self.rules.get(SPACE_RULE_PREFIX + space_type)) is not None
            and rule.cost is not None
        ]
        return max(costs) if costs else 1.0
