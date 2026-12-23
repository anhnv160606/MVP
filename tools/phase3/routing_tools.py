"""Tool Phase 3 ``routing_list_riser_candidates``, ``routing_route_feeders`` và
``routing_route_circuits`` (§12.4).

Bind với ``BuildingReader`` của working model, snapshot playbook đã ghim, thiết bị/tủ/feeder đã
duyệt và hash các layer đầu vào. Không ghi gì; Agent chọn trục từ danh sách ứng viên rồi gọi
``routing_route_feeders(riser_id)``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from contracts.common import ErrorCode, Issue, Severity, ToolResult
from contracts.panels import Circuit, Feeder, Panel
from contracts.placement import PlacedDevice
from contracts.playbook import PlaybookSnapshot
from contracts.routing import (
    ListRiserInput,
    ListRiserOutput,
    RiserCandidate,
    RiserCheck,
    Route,
    RouteCircuitsInput,
    RouteCircuitsOutput,
    RouteFeedersInput,
    RouteFeedersOutput,
)
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import GraphCache, RoutingGraph, RoutingModel, build_routing_graph
from engines.routing.risers import check_riser_point, list_riser_candidates
from engines.routing.router import route_circuits, route_feeders
from ifc_engine.reader import BuildingReader
from tools.phase3.routing_graph import routing_model


def blocked(error: PlaybookBlocked) -> ToolResult[Any]:
    return ToolResult[Any](
        status="blocked",
        issues=[
            Issue(
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                severity=Severity.ERROR,
                message=f"Playbook thiếu dữ liệu: {item.reason}",
                entity_type=item.entity_type,
                entity_id=item.entity_id,
            )
            for item in error.missing
        ],
        missing_data=error.missing,
    )


def _status(issues: Sequence[Issue]) -> str:
    return "partial" if any(i.severity == Severity.ERROR for i in issues) else "ok"


class RoutingTools:
    def __init__(
        self,
        reader: BuildingReader | None,
        snapshot: PlaybookSnapshot,
        devices: Sequence[PlacedDevice] = (),
        panels: Sequence[Panel] = (),
        feeders: Sequence[Feeder] = (),
        circuits: Sequence[Circuit] = (),
        routes: Sequence[Route] = (),
        layer_hashes: Mapping[str, str] | None = None,
        cache: GraphCache | None = None,
        model: RoutingModel | None = None,
    ):
        """``model``: mô hình (chưa có trục) dựng sẵn cho đúng nguồn này; có thì không cần ``reader``."""
        self.reader = reader
        self.snapshot = snapshot
        self.devices = list(devices)
        self.panels = list(panels)
        self.feeders = list(feeders)
        self.circuits = list(circuits)
        self.routes = list(routes)
        self.layer_hashes = dict(layer_hashes or {})
        self.cache = cache if cache is not None else GraphCache()
        self._model = model

    def base_model(self) -> RoutingModel:
        """Hình học + thiết bị + tủ đã ghim, chưa có trục. Đọc IFC một lần."""
        if self._model is None:
            if self.reader is None:
                raise ValueError("Thiếu BuildingReader để dựng mô hình đi tuyến")
            self._model = routing_model(
                self.reader, self.devices, self.panels, (), self.layer_hashes
            )
        return self._model

    @property
    def _parameters(self) -> list[Any]:
        return list(self.snapshot.parameters.values())

    def graph(self, risers: Sequence[RiserCandidate] = ()) -> RoutingGraph:
        """Đồ thị đi tuyến của working model đã ghim (+ trục đã chọn), cache theo revision."""
        return build_routing_graph(
            replace(self.base_model(), risers=list(risers)),
            self._parameters,
            self.snapshot.routing_rules,
            self.cache,
        )

    def _candidates(self, max_candidates: int | None) -> tuple[list[RiserCandidate], list[Issue]]:
        return list_riser_candidates(
            self.base_model(), self._parameters, self.snapshot.routing_rules, max_candidates
        )

    def check_riser_point(self, x_m: float, y_m: float) -> RiserCheck:
        """M24: điểm kỹ sư tự đặt trục. Không phải tool của host AI (không có trong ``tools()``)."""
        return check_riser_point(
            self.base_model(), self._parameters, self.snapshot.routing_rules, x_m, y_m
        )

    def routing_list_riser_candidates(self, max_candidates: int = 5) -> ToolResult[Any]:
        """List vertical riser candidates through >= 2 storeys: shaft spaces (space_type from playbook object rules), internal walls of stair spaces, and internal walls stacked in line across consecutive storeys. Score = sum of XY Manhattan distances from the riser axis to all placed panels + rule penalty (riser height x zone cost from quy_tac_tuyen_day); lower is better, candidates missing a panel storey rank last. Pick one riser_id for routing_route_feeders."""
        request = ListRiserInput(max_candidates=max_candidates)
        try:
            candidates, issues = self._candidates(request.max_candidates)
        except PlaybookBlocked as error:
            return blocked(error)
        return ToolResult[ListRiserOutput](
            status="ok", data=ListRiserOutput(candidates=candidates), issues=issues
        )

    def routing_route_feeders(
        self, riser_id: str, feeder_ids: list[str] | None = None
    ) -> ToolResult[Any]:
        """Route feeders (panel -> panel) on the orthogonal routing graph: shortest path (A*) from the upstream panel to the chosen riser foot, up/down the riser, then to the downstream panel; feeders on one storey go direct. All feeders share one containment inside the riser. A feeder with no path gets NO_ROUTE (no route returned). riser_id must come from routing_list_riser_candidates; feeder_ids=None routes all feeders."""
        request = RouteFeedersInput(riser_id=riser_id, feeder_ids=feeder_ids)
        known = {f.feeder_id: f for f in self.feeders}
        selected = request.feeder_ids if request.feeder_ids is not None else sorted(known)
        unknown = [fid for fid in selected if fid not in known]
        if unknown:
            raise ValueError(f"feeder_id không có trong phương án tủ đã duyệt: {unknown}")
        try:
            candidates, _issues = self._candidates(None)
            riser = next((c for c in candidates if c.riser_id == request.riser_id), None)
            if riser is None:
                raise ValueError(
                    f"riser_id '{request.riser_id}' không có trong routing_list_riser_candidates"
                )
            graph = self.graph([riser])
            routes, containments, issues = route_feeders(
                graph, riser, [known[fid] for fid in selected], self._parameters
            )
        except PlaybookBlocked as error:
            return blocked(error)
        return ToolResult[RouteFeedersOutput](
            status=_status(issues),
            data=RouteFeedersOutput(routes=routes, containments=containments, issues=issues),
            issues=issues,
        )

    def _locked_circuits(self) -> set[str]:
        return {
            r.owner_id for r in self.routes if r.owner_type == "circuit" and r.meta.locked_fields
        }

    def routing_route_circuits(self, circuit_ids: list[str] | None = None) -> ToolResult[Any]:
        """Route branch circuits on the orthogonal routing graph: stop order by nearest neighbour from the panel improved with 2-opt over shortest-path distances, each switch placed right before the lights it controls; path = panel -> stop1 -> stop2 ... with down/up wall drops counted twice; length allowance = panel end + n_stops x device end + % (playbook). Each circuit gets its own conduit; ceiling/shaft stretches shared by >= SO_MACH_TOI_THIEU_DUNG_MANG circuits become a shared tray/trunking. A circuit with no path gets NO_ROUTE (no route). circuit_ids=None routes all non-spare circuits whose route is not locked."""
        request = RouteCircuitsInput(circuit_ids=circuit_ids)
        known = {c.circuit_id: c for c in self.circuits}
        if request.circuit_ids is None:
            locked = self._locked_circuits()
            selected = sorted(
                cid
                for cid, c in known.items()
                if c.kind != "spare" and c.device_ids and cid not in locked
            )
        else:
            selected = list(dict.fromkeys(request.circuit_ids))
        unknown = [cid for cid in selected if cid not in known]
        if unknown:
            raise ValueError(f"circuit_id không có trong phương án tủ đã duyệt: {unknown}")
        try:
            graph = self.graph(())
            routes, containments, issues = route_circuits(
                graph, [known[cid] for cid in selected], self.devices, self._parameters
            )
        except PlaybookBlocked as error:
            return blocked(error)
        return ToolResult[RouteCircuitsOutput](
            status=_status(issues),
            data=RouteCircuitsOutput(routes=routes, containments=containments, issues=issues),
            issues=issues,
        )

    def tools(self) -> list[Any]:
        return [
            self.routing_list_riser_candidates,
            self.routing_route_feeders,
            self.routing_route_circuits,
        ]
