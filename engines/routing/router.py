"""Đi tuyến feeder (docs/architecture.md §12.4 ``routing_route_feeders``).

Engine thuần trên ``RoutingGraph`` (§12.3) đã dựng với trục đứng Agent chọn. Mỗi feeder: đường
ngắn nhất A* (heuristic Manhattan nhân hệ số chi phí nhỏ nhất của đồ thị → chấp nhận được) từ tủ
cấp trên → chân trục (nút trục tại tầng tủ trên) → dọc trục qua các nút trục liên tiếp → nút trục
tầng tủ dưới → tủ cấp dưới. Feeder hai đầu cùng tầng đi thẳng, không qua trục.

Mọi đoạn đứng trong trục (cạnh ``kind="riser"``) của mọi feeder dùng chung một
``containment_id`` (``riser_containment_id(riser_id)``, máng/trunking trong trục); phần còn lại
của mỗi feeder đi ống riêng ``conduit_containment_id(route_id)``.

Chiều dài dự phòng: ``2 × DU_PHONG_DAU_TU_M`` (hai đầu đều là tủ) +
``length_geometric_m × DU_PHONG_CHIEU_DAI_PCT / 100`` — tham số từ playbook.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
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
from contracts.panels import Feeder
from contracts.playbook import DesignParameter
from contracts.routing import RiserCandidate, Route, RouteSegment
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter
from engines.routing.graph import COORD_DECIMALS, Node, RoutingGraph

ROUTE_NAMESPACE = uuid.UUID("8a4d2c6e-1f3b-5a7d-9c2e-4b6f8d0a1c37")
PANEL_END_ALLOWANCE = "DU_PHONG_DAU_TU_M"
LENGTH_ALLOWANCE_PCT = "DU_PHONG_CHIEU_DAI_PCT"
ALLOWANCE_PARAMETERS = (PANEL_END_ALLOWANCE, LENGTH_ALLOWANCE_PCT)


class NoRoute(Exception):
    """Không tìm được đường cho một feeder (→ issue ``NO_ROUTE``)."""


def route_id(owner_type: str, owner_id: str) -> str:
    return str(uuid.uuid5(ROUTE_NAMESPACE, f"route:{owner_type}:{owner_id}"))


def riser_containment_id(riser_id: str) -> str:
    return str(uuid.uuid5(ROUTE_NAMESPACE, f"containment:riser:{riser_id}"))


def conduit_containment_id(owner_route_id: str) -> str:
    return str(uuid.uuid5(ROUTE_NAMESPACE, f"containment:route:{owner_route_id}"))


def allowance_parameters(parameters: Sequence[DesignParameter]) -> dict[str, float]:
    values: dict[str, float] = {}
    missing: list[MissingData] = []
    for code in ALLOWANCE_PARAMETERS:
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

    def segments(self, rid: str, path: list[Node]) -> list[RouteSegment]:
        g = self.graph.graph
        conduit = conduit_containment_id(rid)
        shared = riser_containment_id(self.riser.riser_id) if self.riser is not None else None
        runs: list[dict[str, Any]] = []
        for a, b in zip(path, path[1:], strict=False):
            data = g.edges[a, b]
            axis = next(k for k in range(3) if a[k] != b[k])
            containment = shared if data["kind"] == "riser" else conduit
            key = (
                axis,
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

    def route(self, feeder: Feeder) -> Route:
        if feeder.upstream_panel_id is None:
            raise NoRoute("điểm đấu nối nguồn chưa có trong đồ thị đi tuyến")
        nodes = self.graph.panel_nodes
        for panel_id in (feeder.upstream_panel_id, feeder.downstream_panel_id):
            if panel_id not in nodes or self.graph.graph.degree(nodes[panel_id]) == 0:
                raise NoRoute(f"tủ {panel_id} không nối được vào đồ thị đi tuyến")
        path, via_riser = self.path(
            nodes[feeder.upstream_panel_id], nodes[feeder.downstream_panel_id]
        )
        rid = route_id("feeder", feeder.feeder_id)
        segments = self.segments(rid, path)
        geometric = round(sum(s.length_m for s in segments), COORD_DECIMALS)
        allowance = round(
            2 * self.allowance[PANEL_END_ALLOWANCE]
            + geometric * self.allowance[LENGTH_ALLOWANCE_PCT] / 100,
            COORD_DECIMALS,
        )
        riser_id = self.riser.riser_id if via_riser and self.riser is not None else None
        fingerprint = canonical_hash(
            {
                "routing_graph_revision": self.graph.revision,
                "feeder": feeder.model_dump(mode="json", exclude={"meta"}),
                "riser_id": riser_id,
                "allowance": self.allowance,
            }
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
) -> tuple[list[Route], list[Issue]]:
    """Đi tuyến các feeder qua trục ``riser``. Thiếu tham số dự phòng → ``PlaybookBlocked``.

    Feeder không có đường → issue ``NO_ROUTE`` (error), không có route; feeder khác vẫn đi.
    """
    router = FeederRouter(graph, riser, parameters)
    routes: list[Route] = []
    issues: list[Issue] = []
    for feeder in sorted(feeders, key=lambda f: f.feeder_id):
        try:
            routes.append(router.route(feeder))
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
    return routes, issues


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
