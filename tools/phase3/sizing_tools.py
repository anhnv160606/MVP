"""Tool sizing 3.3 ``sizing_assign_installation`` và 3.4 ``sizing_select_cable_protection`` (§12.6).

Bind với ``SizingWorkspace`` (panels + routing đã duyệt, snapshot playbook đã ghim); Agent chỉ
truyền id. Không ghi gì.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from contracts.common import Issue, Severity, ToolResult
from contracts.sizing import (
    AssignInstallationInput,
    AssignInstallationOutput,
    SelectCableProtectionInput,
    SelectCableProtectionOutput,
    SizingWorkspace,
)
from engines.circuits.common import PlaybookBlocked
from engines.sizing.cable import select_cable_protection
from engines.sizing.installation import assign_installation
from tools.phase3.routing_tools import blocked


def _status(issues: Sequence[Issue]) -> str:
    return "partial" if any(i.severity == Severity.ERROR for i in issues) else "ok"


class SizingTools:
    def __init__(self, workspace: SizingWorkspace):
        self.workspace = workspace

    def sizing_assign_installation(self, route_ids: list[str] | None = None) -> ToolResult[Any]:
        """Step 3.3: installation condition per route. For every segment map (zone, containment kind, containment install) to an IEC 60364-5-52 method via playbook phuong_phap_lap_dat, k_temperature from the zone ambient (quy_tac_tuyen_day) and he_so_hieu_chinh_nhiet_do, k_grouping from the number of loaded circuits sharing the containment there (he_so_nhom_mach). The segment with the smallest k_total governs. route_ids=None = all routes. Missing playbook rows give PLAYBOOK_MISSING_DATA (route skipped)."""
        request = AssignInstallationInput(route_ids=route_ids)
        try:
            conditions, issues = assign_installation(self.workspace, request.route_ids)
        except PlaybookBlocked as error:
            return blocked(error)
        return ToolResult[AssignInstallationOutput](
            status=_status(issues),
            data=AssignInstallationOutput(conditions=conditions),
            issues=issues,
        )

    def sizing_select_cable_protection(
        self,
        owner_ids: list[str] | None = None,
        min_phase_mm2_override: dict[str, float] | None = None,
    ) -> ToolResult[Any]:
        """Step 3.4: for each feeder/branch circuit (owner_ids=None = all routed, non-spare) pick the smallest protective device In >= max(Ib, rule min_in_a) from catalog thiet_bi_dong_cat, then the smallest cable section whose tabulated Iz (kha_nang_mang_dong_cap) >= In / k_total and >= the rule minimum section; checks Ib <= In <= Iz and I2 <= 1.45 Iz. Voltage drop and short circuit are not computed yet (ok=false, zeros). Missing ampacity table/catalog gives PLAYBOOK_MISSING_DATA; nothing large enough gives OVERLOAD_COORDINATION_FAILED."""
        request = SelectCableProtectionInput(
            owner_ids=owner_ids, min_phase_mm2_override=min_phase_mm2_override or {}
        )
        try:
            lines, issues = select_cable_protection(
                self.workspace,
                owner_ids=request.owner_ids,
                min_phase_mm2_override=request.min_phase_mm2_override,
            )
        except PlaybookBlocked as error:
            return blocked(error)
        return ToolResult[SelectCableProtectionOutput](
            status=_status(issues), data=SelectCableProtectionOutput(lines=lines), issues=issues
        )

    def tools(self) -> list[Any]:
        return [self.sizing_assign_installation, self.sizing_select_cable_protection]
