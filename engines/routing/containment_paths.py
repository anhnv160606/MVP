"""Gán ống/máng cho tuyến mạch nhánh (docs/architecture.md §12.4 ``routing_route_circuits`` bước 4).

Engine thuần trên đường nút của các route trong ``RoutingGraph`` (§12.3):

- Mặc định mỗi mạch một ống luồn riêng (``conduit``) dọc tuyến. Ống riêng được cắt thành các
  ``ContainmentRun`` liên tục có cùng ``install`` (suy từ zone của cạnh, ``INSTALL_BY_ZONE``).
- Cạnh zone ``ceiling`` hoặc ``shaft`` có ≥ ``SO_MACH_TOI_THIEU_DUNG_MANG`` route khác nhau đi chung
  → gom thành máng dùng chung (``ceiling`` → ``tray``/``above_ceiling``, ``shaft`` → ``trunking``/
  ``in_shaft``). Máng cắt thành chuỗi đơn (polyline) tại nút rẽ nhánh, nơi đổi zone hoặc đổi tập
  route đi chung, nên mỗi máng chứa đúng các route đi qua nó. Phần route tách khỏi máng đi ống riêng.

Ngưỡng gom máng lấy từ playbook; bảng zone → (kind, install) chỉ là quy ước mô hình hóa.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import networkx as nx

from contracts.common import EntityMeta, Point3, canonical_hash
from contracts.playbook import DesignParameter
from contracts.routing import ContainmentRun
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter
from engines.routing.graph import Node

CONTAINMENT_NAMESPACE = uuid.UUID("3c7e9a1b-5d2f-4e8a-b6c4-0f1d2e3a4b5c")
TRAY_MIN_CIRCUITS = "SO_MACH_TOI_THIEU_DUNG_MANG"

# zone dùng chung → (kind, install) của máng
SHARED_ZONES: dict[str, tuple[str, str]] = {
    "ceiling": ("tray", "above_ceiling"),
    "shaft": ("trunking", "in_shaft"),
}
# zone → install của ống riêng
INSTALL_BY_ZONE: dict[str, str] = {
    "ceiling": "above_ceiling",
    "wall_chase": "embedded_wall",
    "wall_horizontal": "embedded_wall",
    "floor_screed": "embedded_floor",
    "shaft": "in_shaft",
    "panel_entry": "embedded_wall",
    "device_entry": "above_ceiling",
}

EdgeKey = tuple[Node, Node]


def edge_key(a: Node, b: Node) -> EdgeKey:
    return (a, b) if a <= b else (b, a)


def tray_min_circuits(parameters: Sequence[DesignParameter]) -> int:
    value = num_parameter(parameters, TRAY_MIN_CIRCUITS)
    if value is None or value < 1:
        raise PlaybookBlocked(
            [missing_parameter(TRAY_MIN_CIRCUITS, "Thiếu số mạch tối thiểu để gom máng")]
        )
    return int(value)


def shared_containment_id(edges: Sequence[EdgeKey]) -> str:
    first, last = edges[0], edges[-1]
    return str(uuid.uuid5(CONTAINMENT_NAMESPACE, f"shared:{first}:{last}:{len(edges)}"))


def conduit_piece_id(owner_route_id: str, index: int) -> str:
    return str(uuid.uuid5(CONTAINMENT_NAMESPACE, f"conduit:{owner_route_id}:{index}"))


def compact(points: Sequence[Node]) -> list[Node]:
    """Bỏ điểm giữa của ba điểm thẳng hàng cùng chiều (giữ điểm quay đầu)."""
    result: list[Node] = []
    for point in points:
        if result and result[-1] == point:
            continue
        if len(result) >= 2:
            a, b = result[-2], result[-1]
            d1 = tuple(b[k] - a[k] for k in range(3))
            d2 = tuple(point[k] - b[k] for k in range(3))
            cross = (
                d1[1] * d2[2] - d1[2] * d2[1],
                d1[2] * d2[0] - d1[0] * d2[2],
                d1[0] * d2[1] - d1[1] * d2[0],
            )
            dot = sum(d1[k] * d2[k] for k in range(3))
            if all(abs(c) < 1e-12 for c in cross) and dot > 0:
                result[-1] = point
                continue
        result.append(point)
    return result


def _point(node: Node) -> Point3:
    return Point3(x=node[0], y=node[1], z=node[2])


@dataclass
class ContainmentPlan:
    runs: list[ContainmentRun]
    edge_containments: dict[str, list[str]]  # route_id → containment_id của từng cạnh path


class _Planner:
    def __init__(self, graph: nx.Graph, revision: str, min_circuits: int):
        self.g = graph
        self.revision = revision
        self.min_circuits = min_circuits

    def _meta(self, payload: object) -> EntityMeta:
        fingerprint = canonical_hash({"routing_graph_revision": self.revision, "run": payload})
        return EntityMeta(origin="rule", inputs_fingerprint=fingerprint, updated_in_version=1)

    def _run(
        self, cid: str, kind: str, install: str, nodes: Sequence[Node], route_ids: Sequence[str]
    ) -> ContainmentRun:
        path = compact(nodes)
        storey_id = self.g.edges[nodes[0], nodes[1]]["storey_id"]
        payload = {
            "id": cid,
            "kind": kind,
            "install": install,
            "path": [list(n) for n in path],
            "route_ids": sorted(route_ids),
        }
        return ContainmentRun(
            containment_id=cid,
            kind=kind,
            install=install,
            path=[_point(n) for n in path],
            storey_id=storey_id,
            route_ids=sorted(route_ids),
            meta=self._meta(payload),
        )

    # --- máng dùng chung -------------------------------------------------------------

    def _shared(
        self, paths: Mapping[str, Sequence[Node]]
    ) -> tuple[list[ContainmentRun], dict[EdgeKey, str]]:
        usage: dict[EdgeKey, set[str]] = {}
        for rid, path in paths.items():
            for a, b in zip(path, path[1:], strict=False):
                if self.g.edges[a, b]["zone"] in SHARED_ZONES:
                    usage.setdefault(edge_key(a, b), set()).add(rid)
        trays = {e: frozenset(r) for e, r in usage.items() if len(r) >= self.min_circuits}
        tray_graph = nx.Graph()
        tray_graph.add_edges_from(trays)

        def signature(e: EdgeKey) -> tuple[str, frozenset[str]]:
            return self.g.edges[e]["zone"], trays[e]

        def is_break(node: Node) -> bool:
            incident = [edge_key(node, n) for n in tray_graph.neighbors(node)]
            return len(incident) != 2 or signature(incident[0]) != signature(incident[1])

        seen: set[EdgeKey] = set()
        chains: list[list[Node]] = []
        starts = sorted(n for n in tray_graph.nodes if is_break(n))
        # chuỗi bắt đầu từ nút ngắt; vòng kín (không có nút ngắt) bắt đầu từ nút nhỏ nhất
        for start in [*starts, *sorted(tray_graph.nodes)]:
            for nxt in sorted(tray_graph.neighbors(start)):
                if edge_key(start, nxt) in seen:
                    continue
                chain = [start, nxt]
                seen.add(edge_key(start, nxt))
                while not is_break(chain[-1]):
                    options = [
                        n
                        for n in sorted(tray_graph.neighbors(chain[-1]))
                        if edge_key(chain[-1], n) not in seen
                    ]
                    if not options:
                        break
                    seen.add(edge_key(chain[-1], options[0]))
                    chain.append(options[0])
                chains.append(chain)
        runs: list[ContainmentRun] = []
        edge_to_run: dict[EdgeKey, str] = {}
        for chain in chains:
            edges = [edge_key(a, b) for a, b in zip(chain, chain[1:], strict=False)]
            cid = shared_containment_id(edges)
            zone, route_ids = signature(edges[0])
            kind, install = SHARED_ZONES[zone]
            runs.append(self._run(cid, kind, install, chain, sorted(route_ids)))
            for e in edges:
                edge_to_run[e] = cid
        return runs, edge_to_run

    # --- ống riêng -------------------------------------------------------------------

    def plan(self, paths: Mapping[str, Sequence[Node]]) -> ContainmentPlan:
        runs, edge_to_run = self._shared(paths)
        return self._conduits(paths, runs, edge_to_run)

    def riser(
        self, paths: Mapping[str, Sequence[Node]], riser_cid: str
    ) -> tuple[list[ContainmentRun], dict[EdgeKey, str]]:
        """Một máng/trunking chung cho mọi cạnh trục đứng (``kind="riser"``) của các feeder."""
        usage: dict[EdgeKey, set[str]] = {}
        for rid, path in paths.items():
            for a, b in zip(path, path[1:], strict=False):
                if self.g.edges[a, b]["kind"] == "riser":
                    usage.setdefault(edge_key(a, b), set()).add(rid)
        if not usage:
            return [], {}
        nodes = sorted({n for e in usage for n in e}, key=lambda n: (n[2], n))
        zone = self.g.edges[next(iter(sorted(usage)))]["zone"]
        kind, install = SHARED_ZONES.get(zone, ("trunking", INSTALL_BY_ZONE[zone]))
        route_ids = sorted({r for ids in usage.values() for r in ids})
        lowest = min(usage, key=lambda e: (min(e[0][2], e[1][2]), e))
        run = self._run(riser_cid, kind, install, [lowest[0], lowest[1]], route_ids)
        path = compact(nodes)
        run = run.model_copy(
            update={
                "path": [_point(n) for n in path],
                "meta": self._meta(
                    {"id": riser_cid, "path": [list(n) for n in path], "route_ids": route_ids}
                ),
            }
        )
        return [run], {e: riser_cid for e in usage}

    def _conduits(
        self,
        paths: Mapping[str, Sequence[Node]],
        runs: list[ContainmentRun],
        edge_to_run: Mapping[EdgeKey, str],
    ) -> ContainmentPlan:
        assigned: dict[str, list[str]] = {}
        for rid in sorted(paths):
            path = paths[rid]
            ids: list[str] = []
            piece: list[Node] = []
            piece_install: str | None = None
            index = 0

            def close() -> None:
                nonlocal piece, index, piece_install
                if len(piece) >= 2 and piece_install is not None:
                    cid = conduit_piece_id(rid, index)
                    runs.append(self._run(cid, "conduit", piece_install, piece, [rid]))
                    index += 1
                piece, piece_install = [], None

            for a, b in zip(path, path[1:], strict=False):
                shared = edge_to_run.get(edge_key(a, b))
                if shared is not None:
                    close()
                    ids.append(shared)
                    continue
                install = INSTALL_BY_ZONE[self.g.edges[a, b]["zone"]]
                if install != piece_install:
                    close()
                    piece, piece_install = [a], install
                piece.append(b)
                ids.append(conduit_piece_id(rid, index))
            close()
            assigned[rid] = ids
        runs.sort(key=lambda r: (r.kind == "conduit", r.containment_id))
        return ContainmentPlan(runs=runs, edge_containments=assigned)


def plan_feeder_containments(
    graph: nx.Graph,
    revision: str,
    paths: Mapping[str, Sequence[Node]],
    riser_cid: str | None,
) -> ContainmentPlan:
    """Ống/máng cho feeder (§12.4 ``routing_route_feeders``): các feeder cùng trục đi chung một
    run trong trục (``riser_cid``); phần còn lại mỗi feeder một ống riêng, cắt theo ``install``."""
    planner = _Planner(graph, revision, 1)
    runs, edge_to_run = planner.riser(paths, riser_cid) if riser_cid else ([], {})
    return planner._conduits(paths, runs, edge_to_run)


def plan_containments(
    graph: nx.Graph,
    revision: str,
    paths: Mapping[str, Sequence[Node]],
    min_circuits: int,
) -> ContainmentPlan:
    """Ống/máng cho các route (route_id → đường nút). Tất định theo đầu vào."""
    return _Planner(graph, revision, min_circuits).plan(paths)
