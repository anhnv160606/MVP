"""Đi tuyến feeder (docs/architecture.md §12.4 ``routing_route_feeders``).

Engine thuần trên ``RoutingGraph`` (§12.3) đã dựng với trục đứng Agent chọn. Mỗi feeder: đường
ngắn nhất A* (heuristic Manhattan nhân hệ số chi phí nhỏ nhất của đồ thị → chấp nhận được) từ tủ
cấp trên → chân trục (nút trục tại tầng tủ trên) → dọc trục qua các nút trục liên tiếp → nút trục
tầng tủ dưới → tủ cấp dưới. Feeder hai đầu cùng tầng đi thẳng, không qua trục.

Mọi đoạn đứng trong trục (cạnh ``kind="riser"``) của mọi feeder dùng chung một
``ContainmentRun`` ``riser_containment_id(riser_id)`` (máng/trunking trong trục); phần còn lại của
mỗi feeder đi ống riêng, cắt thành các run liên tục cùng ``install`` (``conduit_piece_id``, F023).

Chiều dài dự phòng: ``2 × DU_PHONG_DAU_TU_M`` (hai đầu đều là tủ) +
``length_geometric_m × DU_PHONG_CHIEU_DAI_PCT / 100`` — tham số từ playbook.
"""

from __future__ import annotations

import heapq
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import networkx as nx

from contracts.common import (
    EntityMeta,
    ErrorCode,
    Issue,
    MissingData,
    Point3,
    Severity,
    canonical_hash,
)
from contracts.panels import Circuit, Feeder
from contracts.placement import PlacedDevice
from contracts.playbook import DesignParameter
from contracts.routing import ContainmentRun, RiserCandidate, Route, RouteSegment
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter
from engines.routing.containment_paths import (
    EdgeKey,
    edge_key,
    plan_containments,
    plan_feeder_containments,
    tray_min_circuits,
)
from engines.routing.graph import COORD_DECIMALS, Node, RoutingGraph

ROUTE_NAMESPACE = uuid.UUID("8a4d2c6e-1f3b-5a7d-9c2e-4b6f8d0a1c37")
PANEL_END_ALLOWANCE = "DU_PHONG_DAU_TU_M"
LENGTH_ALLOWANCE_PCT = "DU_PHONG_CHIEU_DAI_PCT"
DEVICE_END_ALLOWANCE = "DU_PHONG_DAU_THIET_BI_M"
ALLOWANCE_PARAMETERS = (PANEL_END_ALLOWANCE, LENGTH_ALLOWANCE_PCT)
CIRCUIT_ALLOWANCE_PARAMETERS = (PANEL_END_ALLOWANCE, DEVICE_END_ALLOWANCE, LENGTH_ALLOWANCE_PCT)
TWO_OPT_MAX_ROUNDS = 50  # giới hạn vòng cải thiện 2-opt (thuật toán, không phải giá trị kỹ thuật)


class NoRoute(Exception):
    """Không tìm được đường cho một feeder (→ issue ``NO_ROUTE``)."""


def route_id(owner_type: str, owner_id: str) -> str:
    return str(uuid.uuid5(ROUTE_NAMESPACE, f"route:{owner_type}:{owner_id}"))


def riser_containment_id(riser_id: str) -> str:
    return str(uuid.uuid5(ROUTE_NAMESPACE, f"containment:riser:{riser_id}"))


def allowance_parameters(
    parameters: Sequence[DesignParameter], codes: Sequence[str] = ALLOWANCE_PARAMETERS
) -> dict[str, float]:
    values: dict[str, float] = {}
    missing: list[MissingData] = []
    for code in codes:
        value = num_parameter(parameters, code)
        if value is None or value < 0:
            missing.append(missing_parameter(code, "Thiếu tham số dự phòng chiều dài tuyến"))
        else:
            values[code] = value
    if missing:
        raise PlaybookBlocked(missing)
    return values


def _manhattan(a: Node, b: Node) -> float:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def path_segments(
    g: nx.Graph, rid: str, path: Sequence[Node], containments: Sequence[str | None]
) -> list[RouteSegment]:
    """Đoạn tuyến từ đường nút: gộp cạnh liền kề cùng trục, cùng chiều, cùng zone/phòng/host và
    cùng containment (đi xuống rồi lên trong cùng rãnh tường là hai đoạn, tính hai lần)."""
    runs: list[dict[str, Any]] = []
    for (a, b), containment in zip(zip(path, path[1:], strict=False), containments, strict=True):
        data = g.edges[a, b]
        axis = next(k for k in range(3) if a[k] != b[k])
        key = (
            axis,
            b[axis] > a[axis],
            data["zone"],
            data["storey_id"],
            data["space_id"],
            tuple(data["host_ids"]),
            containment,
        )
        if runs and runs[-1]["key"] == key:
            runs[-1]["end"] = b
        else:
            runs.append({"key": key, "start": a, "end": b, "data": data, "c": containment})
    result: list[RouteSegment] = []
    for i, run in enumerate(runs):
        start, end, data = run["start"], run["end"], run["data"]
        result.append(
            RouteSegment(
                segment_id=f"{rid}-s{i:03d}",
                start=Point3(x=start[0], y=start[1], z=start[2]),
                end=Point3(x=end[0], y=end[1], z=end[2]),
                zone=data["zone"],
                storey_id=data["storey_id"],
                space_id=data["space_id"],
                host_ids=list(data["host_ids"]),
                containment_id=run["c"],
                length_m=round(_manhattan(start, end), COORD_DECIMALS),
            )
        )
    return result


# --- M36: tuyến giữ lại ------------------------------------------------------------------


@dataclass(frozen=True)
class KeptRoute:
    """Tuyến của bản nháp trước, cùng đường nút của nó trên đồ thị mới."""

    route: Route
    path: list[Node]

    def refreshed(self, g: nx.Graph, containments: Sequence[str | None]) -> Route:
        """Cùng đường đi và chiều dài; chỉ gán lại ống/máng."""
        segments = path_segments(g, self.route.route_id, self.path, containments)
        return self.route.model_copy(update={"segments": segments})


def route_points(route: Route) -> list[Node]:
    return [(p.x, p.y, p.z) for s in route.segments for p in (s.start, s.end)]


def path_on_graph(g: nx.Graph, route: Route) -> list[Node] | None:
    """Đường nút của ``route`` trên ``g``, đúng từng đoạn và cùng zone; None nếu có chỗ không còn cạnh."""
    path: list[Node] = []
    for segment in route.segments:
        points = [(p.x, p.y, p.z) for p in (segment.start, segment.end)]
        current, end = points
        if current not in g or (path and path[-1] != current):
            return None
        if not path:
            path.append(current)
        axis = next((k for k in range(3) if current[k] != end[k]), None)
        if axis is None:
            return None
        sign = 1.0 if end[axis] > current[axis] else -1.0
        while current != end:
            ahead = [
                n
                for n in g.neighbors(current)
                if all(n[k] == current[k] for k in range(3) if k != axis)
                and 0 < (n[axis] - current[axis]) * sign <= (end[axis] - current[axis]) * sign
                and g.edges[current, n]["zone"] == segment.zone
            ]
            if not ahead:
                return None
            here = current[axis]
            current = min(ahead, key=lambda n: abs(n[axis] - here))
            path.append(current)
    return path or None


def feeder_fingerprint(
    base_revision: str,
    feeder: Feeder,
    panel_nodes: Mapping[str, Node],
    riser_id: str | None,
    allowance: Mapping[str, float],
) -> str:
    """Đầu vào riêng của tuyến feeder (§5.3). Công suất không ảnh hưởng đường đi."""
    ends = (feeder.upstream_panel_id, feeder.downstream_panel_id)
    return canonical_hash(
        {
            "base": base_revision,
            "feeder_id": feeder.feeder_id,
            "panels": [
                {"panel_id": p, "node": list(n) if p and (n := panel_nodes.get(p)) else None}
                for p in ends
            ],
            "riser_id": riser_id,
            "allowance": dict(allowance),
        }
    )


def circuit_fingerprint(
    base_revision: str,
    circuit: Circuit,
    panel_nodes: Mapping[str, Node],
    devices: Mapping[str, PlacedDevice],
    allowance: Mapping[str, float],
) -> str:
    """Đầu vào riêng của tuyến mạch nhánh (§5.3). Tên, công suất không ảnh hưởng đường đi."""
    ids = sorted(set(circuit.device_ids))
    items: list[dict[str, Any]] = []
    for device_id in ids:
        device = devices.get(device_id)
        if device is None:
            items.append({"device_id": device_id, "missing": True})
            continue
        p = device.position_m
        items.append(
            {
                "device_id": device_id,
                "position_m": [round(v, COORD_DECIMALS) for v in (p.x, p.y, p.z)],
                "host_id": device.host_id,
                "space_id": device.space_id,
                "controls": sorted(set(device.controls_device_ids) & set(ids)),
            }
        )
    node = panel_nodes.get(circuit.panel_id)
    return canonical_hash(
        {
            "base": base_revision,
            "circuit_id": circuit.circuit_id,
            "panel": {"panel_id": circuit.panel_id, "node": list(node) if node else None},
            "devices": items,
            "allowance": dict(allowance),
        }
    )


class FeederRouter:
    def __init__(
        self,
        graph: RoutingGraph,
        riser: RiserCandidate | None,
        parameters: Sequence[DesignParameter],
    ):
        self.graph = graph
        self.riser = riser
        self.allowance = allowance_parameters(parameters)
        g = graph.graph
        factors = [
            d["weight"] / d["length_m"] for _a, _b, d in g.edges(data=True) if d["length_m"] > 0
        ]
        self.min_factor = min(factors) if factors else 1.0

    # --- đường ------------------------------------------------------------------------

    def _shortest(self, source: Node, target: Node) -> list[Node]:
        factor = self.min_factor
        try:
            path: list[Node] = nx.astar_path(
                self.graph.graph,
                source,
                target,
                heuristic=lambda u, v: _manhattan(u, v) * factor,
                weight="weight",
            )
        except (nx.NetworkXNoPath, nx.NodeNotFound) as error:
            raise NoRoute(f"không có đường {source} → {target}") from error
        return path

    def _riser_chain(self, lower_storey: str, upper_storey: str) -> list[Node]:
        assert self.riser is not None
        nodes = self.graph.riser_nodes.get(self.riser.riser_id, {})
        for storey_id in (lower_storey, upper_storey):
            if storey_id not in nodes:
                raise NoRoute(f"trục {self.riser.riser_id} không đi qua tầng {storey_id}")
        lo, hi = sorted((nodes[lower_storey][2], nodes[upper_storey][2]))
        chain = sorted((n for n in nodes.values() if lo <= n[2] <= hi), key=lambda n: n[2])
        for a, b in zip(chain, chain[1:], strict=False):
            if not self.graph.graph.has_edge(a, b):
                raise NoRoute(f"đoạn trục {a} → {b} bị chặn")
        return chain

    def path(self, upstream: Node, downstream: Node) -> tuple[list[Node], bool]:
        """Đường nút; ``True`` nếu đi qua trục."""
        g = self.graph.graph
        up_storey = g.nodes[upstream]["storey_id"]
        down_storey = g.nodes[downstream]["storey_id"]
        if up_storey == down_storey:
            return self._shortest(upstream, downstream), False
        if self.riser is None:
            raise NoRoute("feeder khác tầng cần chọn trục đứng")
        chain = self._riser_chain(up_storey, down_storey)
        if chain[0] != self.graph.riser_nodes[self.riser.riser_id][up_storey]:
            chain.reverse()  # tủ trên ở tầng cao hơn tủ dưới
        head = self._shortest(upstream, chain[0])
        tail = self._shortest(chain[-1], downstream)
        return [*head, *chain[1:], *tail[1:]], True

    # --- route ------------------------------------------------------------------------

    def plan(self, feeder: Feeder) -> tuple[list[Node], bool]:
        if feeder.upstream_panel_id is None:
            raise NoRoute("điểm đấu nối nguồn chưa có trong đồ thị đi tuyến")
        nodes = self.graph.panel_nodes
        for panel_id in (feeder.upstream_panel_id, feeder.downstream_panel_id):
            if panel_id not in nodes or self.graph.graph.degree(nodes[panel_id]) == 0:
                raise NoRoute(f"tủ {panel_id} không nối được vào đồ thị đi tuyến")
        return self.path(nodes[feeder.upstream_panel_id], nodes[feeder.downstream_panel_id])

    def route(
        self, feeder: Feeder, path: list[Node], via_riser: bool, containments: list[str]
    ) -> Route:
        rid = route_id("feeder", feeder.feeder_id)
        segments = path_segments(self.graph.graph, rid, path, containments)
        geometric = round(sum(s.length_m for s in segments), COORD_DECIMALS)
        allowance = round(
            2 * self.allowance[PANEL_END_ALLOWANCE]
            + geometric * self.allowance[LENGTH_ALLOWANCE_PCT] / 100,
            COORD_DECIMALS,
        )
        riser_id = self.riser.riser_id if via_riser and self.riser is not None else None
        fingerprint = feeder_fingerprint(
            self.graph.base_revision, feeder, self.graph.panel_nodes, riser_id, self.allowance
        )
        return Route(
            route_id=rid,
            owner_type="feeder",
            owner_id=feeder.feeder_id,
            from_panel_id=feeder.upstream_panel_id,
            stops=[feeder.downstream_panel_id],
            segments=segments,
            length_geometric_m=geometric,
            length_allowance_m=allowance,
            length_total_m=round(geometric + allowance, COORD_DECIMALS),
            riser_id=riser_id,
            meta=EntityMeta(origin="rule", inputs_fingerprint=fingerprint, updated_in_version=1),
        )


def route_feeders(
    graph: RoutingGraph,
    riser: RiserCandidate | None,
    feeders: Sequence[Feeder],
    parameters: Sequence[DesignParameter],
    kept: Mapping[str, KeptRoute] | None = None,
) -> tuple[list[Route], list[ContainmentRun], list[Issue]]:
    """Đi tuyến các feeder qua trục ``riser``. Thiếu tham số dự phòng → ``PlaybookBlocked``.

    ``kept`` (M36): feeder_id → tuyến giữ nguyên đường, chỉ gom lại ống/máng.

    Feeder không có đường → issue ``NO_ROUTE`` (error), không có route; feeder khác vẫn đi.
    Trả kèm ``ContainmentRun``: trunking chung trong trục + ống riêng từng feeder.
    """
    router = FeederRouter(graph, riser, parameters)
    kept = kept or {}
    planned: dict[str, tuple[Feeder, list[Node], bool]] = {}
    issues: list[Issue] = []
    for feeder in sorted(feeders, key=lambda f: f.feeder_id):
        if feeder.feeder_id in kept:
            path = kept[feeder.feeder_id].path
            planned[route_id("feeder", feeder.feeder_id)] = (feeder, path, False)
            continue
        try:
            path, via_riser = router.plan(feeder)
            planned[route_id("feeder", feeder.feeder_id)] = (feeder, path, via_riser)
        except NoRoute as error:
            supply = feeder.upstream_panel_id is None
            issues.append(
                Issue(
                    code=ErrorCode.NO_ROUTE.value,
                    severity=Severity.WARNING if supply else Severity.ERROR,
                    message=f"Không đi được tuyến feeder '{feeder.name}': {error}.",
                    entity_type="feeder",
                    entity_id=feeder.feeder_id,
                    data={"riser_id": riser.riser_id if riser is not None else None},
                )
            )
    plan = plan_feeder_containments(
        graph.graph,
        graph.revision,
        {rid: path for rid, (_f, path, _v) in planned.items()},
        riser_containment_id(riser.riser_id) if riser is not None else None,
    )
    routes = [
        kept[feeder.feeder_id].refreshed(graph.graph, plan.edge_containments[rid])
        if feeder.feeder_id in kept
        else router.route(feeder, path, via_riser, plan.edge_containments[rid])
        for rid, (feeder, path, via_riser) in planned.items()
    ]
    return routes, plan.runs, issues


def shared_containments(routes: Sequence[Route]) -> Mapping[str, list[str]]:
    """containment_id → route_ids đi qua (dùng để kiểm tra/gom ContainmentRun)."""
    result: dict[str, list[str]] = {}
    for route in routes:
        for segment in route.segments:
            if segment.containment_id is None:
                continue
            ids = result.setdefault(segment.containment_id, [])
            if route.route_id not in ids:
                ids.append(route.route_id)
    return result


# --- §12.4 routing_route_circuits ------------------------------------------------------------


def _dijkstra(
    g: nx.Graph, source: Node, targets: set[Node], blocked: Collection[EdgeKey] = ()
) -> tuple[dict[Node, float], dict[Node, Node]]:
    """Dijkstra theo ``weight``, dừng khi đã tới mọi ``targets`` (tất định: hòa → nút nhỏ hơn)."""
    dist: dict[Node, float] = {source: 0.0}
    prev: dict[Node, Node] = {}
    done: set[Node] = set()
    remaining = set(targets) - {source}
    heap: list[tuple[float, Node]] = [(0.0, source)]
    while heap and remaining:
        d, node = heapq.heappop(heap)
        if node in done:
            continue
        done.add(node)
        remaining.discard(node)
        for nxt in sorted(g.neighbors(node)):
            if blocked and edge_key(node, nxt) in blocked:
                continue
            nd = d + g.edges[node, nxt]["weight"]
            if nd < dist.get(nxt, float("inf")) - 1e-12:
                dist[nxt] = nd
                prev[nxt] = node
                heapq.heappush(heap, (nd, nxt))
    return {t: dist[t] for t in targets if t in done or t == source}, prev


class _Paths:
    """Ma trận khoảng cách (đường ngắn nhất trên đồ thị) giữa tủ và thiết bị của một mạch."""

    def __init__(self, g: nx.Graph, nodes: Sequence[Node], blocked: Collection[EdgeKey] = ()):
        self.g = g
        self.dist: dict[tuple[Node, Node], float] = {}
        self.prev: dict[Node, dict[Node, Node]] = {}
        unique = sorted(set(nodes))
        for source in unique:
            found, prev = _dijkstra(g, source, set(unique), blocked)
            missing = [t for t in unique if t not in found]
            if missing:
                raise NoRoute(f"không có đường {source} → {missing[0]}")
            self.prev[source] = prev
            for target, d in found.items():
                self.dist[source, target] = d

    def d(self, a: Node, b: Node) -> float:
        return self.dist[a, b]

    def path(self, a: Node, b: Node) -> list[Node]:
        prev = self.prev[a]
        result = [b]
        while result[-1] != a:
            result.append(prev[result[-1]])
        result.reverse()
        return result


def _order(start: Node, units: list[list[Node]], paths: _Paths) -> list[list[Node]]:
    """Thứ tự các nhóm (giữ thứ tự trong nhóm) từ ``start``: láng giềng gần nhất rồi 2-opt."""
    if len(units) <= 1:
        return list(units)

    def cost(seq: Sequence[list[Node]]) -> float:
        total, pos = 0.0, start
        for unit in seq:
            total += paths.d(pos, unit[0])
            pos = unit[-1]
        return total

    pending = sorted(units)
    tour: list[list[Node]] = []
    pos = start
    while pending:
        best = min(pending, key=lambda u: (paths.d(pos, u[0]), u))
        pending.remove(best)
        tour.append(best)
        pos = best[-1]
    best_cost = cost(tour)
    for _round in range(TWO_OPT_MAX_ROUNDS):
        improved = False
        for i in range(len(tour) - 1):
            for j in range(i + 1, len(tour)):
                candidate = [*tour[:i], *reversed(tour[i : j + 1]), *tour[j + 1 :]]
                c = cost(candidate)
                if c < best_cost - 1e-9:
                    tour, best_cost, improved = candidate, c, True
        if not improved:
            break
    return tour


class CircuitRouter:
    """Tuyến mạch nhánh tủ → stop₁ → stop₂ … trên ``RoutingGraph`` (§12.4 bước 1–3)."""

    def __init__(
        self,
        graph: RoutingGraph,
        devices: Sequence[PlacedDevice],
        parameters: Sequence[DesignParameter],
        riser_of: Mapping[str, str] | None = None,
    ):
        """``riser_of``: circuit_id → trục duy nhất mạch được đi qua; mạch không có trong đó không được
        qua trục nào. None = không giới hạn."""
        self.graph = graph
        self.riser_of = riser_of
        self.riser_edges = {rid: self._chain(nodes) for rid, nodes in graph.riser_nodes.items()}
        self.devices = {d.device_id: d for d in devices}
        self.allowance = allowance_parameters(parameters, CIRCUIT_ALLOWANCE_PARAMETERS)

    @staticmethod
    def _chain(nodes: Mapping[str, Node]) -> set[EdgeKey]:
        chain = sorted(nodes.values(), key=lambda n: n[2])
        return {edge_key(a, b) for a, b in zip(chain, chain[1:], strict=False)}

    def _blocked(self, circuit: Circuit) -> set[EdgeKey]:
        """Cạnh trục mạch không được đi. Mạch cần qua tầng mà chưa có trục → ``NoRoute``."""
        if self.riser_of is None:
            return set()
        own = self.riser_of.get(circuit.circuit_id)
        panel = self.graph.panel_nodes.get(circuit.panel_id)
        if own is None and panel is not None:
            home = self.graph.graph.nodes[panel]["storey_id"]
            if any(
                self.devices[d].storey_id != home for d in circuit.device_ids if d in self.devices
            ):
                raise NoRoute("mạch có thiết bị ở tầng khác tầng đặt tủ nên cần trục đứng")
        others = [edges for rid, edges in self.riser_edges.items() if rid != own]
        return set().union(*others) - self.riser_edges.get(own or "", set())

    def riser_used(self, path: Sequence[Node]) -> str | None:
        """Trục mà đường nút đi qua (nhỏ nhất theo id nếu nhiều), None nếu không qua trục."""
        edges = {edge_key(a, b) for a, b in zip(path, path[1:], strict=False)}
        return min((rid for rid, chain in self.riser_edges.items() if chain & edges), default=None)

    def _node(self, device_id: str) -> Node:
        if device_id not in self.devices:
            raise NoRoute(f"thiết bị {device_id} không có trong layer devices")
        node = self.graph.device_nodes.get(device_id)
        if node is None or self.graph.graph.degree(node) == 0:
            raise NoRoute(f"thiết bị {device_id} không nối được vào đồ thị đi tuyến")
        return node

    def stops(self, circuit: Circuit) -> tuple[list[str], list[Node], _Paths]:
        """Thứ tự stops: NN + 2-opt; công tắc đứng ngay trước nhóm đèn nó điều khiển."""
        panel = self.graph.panel_nodes.get(circuit.panel_id)
        if panel is None or self.graph.graph.degree(panel) == 0:
            raise NoRoute(f"tủ {circuit.panel_id} không nối được vào đồ thị đi tuyến")
        device_ids = sorted(set(circuit.device_ids))
        if not device_ids:
            raise NoRoute("mạch không có thiết bị")
        node_of = {d: self._node(d) for d in device_ids}
        owner = {n: d for d, n in node_of.items()}
        paths = _Paths(self.graph.graph, [panel, *node_of.values()], self._blocked(circuit))
        members = set(device_ids)
        grouped: set[str] = set()
        units: list[list[Node]] = []
        switches = [d for d in device_ids if self.devices[d].controls_device_ids]
        for switch in switches:
            lights = sorted(
                d
                for d in set(self.devices[switch].controls_device_ids)
                if d in members and d not in grouped and d not in switches
            )
            grouped.update([switch, *lights])
            head = node_of[switch]
            ordered = _order(head, [[node_of[d]] for d in lights], paths)
            units.append([head, *(u[0] for u in ordered)])
        units.extend([node_of[d]] for d in device_ids if d not in grouped)
        tour = [n for unit in _order(panel, units, paths) for n in unit]
        return [owner[n] for n in tour], [panel, *tour], paths

    def snap(self, point: Point3) -> Node:
        """Nút đồ thị (có cạnh) gần ``point`` nhất theo Manhattan; hòa → nút nhỏ hơn."""
        target = (point.x, point.y, point.z)
        g = self.graph.graph
        candidates: list[Node] = [n for n in g.nodes if g.degree(n) > 0]
        if not candidates:
            raise NoRoute("đồ thị đi tuyến rỗng")
        return min(candidates, key=lambda n: (_manhattan(n, target), n))

    def path(
        self,
        circuit: Circuit,
        stops: Sequence[str] | None = None,
        via: Sequence[Point3] = (),
    ) -> tuple[list[str], list[Node], list[Node]]:
        """(stops, đường nút, nút via). ``stops`` cho trước (kỹ sư đổi thứ tự) được giữ nguyên;
        mỗi điểm via bắt vào nút gần nhất rồi chèn rẻ nhất vào chuỗi tủ→stops, giữ thứ tự via."""
        if stops is None and not via:
            order, nodes, paths = self.stops(circuit)
            via_nodes: list[Node] = []
        else:
            if stops is None:
                order = self.stops(circuit)[0]
            else:
                order = list(stops)
                if len(set(order)) != len(order) or set(order) != set(circuit.device_ids):
                    raise ValueError(
                        f"stops của mạch {circuit.circuit_id} phải là hoán vị đúng các thiết bị "
                        "của mạch"
                    )
            panel = self.graph.panel_nodes.get(circuit.panel_id)
            if panel is None or self.graph.graph.degree(panel) == 0:
                raise NoRoute(f"tủ {circuit.panel_id} không nối được vào đồ thị đi tuyến")
            via_nodes = [self.snap(p) for p in via]
            nodes = [panel, *(self._node(d) for d in order)]
            paths = _Paths(self.graph.graph, [*nodes, *via_nodes], self._blocked(circuit))
            lowest = 1
            for v in via_nodes:

                def added(i: int, v: Node = v) -> float:
                    if i == len(nodes):
                        return paths.d(nodes[-1], v)
                    return (
                        paths.d(nodes[i - 1], v)
                        + paths.d(v, nodes[i])
                        - paths.d(nodes[i - 1], nodes[i])
                    )

                best = min(range(lowest, len(nodes) + 1), key=lambda i: (added(i), i))
                nodes.insert(best, v)
                lowest = best + 1
        full: list[Node] = [nodes[0]]
        for a, b in zip(nodes, nodes[1:], strict=False):
            full.extend(paths.path(a, b)[1:])
        return order, full, via_nodes

    def route(
        self,
        circuit: Circuit,
        stops: list[str],
        path: list[Node],
        containments: list[str],
        via: Sequence[Node] = (),
        notes: Sequence[str] = (),
    ) -> Route:
        rid = route_id("circuit", circuit.circuit_id)
        segments = path_segments(self.graph.graph, rid, path, containments)
        geometric = round(sum(s.length_m for s in segments), COORD_DECIMALS)
        allowance = round(
            self.allowance[PANEL_END_ALLOWANCE]
            + len(stops) * self.allowance[DEVICE_END_ALLOWANCE]
            + geometric * self.allowance[LENGTH_ALLOWANCE_PCT] / 100,
            COORD_DECIMALS,
        )
        riser_id = self.riser_used(path)
        fingerprint = circuit_fingerprint(
            self.graph.base_revision,
            circuit,
            self.graph.panel_nodes,
            self.devices,
            self.allowance,
        )
        return Route(
            route_id=rid,
            owner_type="circuit",
            owner_id=circuit.circuit_id,
            from_panel_id=circuit.panel_id,
            stops=stops,
            segments=segments,
            length_geometric_m=geometric,
            length_allowance_m=allowance,
            length_total_m=round(geometric + allowance, COORD_DECIMALS),
            riser_id=riser_id,
            via_points=[Point3(x=v[0], y=v[1], z=v[2]) for v in via],
            meta=EntityMeta(
                origin="rule",
                inputs_fingerprint=fingerprint,
                updated_in_version=1,
                notes=list(notes),
            ),
        )


# circuit_id → (stops cố định hoặc None, via_points)
FixedOrder = tuple[Sequence[str] | None, Sequence[Point3]]


def route_circuits(
    graph: RoutingGraph,
    circuits: Sequence[Circuit],
    devices: Sequence[PlacedDevice],
    parameters: Sequence[DesignParameter],
    fixed: Mapping[str, FixedOrder] | None = None,
    riser_of: Mapping[str, str] | None = None,
    kept: Mapping[str, KeptRoute] | None = None,
) -> tuple[list[Route], list[ContainmentRun], list[Issue]]:
    """Đi tuyến mạch nhánh và gán ống/máng (§12.4). Thiếu tham số → ``PlaybookBlocked``.

    Mạch không có đường → issue ``NO_ROUTE`` (error), không có route; mạch khác vẫn đi. Máng dùng
    chung chỉ tính trên các mạch của lần gọi này. ``fixed`` (sửa draft, F023): thứ tự stops và
    điểm via cố định cho từng mạch; stops sai → ``ValueError``.
    ``riser_of``: xem ``CircuitRouter``; trục phải có trong ``graph``.
    ``kept`` (M36): circuit_id → tuyến giữ nguyên đường, chỉ gom lại ống/máng.
    """
    router = CircuitRouter(graph, devices, parameters, riser_of)
    min_circuits = tray_min_circuits(parameters)
    kept = kept or {}
    planned: dict[str, tuple[Circuit, list[str], list[Node], list[Node], list[str]]] = {}
    issues: list[Issue] = []
    for circuit in sorted(circuits, key=lambda c: c.circuit_id):
        if circuit.circuit_id in kept:
            path = kept[circuit.circuit_id].path
            planned[route_id("circuit", circuit.circuit_id)] = (circuit, [], path, [], [])
            continue
        order, via = (fixed or {}).get(circuit.circuit_id, (None, ()))
        try:
            stops, path, via_nodes = router.path(circuit, order, via)
        except NoRoute as error:
            issues.append(
                Issue(
                    code=ErrorCode.NO_ROUTE.value,
                    severity=Severity.ERROR,
                    message=f"Không đi được tuyến mạch '{circuit.name}': {error}.",
                    entity_type="circuit",
                    entity_id=circuit.circuit_id,
                    data={
                        "panel_id": circuit.panel_id,
                        "riser_id": (riser_of or {}).get(circuit.circuit_id),
                    },
                )
            )
            continue
        notes = [
            f"Điểm via ({p.x:.3f}, {p.y:.3f}, {p.z:.3f}) bắt vào nút đồ thị "
            f"({n[0]:.3f}, {n[1]:.3f}, {n[2]:.3f}), lệch {_manhattan(n, (p.x, p.y, p.z)):.3f} m"
            for p, n in zip(via, via_nodes, strict=True)
            if _manhattan(n, (p.x, p.y, p.z)) > 10.0**-COORD_DECIMALS
        ]
        planned[route_id("circuit", circuit.circuit_id)] = (circuit, stops, path, via_nodes, notes)
    plan = plan_containments(
        graph.graph,
        graph.revision,
        {rid: item[2] for rid, item in planned.items()},
        min_circuits,
    )
    routes = [
        kept[circuit.circuit_id].refreshed(graph.graph, plan.edge_containments[rid])
        if circuit.circuit_id in kept
        else router.route(circuit, stops, path, plan.edge_containments[rid], via_nodes, notes)
        for rid, (circuit, stops, path, via_nodes, notes) in planned.items()
    ]
    return routes, plan.runs, issues
