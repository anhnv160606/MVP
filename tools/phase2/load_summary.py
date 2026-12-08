"""Tool Phase 2 (docs/architecture.md §11.4): ``panel_get_load_summary``, ``panel_suggest_topology``.

Tool bind với ``PanelDesignContext`` đã ghim; chỉ bọc engine thuần thành ``ToolResult``.
"""

from __future__ import annotations

from typing import Literal

from contracts.common import ErrorCode, Issue, Severity, ToolResult
from contracts.panels import (
    GroupBy,
    LoadSummaryInput,
    LoadSummaryOutput,
    PanelDesignContext,
    ServiceGroupSpec,
    SuggestTopologyInput,
    SuggestTopologyOutput,
)
from engines.load.summary import summarize_loads
from engines.topology.suggest import TopologyBlocked, suggest_topology


class PanelTopologyTools:
    def __init__(self, context: PanelDesignContext):
        self.context = context

    def panel_get_load_summary(
        self, group_by: list[GroupBy] | None = None
    ) -> ToolResult[LoadSummaryOutput]:
        """Installed/demand load (W), design current and weighted load centres of all supplied devices, grouped by storey/space/circuit_group/load_class. Missing p_w or demand_factor gives null totals and status=partial (never defaults to 1.0)."""
        request = LoadSummaryInput() if group_by is None else LoadSummaryInput(group_by=group_by)
        output, missing = summarize_loads(self.context, request.group_by)
        return ToolResult[LoadSummaryOutput](
            status="partial" if missing else "ok", data=output, missing_data=missing
        )

    def panel_suggest_topology(
        self,
        mode: Literal["centralized", "per_storey", "service_groups"],
        service_groups: list[ServiceGroupSpec] | None = None,
    ) -> ToolResult[SuggestTopologyOutput]:
        """Build one feeder-tree option (main/storey/service panels without location, feeders, storey_to_panel, metrics). Call several modes (centralized, per_storey, service_groups), compare metrics, choose one and record the reason."""
        request = SuggestTopologyInput(mode=mode, service_groups=service_groups or [])
        try:
            output, missing = suggest_topology(self.context, request)
        except TopologyBlocked as blocked:
            issues = [
                Issue(
                    code=ErrorCode.PLAYBOOK_MISSING_DATA.value,
                    severity=Severity.ERROR,
                    message=f"Playbook thiếu dữ liệu: {item.reason}",
                    entity_type=item.entity_type,
                    entity_id=item.entity_id,
                )
                for item in blocked.missing
                if item.source == "playbook"
            ]
            return ToolResult[SuggestTopologyOutput](
                status="blocked", issues=issues, missing_data=blocked.missing
            )
        return ToolResult[SuggestTopologyOutput](
            status="partial" if missing else "ok", data=output, missing_data=missing
        )
