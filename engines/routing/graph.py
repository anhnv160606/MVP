"""Đồ thị đi tuyến trực giao (docs/architecture.md §12.3).

Engine thuần: nhận working model (kiến trúc + thiết bị + tủ + trục đứng) dưới dạng contract,
tham số playbook ``tham_so_thiet_ke`` và quy tắc ``quy_tac_tuyen_day``; trả ``RoutingGraph``
(networkx ``Graph``) có mọi cạnh song song một trục X/Y/Z. Không I/O.

Không hard-code giá trị kỹ thuật: khoảng hở trần ``KHOANG_HO_TRAN_M``, khoảng cách tới đáy sàn trên
``CACH_DAY_SAN_M``, bước lưới ``BUOC_LUOI_TUYEN_M``, khoảng cách tới tường ``CACH_TUONG_M``, khoảng
cách vật cản ``KHOANG_CACH_VAT_CAN_M`` và hệ số chi phí vùng/loại phòng lấy từ playbook.
``COORD_DECIMALS``/``GEOMETRY_TOL_M``/``AXIS_TOL`` chỉ là dung sai mô hình hóa hình học.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import networkx as nx
import shapely
from shapely.geometry import Polygon

from contracts.common import ErrorCode, Issue, MissingData, Severity, canonical_hash
from contracts.panels import Panel
from contracts.placement import PlacedDevice
from contracts.playbook import DesignParameter
from contracts.project import ElementRef, Opening, Space, SpaceGeometry, Storey, WallFace
from contracts.routing import RiserCandidate
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter

CEILING_GAP = "KHOANG_HO_TRAN_M"
SLAB_GAP = "CACH_DAY_SAN_M"
GRID_STEP = "BUOC_LUOI_TUYEN_M"
WALL_OFFSET = "CACH_TUONG_M"
OBSTACLE_CLEARANCE = "KHOANG_CACH_VAT_CAN_M"
ROUTING_PARAMETERS = (CEILING_GAP, SLAB_GAP, GRID_STEP, WALL_OFFSET, OBSTACLE_CLEARANCE)
OBSTACLE_CLASSES = ("IfcBeam", "IfcColumn")
SPACE_RULE_PREFIX = "space:"

COORD_DECIMALS = 3  # khóa nút làm tròn 1 mm (dung sai mô hình hóa)
COORD_EPS_M = 10.0**-COORD_DECIMALS
GEOMETRY_TOL_M = 0.05  # dung sai mô hình hóa hình học (như placement_validate)
AXIS_TOL = 1e-3  # tường coi là song song trục khi lệch ≤ 0,1 % chiều dài

Node = tuple[float, float, float]
Vec = tuple[float, float]


def _r(value: float) -> float:
    rounded = round(value, COORD_DECIMALS)
    return 0.0 if rounded == 0 else rounded


def _node(x: float, y: float, z: float) -> Node:
    return (_r(x), _r(y), _r(z))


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
class RoutingGraph:
    revision: str  # routing_graph_revision (Sha256)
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


def routing_graph_revision(
    model: RoutingModel, values: Mapping[str, float], rules: Mapping[str, ZoneRule]
) -> str:
    """hash(model_revision, hash các layer đầu vào, tham số tuyến, trục đứng) — §12.3 mục 9."""
    return canonical_hash(
        {
            "model_revision": model.model_revision,
            "layers": dict(sorted(model.layer_hashes.items())),
            "parameters": {code: float(values[code]) for code in sorted(values)},
            "routing_rules": [
                {"zone": r.zone, "allowed": r.allowed, "cost": r.cost}
                for r in sorted(rules.values(), key=lambda r: r.zone)
            ],
            "risers": [
                r.model_dump(mode="json") for r in sorted(model.risers, key=lambda r: r.riser_id)
            ],
        }
    )


def build_routing_graph(
    model: RoutingModel,
    parameters: Sequence[DesignParameter],
    routing_rules: Sequence[Mapping[str, Any]],
    cache: GraphCache | None = None,
) -> RoutingGraph:
    """Dựng đồ thị §12.3. Thiếu tham số hoặc hệ số vùng → ``PlaybookBlocked``."""
    values = routing_parameters(parameters)
    rules = parse_routing_rules(routing_rules)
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


@dataclass
class _Crossing:
    wall: WallFace
    storey_id: str
    a: str
    b: str
    along_x: bool  # tường song song trục X → cạnh xuyên chạy theo Y tại x = coord
    line: float  # tọa độ trục tường theo phương vuông góc
    coord: float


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
            space_id: str | None = owner.space.space_id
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
            ),
        )

    # --- 1. mặt phẳng đi ngang -------------------------------------------------------

    def _route_plane(self, storey: Storey, spaces: Sequence[Space]) -> float | None:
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

        for storey in storeys:
            spaces = by_storey.get(storey.storey_id, [])
            if not spaces:
                continue
            z = self._route_plane(storey, spaces)
            if z is None:
                continue
            self.z_route[storey.storey_id] = _r(z)
            for space in spaces:
                grid = self._grid(space, storey.storey_id, self.z_route[storey.storey_id])
                if grid is not None:
                    self.grids[space.space_id] = grid

        crossings = self._crossings()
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

    def _grid(self, space: Space, storey_id: str, z: float) -> _Grid | None:
        geometry = self.model.geometries[space.space_id]
        polygon = Polygon([(p.x, p.y) for p in geometry.footprint])
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        offset = self.values[WALL_OFFSET]
        test = polygon.buffer(-offset + COORD_EPS_M, join_style="mitre")
        inner = polygon.buffer(-offset, join_style="mitre")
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
            wall_ids={w.wall_id for w in geometry.walls},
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
                self._add_node((x, y, grid.z), "grid", grid.storey_id, grid.space.space_id)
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
        for gy in grid.by_x.get(x, []):
            options.append((abs(gy - y), (x, gy, grid.z)))
        for gx in grid.by_y.get(y, []):
            options.append((abs(gx - x), (gx, y, grid.z)))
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
            for wall in self.model.geometries[space_id].walls:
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
            if len(entries) < 2 or wall.is_external is True:
                continue  # tường ngoài không tạo cạnh xuyên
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
        reach = crossing.wall.thickness_m + 2 * self.values[WALL_OFFSET] + 2 * GEOMETRY_TOL_M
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
            "wall_crossing",
            space_types=(grid_a.space.space_type, grid_b.space.space_type),
            host_ids=[crossing.wall.wall_id],
        )

    # --- 5, 6. thiết bị và tủ --------------------------------------------------------

    def _register_points(self) -> list[Callable[[], None]]:
        """Đưa tọa độ thiết bị/tủ/trục vào đường lưới; trả các bước nối chạy sau khi có lưới."""
        steps: list[Callable[[], None]] = []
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
        self._add_node(node, "device", grid.storey_id, grid.space.space_id)
        self.nodes[node]["device_id"] = device.device_id
        self.device_nodes[device.device_id] = node
        self._add_node(top, "device_top", grid.storey_id, grid.space.space_id)
        # thiết bị trên tường: đi đứng âm tường host; thiết bị trần/sàn: nối thẳng tại z_route
        zone = "wall_chase" if device.host_id in grid.wall_ids else "device_entry"
        self._add_edge(node, top, zone, grid, "device_drop", host_ids=[device.host_id])
        if not self._attach(grid, top, "device_entry", "device_stub"):
            self._unreachable("device", device.device_id, "không có nút lưới cùng trục")

    def _connect_panel(self, panel: Panel, grid: _Grid) -> None:
        location = panel.location
        assert location is not None
        p = location.position_m
        node = _node(p.x, p.y, p.z + panel.envelope_m.height_m / 2)  # đỉnh tủ
        top = _node(p.x, p.y, grid.z)
        self._add_node(node, "panel", grid.storey_id, grid.space.space_id)
        self.nodes[node]["panel_id"] = panel.panel_id
        self.panel_nodes[panel.panel_id] = node
        self._add_node(top, "panel_top", grid.storey_id, grid.space.space_id)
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
                self._add_node(node, "riser", storey_id, grid.space.space_id)
                self.nodes[node].setdefault("riser_id", riser.riser_id)
                self._attach(grid, node, "ceiling", "riser_stub")
            zone = "shaft" if riser.kind == "shaft_space" else "wall_chase"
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
            lo = (bbox.min.x - clearance, bbox.min.y - clearance, bbox.min.z - clearance)
            hi = (bbox.max.x + clearance, bbox.max.y + clearance, bbox.max.z + clearance)
            boxes[element_id] = (lo, hi, element_id)
        return [boxes[k] for k in sorted(boxes)]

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
        self._check_zone_costs()
        obstacles = self._obstacles()
        by_plane: dict[float, list[tuple[Node, Node, str]]] = {}

        def blocked(a: Node, b: Node) -> bool:
            if a[2] == b[2]:
                if a[2] not in by_plane:
                    by_plane[a[2]] = [o for o in obstacles if o[0][2] < a[2] < o[1][2]]
                candidates = by_plane[a[2]]
            else:
                candidates = obstacles
            return any(segment_hits_box(a, b, lo, hi) for lo, hi, _id in candidates)

        removed = {
            n for n, attrs in self.nodes.items() if attrs["kind"] == "grid" and blocked(n, n)
        }
        graph = nx.Graph(routing_graph_revision=self.revision)
        for node in sorted(self.nodes):
            if node not in removed:
                graph.add_node(node, **self.nodes[node])
        for key in sorted(self.edges):
            edge = self.edges[key]
            if edge.a in removed or edge.b in removed or blocked(edge.a, edge.b):
                continue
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
                    self._unreachable(entity_type, entity_id, "mọi cạnh nối bị vật cản chặn")
        return RoutingGraph(
            revision=self.revision,
            graph=graph,
            z_route_m=dict(self.z_route),
            issues=self.issues,
            device_nodes=dict(self.device_nodes),
            panel_nodes=dict(self.panel_nodes),
            riser_nodes={k: dict(v) for k, v in self.riser_nodes.items()},
            obstacles=obstacles,
            forbidden_zones=frozenset(z for z, rule in self.rules.items() if not rule.allowed),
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
