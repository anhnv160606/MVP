"""Tool Phase 2 (docs/architecture.md §11.4): ``panel_propose_circuits``, ``panel_calc_currents``,
``panel_balance_phases``, ``panel_group_rcd``.

Tool bind với ``PanelDesignContext`` đã ghim; chỉ bọc engine thuần thành ``ToolResult``.
"""

from __future__ import annotations

from typing import Literal

from contracts.common import ErrorCode, Issue, MissingData, Severity, ToolResult
from contracts.panels import (
    BalancePhasesInput,
    BalancePhasesOutput,
    CalcCurrentsInput,
    CalcCurrentsOutput,
    Circuit,
    Feeder,
    GroupRcdInput,
    GroupRcdOutput,
    Panel,
    PanelDesignContext,
    ProposeCircuitsInput,
    ProposeCircuitsOutput,
)
from engines.circuits.common import PlaybookBlocked
from engines.circuits.currents import calc_currents
from engines.circuits.phase_balance import balance_phases
from engines.circuits.proposer import propose_circuits
from engines.circuits.rcd_groups import group_rcd


def _status(missing: list[MissingData], issues: list[Issue]) -> Literal["ok", "partial"]:
    return "partial" if missing or any(i.severity == Severity.ERROR for i in issues) else "ok"


class PanelCircuitTools:
    def __init__(self, context: PanelDesignContext):
        self.context = context

    def panel_propose_circuits(
        self,
        panels: list[Panel],
        storey_to_panel: dict[str, str],
        circuit_group_to_panel: dict[str, str] | None = None,
        device_ids: list[str] | None = None,
    ) -> ToolResult[ProposeCircuitsOutput]:
        """Deterministic circuit proposal for the chosen topology: dedicated circuits per dedicated/3-phase device, the rest grouped by (panel, circuit_group) and split by max_points/max_p_w keeping rooms together; switches follow their lights; spare circuits per panel. circuit_group_to_panel maps service-panel groups. Edit the result before saving."""
        request = ProposeCircuitsInput(
            panels=panels,
            storey_to_panel=storey_to_panel,
            circuit_group_to_panel=circuit_group_to_panel or {},
            device_ids=device_ids,
        )
        output, missing, issues = propose_circuits(self.context, request)
        return ToolResult[ProposeCircuitsOutput](
            status=_status(missing, issues),
            data=output,
            issues=issues,
            missing_data=missing,
        )

    def panel_calc_currents(
        self, circuits: list[Circuit], feeders: list[Feeder], panels: list[Panel]
    ) -> ToolResult[CalcCurrentsOutput]:
        """Fill installed/demand power, power factor and design current Ib of circuits and feeders (bottom-up, simultaneity factor per panel from playbook). Missing data gives null values and status=partial."""
        request = CalcCurrentsInput(circuits=circuits, feeders=feeders, panels=panels)
        output, missing = calc_currents(self.context, request)
        return ToolResult[CalcCurrentsOutput](
            status="partial" if missing else "ok", data=output, missing_data=missing
        )

    def panel_balance_phases(
        self, circuits: list[Circuit], panels: list[Panel], feeders: list[Feeder]
    ) -> ToolResult[BalancePhasesOutput]:
        """Assign phases: single-phase supply → all L1; three-phase panels use greedy descending balancing; circuits whose 'phases' field is locked are kept. Reports PHASE_UNBALANCED above LECH_PHA_MAX_PCT."""
        request = BalancePhasesInput(circuits=circuits, panels=panels, feeders=feeders)
        output, missing, issues = balance_phases(self.context, request)
        return ToolResult[BalancePhasesOutput](
            status=_status(missing, issues),
            data=output,
            issues=issues,
            missing_data=missing,
        )

    def panel_group_rcd(
        self, circuits: list[Circuit], panels: list[Panel]
    ) -> ToolResult[GroupRcdOutput]:
        """Group circuits that require residual-current protection (per RcdRule by circuit_group and space type) into shared RCCB groups (max SO_MACH_TOI_DA_MOI_RCCB circuits) or per-circuit RCBOs; fills rcd_group_id."""
        request = GroupRcdInput(circuits=circuits, panels=panels)
        try:
            output, notes = group_rcd(self.context, request)
        except PlaybookBlocked as blocked:
            issues = [
                Issue(
                    code=ErrorCode.PLAYBOOK_MISSING_DATA.value,
                    severity=Severity.ERROR,
                    message=f"Playbook thiếu dữ liệu: {item.reason}",
                    entity_type=item.entity_type,
                    entity_id=item.entity_id,
                )
                for item in blocked.missing
            ]
            return ToolResult[GroupRcdOutput](
                status="blocked", issues=issues, missing_data=blocked.missing
            )
        return ToolResult[GroupRcdOutput](status="ok", data=output, assumptions=notes)
