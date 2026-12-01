"""Tool sizing 3.3–3.8 (§12.6): ``sizing_assign_installation``, ``sizing_select_cable_protection``,
``sizing_check_voltage_drop``, ``sizing_check_short_circuit``, ``sizing_select_rcd_and_cabinets``,
``sizing_size_containment``.

Bind với ``SizingWorkspace`` (panels + routing đã duyệt, snapshot playbook đã ghim); Agent chỉ
truyền id. Không ghi gì. 3.5/3.6 kiểm tra trên kết quả 3.4 mới của mọi tuyến (để cộng dồn từ nguồn),
chưa qua vòng lặp tăng tiết diện của ``run_sizing``. 3.7 chạy trên kết quả vòng lặp 3.3–3.6
(``run_sizing_loop``); 3.8 trên cáp cuối cùng của ``run_sizing`` (đã gồm CB feeder đổi ở 3.7).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from contracts.common import Issue, Severity, ToolResult
from contracts.sizing import (
    AssignInstallationInput,
    AssignInstallationOutput,
    CheckShortCircuitInput,
    CheckShortCircuitOutput,
    CheckVoltageDropInput,
    CheckVoltageDropOutput,
    SelectCableProtectionInput,
    SelectCableProtectionOutput,
    SelectRcdCabinetsInput,
    SelectRcdCabinetsOutput,
    SizeContainmentInput,
    SizeContainmentOutput,
    SizingWorkspace,
)
from engines.circuits.common import PlaybookBlocked
from engines.sizing.cabinet import select_rcd_and_cabinets
from engines.sizing.cable import select_cable_protection
from engines.sizing.containment import size_containment
from engines.sizing.installation import assign_installation
from engines.sizing.runner import attach_checks, run_sizing, run_sizing_loop
from engines.sizing.short_circuit import check_short_circuit
from engines.sizing.voltage_drop import check_voltage_drop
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

    def sizing_check_voltage_drop(self, owner_ids: list[str] | None = None) -> ToolResult[Any]:
        """Step 3.5: voltage drop of each feeder/branch circuit (owner_ids=None = all) on the step 3.4 selection, cumulative from the supply connection point (du_upstream = sum of the feeder chain). Limits: terminal class / circuit rule limit, else SUT_AP_MAX_CHIEU_SANG_PCT (lighting) or SUT_AP_MAX_KHAC_PCT. Failing lines get suggested_phase_mm2 = smallest section that passes (VOLTAGE_DROP_EXCEEDED) or null when even TIET_DIEN_TOI_DA_* is not enough (VOLTAGE_DROP_UNRESOLVABLE)."""
        request = CheckVoltageDropInput(owner_ids=owner_ids)
        try:
            lines, issues = select_cable_protection(self.workspace)
            results, vd_issues = check_voltage_drop(self.workspace, lines, request.owner_ids)
        except PlaybookBlocked as error:
            return blocked(error)
        issues = [*issues, *vd_issues]
        return ToolResult[CheckVoltageDropOutput](
            status=_status(issues), data=CheckVoltageDropOutput(results=results), issues=issues
        )

    def sizing_check_short_circuit(self, owner_ids: list[str] | None = None) -> ToolResult[Any]:
        """Step 3.6: short circuit of each feeder/branch circuit (owner_ids=None = all) on the step 3.4 selection: Ik max at the protective device busbar vs breaking capacity, Ik min at the line end vs instantaneous trip (TN) or RA x IDn <= 50 V with a mandatory RCD (TT), cable thermal withstand k2S2 >= I2t (null when I2t unknown). Returns suggested_action (increase_section, change_curve, increase_breaking_capacity, add_rcd) and Ik max/min at every panel busbar."""
        request = CheckShortCircuitInput(owner_ids=owner_ids)
        try:
            lines, issues = select_cable_protection(self.workspace)
            results, busbars, sc_issues = check_short_circuit(
                self.workspace, lines, request.owner_ids
            )
        except PlaybookBlocked as error:
            return blocked(error)
        issues = [*issues, *sc_issues]
        return ToolResult[CheckShortCircuitOutput](
            status=_status(issues),
            data=CheckShortCircuitOutput(results=results, busbars=busbars),
            issues=issues,
        )

    def sizing_select_rcd_and_cabinets(self, panel_ids: list[str] | None = None) -> ToolResult[Any]:
        """Step 3.7 on the converged step 3.3-3.6 result, for panels panel_ids (None = all). Shared RCD groups get an RCCB with In >= max(panel main CB In, sum Ib x HE_SO_DONG_THOI_NHOM_RCD, largest In in the group), IDn = required_idn_ma, type >= required_type; per_circuit_rcbo groups are checked. Panel main CB and feeder head CB need In >= Ib and In >= TI_LE_CHON_LOC x largest downstream In (else SELECTIVITY_NOT_MET warning); updated feeder head CBs are returned with re-checked voltage drop/short circuit. Cabinet = smallest tu_phan_phoi item with modules >= ceil(used x (1 + DU_PHONG_MO_DUN_PCT/100)), matching role/phases/mounting and busbar >= main CB In; none gives CABINET_NOT_FOUND."""
        request = SelectRcdCabinetsInput(panel_ids=panel_ids)
        try:
            loop = run_sizing_loop(self.workspace)
            result = select_rcd_and_cabinets(
                self.workspace, loop.lines, request.panel_ids, busbars=loop.busbars
            )
            updates = result.feeder_protection_updates
            if updates:
                changed = {line.owner_id: line for line in updates}
                merged = [changed.get(line.owner_id, line) for line in loop.lines]
                rechecked, *_ = attach_checks(self.workspace, merged)
                updates = [line for line in rechecked if line.owner_id in changed]
        except PlaybookBlocked as error:
            return blocked(error)
        return ToolResult[SelectRcdCabinetsOutput](
            status=_status(result.issues),
            data=SelectRcdCabinetsOutput(
                rcd_selections=result.rcd_selections,
                panel_selections=result.panel_selections,
                feeder_protection_updates=updates,
            ),
            issues=result.issues,
        )

    def sizing_size_containment(self, containment_ids: list[str] | None = None) -> ToolResult[Any]:
        """Step 3.8: size every conduit/tray/trunking run (containment_ids=None = all) on the final cables of the sizing run. Cable area = pi D^2/4 per conductor (single-core cables: phases + N + PE), summed where most cables share the run. Conduit: smallest ong_luon_day item for the install kind with fill <= HE_SO_LAP_DAY_ONG_PCT and inner diameter >= HE_SO_DUONG_KINH_ONG x largest cable diameter; tray/trunking: smallest mang_cap item with fill <= HE_SO_LAP_DAY_MANG_PCT of usable area. One size per run. No size large enough gives CONTAINMENT_OVERFILL."""
        request = SizeContainmentInput(containment_ids=containment_ids)
        try:
            final = run_sizing(self.workspace)
            sizings, issues = size_containment(self.workspace, final.lines, request.containment_ids)
        except PlaybookBlocked as error:
            return blocked(error)
        return ToolResult[SizeContainmentOutput](
            status=_status(issues), data=SizeContainmentOutput(sizings=sizings), issues=issues
        )

    def tools(self) -> list[Any]:
        return [
            self.sizing_assign_installation,
            self.sizing_select_cable_protection,
            self.sizing_check_voltage_drop,
            self.sizing_check_short_circuit,
            self.sizing_select_rcd_and_cabinets,
            self.sizing_size_containment,
        ]
