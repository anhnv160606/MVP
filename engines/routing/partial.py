"""M36 — đi lại từng tuyến (docs/agent-flow.md §4.2, §4.5 cách B). Hàm thuần.

1. ``changed_routes``: tuyến có đầu vào riêng đổi, tuyến mới, tuyến kỹ sư/AI vừa sửa → phải đi lại.
2. Đồ thị dựng với đường lưới của các tuyến còn lại (``RoutingModel.kept_points``).
3. ``reroute``: tuyến còn lại phải nằm trọn trên đồ thị đó và qua đúng tủ, thiết bị; không thì cũng đi
   lại, kèm lý do. Ống/máng gom lại cho cả nhà.

Tuyến không đi được → ``NO_ROUTE`` cho riêng nó, tuyến khác không mất.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field

from contracts.common import Issue
from contracts.panels import Circuit, Feeder, Panel
from contracts.placement import PlacedDevice
from contracts.playbook import DesignParameter
from contracts.routing import ContainmentRun, RiserCandidate, Route
from engines.routing.graph import Node, RoutingGraph, panel_node
from engines.routing.router import (
    CIRCUIT_ALLOWANCE_PARAMETERS,
    FixedOrder,
    KeptRoute,
    allowance_parameters,
    circuit_fingerprint,
    feeder_fingerprint,
    path_on_graph,
    route_circuits,
    route_feeders,
    route_points,
)
from engines.routing.run import routable_circuits

OwnerKey = tuple[str, str]  # (owner_type, owner_id)

NEW = "tuyến mới"
OWN_INPUT = "vị trí tủ, thiết bị hoặc danh sách thiết bị của tuyến thay đổi"
EDITED = "tuyến vừa được sửa"
OFF_GRAPH = "đường cũ không còn đi được"


def owner_key(route: Route) -> OwnerKey:
    return (route.owner_type, route.owner_id)


@dataclass(frozen=True)
class PartialRouting:
    routes: list[Route]
    containments: list[ContainmentRun]
    issues: list[Issue]
    reasons: dict[OwnerKey, str] = field(default_factory=dict)  # tuyến đã đi lại → lý do


def changed_routes(
    base_revision: str,
    feeders: Sequence[Feeder],
    circuits: Sequence[Circuit],
    panels: Sequence[Panel],
    devices: Sequence[PlacedDevice],
    parameters: Sequence[DesignParameter],
    previous: Sequence[Route],
) -> dict[OwnerKey, str]:
    """Tuyến phải đi lại vì đầu vào riêng của nó khác lúc tuyến được sinh."""
    before = {owner_key(r): r for r in previous}
    nodes = {p.panel_id: n for p in panels if (n := panel_node(p)) is not None}
    by_id = {d.device_id: d for d in devices}
    feeder_allowance = allowance_parameters(parameters)
    circuit_allowance = allowance_parameters(parameters, CIRCUIT_ALLOWANCE_PARAMETERS)
    reasons: dict[OwnerKey, str] = {}

    def compare(key: OwnerKey, fingerprint: str) -> None:
        if fingerprint != before[key].meta.inputs_fingerprint:
            reasons[key] = OWN_INPUT

    for feeder in feeders:
        key = ("feeder", feeder.feeder_id)
        if key not in before:
            reasons[key] = NEW
            continue
        riser_id = before[key].riser_id
        compare(key, feeder_fingerprint(base_revision, feeder, nodes, riser_id, feeder_allowance))
    for circuit in routable_circuits(circuits):
        key = ("circuit", circuit.circuit_id)
        if key not in before:
            reasons[key] = NEW
            continue
        compare(key, circuit_fingerprint(base_revision, circuit, nodes, by_id, circuit_allowance))
    return reasons


def kept_points(previous: Sequence[Route], reasons: Mapping[OwnerKey, str]) -> list[Node]:
    """Điểm của các tuyến giữ lại. Chỉ lấy từ bản nháp nguồn nên không tích tụ qua nhiều lần sửa."""
    return sorted({p for r in previous if owner_key(r) not in reasons for p in route_points(r)})


def _ends_match(graph: RoutingGraph, route: Route, path: Sequence[Node]) -> bool:
    ends = [route.from_panel_id, *(route.stops if route.owner_type == "feeder" else ())]
    if any(e is not None and graph.panel_nodes.get(e) not in (path[0], path[-1]) for e in ends):
        return False
    if route.owner_type == "feeder":
        return True
    on_path = set(path)
    return all(graph.device_nodes.get(d) in on_path for d in route.stops)


def reroute(
    graph: RoutingGraph,
    *,
    feeders: Sequence[Feeder],
    circuits: Sequence[Circuit],
    devices: Sequence[PlacedDevice],
    parameters: Sequence[DesignParameter],
    previous: Sequence[Route],
    reasons: Mapping[OwnerKey, str],
    feeder_risers: Mapping[str, str | None],
    circuit_risers: Mapping[str, str],
    risers: Mapping[str, RiserCandidate],
    fixed: Mapping[str, FixedOrder] | None = None,
    only: Collection[OwnerKey] | None = None,
) -> PartialRouting:
    """``feeder_risers``, ``circuit_risers``: trục cho tuyến phải đi lại. ``only``: giới hạn tập tuyến."""
    reasons = dict(reasons)
    kept: dict[OwnerKey, KeptRoute] = {}
    for route in previous:
        key = owner_key(route)
        if key in reasons:
            continue
        path = path_on_graph(graph.graph, route)
        if path is None or not _ends_match(graph, route, path):
            reasons[key] = OFF_GRAPH
        else:
            kept[key] = KeptRoute(route, path)

    routes: list[Route] = []
    runs: list[ContainmentRun] = []
    issues: list[Issue] = []
    groups: dict[str | None, list[Feeder]] = {}
    for feeder in feeders:
        key = ("feeder", feeder.feeder_id)
        if only is not None and key not in only:
            continue
        riser_id = kept[key].route.riser_id if key in kept else feeder_risers.get(key[1])
        groups.setdefault(riser_id, []).append(feeder)
    for riser_id, members in sorted(groups.items(), key=lambda kv: kv[0] or ""):
        result = route_feeders(
            graph,
            risers.get(riser_id) if riser_id is not None else None,
            members,
            parameters,
            {k[1]: v for k, v in kept.items() if k[0] == "feeder"},
        )
        routes += result[0]
        runs += result[1]
        issues += result[2]
    chosen = [
        c for c in routable_circuits(circuits) if only is None or ("circuit", c.circuit_id) in only
    ]
    result = route_circuits(
        graph,
        chosen,
        devices,
        parameters,
        fixed,
        circuit_risers,
        {k[1]: v for k, v in kept.items() if k[0] == "circuit"},
    )
    current = {("feeder", f.feeder_id) for f in feeders}
    current |= {("circuit", c.circuit_id) for c in chosen}
    return PartialRouting(
        routes=[*routes, *result[0]],
        containments=[*runs, *result[1]],
        issues=[*issues, *result[2]],
        reasons={k: v for k, v in reasons.items() if k in current},
    )
