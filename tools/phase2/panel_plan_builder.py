"""Tool gộp Phase 2 cho Agent (F043, docs/architecture.md §11.4.1): ``panel_get_overview``,
``panel_build_plan``.

Trước F043 Agent phải chép toàn bộ ``panels/feeders/circuits`` qua 7 tool hàm thuần (topology →
phân mạch → dòng → pha → RCD → vị trí → validate → save); kết quả tool bị cắt 6000 ký tự nên
Agent không dựng lại được payload. Ở đây backend tự chạy chuỗi engine sẵn có và lưu draft; Agent
chỉ đưa ra **quyết định** (mode, nhóm dịch vụ, mạch chuyên dụng, ưu tiên vị trí tủ) và đọc bản tóm
tắt dạng bảng. Không có logic kỹ thuật mới: mọi giá trị lấy từ ``PanelDesignContext`` đã ghim.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from contracts.common import (
    ErrorCode,
    Issue,
    MissingData,
    Severity,
    Stage,
    ToolResult,
)
from contracts.panels import (
    BalancePhasesInput,
    BuildPlanInput,
    BuildPlanOutput,
    CalcCurrentsInput,
    Circuit,
    GroupRcdInput,
    LoadDevice,
    Panel,
    PanelDesignContext,
    PanelOverviewOutput,
    PanelPlacementPreference,
    PanelPlanPayload,
    ProposeCircuitsInput,
    ServiceGroupSpec,
    SuggestLocationInput,
    SuggestTopologyInput,
    TopologyMode,
    TopologyOverview,
)
from engines.circuits.common import PlaybookBlocked
from engines.circuits.currents import calc_currents
from engines.circuits.phase_balance import balance_phases
from engines.circuits.proposer import propose_circuits
from engines.circuits.rcd_groups import group_rcd
from engines.load.summary import dedupe_missing, device_loads, load_center, summarize_loads
from engines.location.panel_location import suggest_location
from engines.topology.suggest import TopologyBlocked, suggest_topology
from tools.phase2.panel_drafts import PanelDraftService

log = logging.getLogger(__name__)

MODES: tuple[TopologyMode, ...] = ("centralized", "per_storey", "service_groups")
MOUNTING_ORDER: tuple[Literal["recessed", "surface"], ...] = ("recessed", "surface")
CIRCUIT_COLUMNS = [
    "circuit_id",
    "panel",
    "no",
    "name",
    "kind",
    "group",
    "devices",
    "p_demand_w",
    "ib_a",
    "phases",
    "rcd",
]
MAX_EXAMPLES = 3
MAX_MESSAGE = 160


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def _missing_key(item: MissingData) -> str:
    return f"{item.entity_type or '?'}.{item.field}: {item.reason}"


def missing_summary(items: Iterable[MissingData]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        key = _missing_key(item)
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def issue_summary(issues: Iterable[Issue]) -> dict[str, dict[str, Any]]:
    """Gom issue theo mã: mức nghiêm trọng cao nhất, số lần, tối đa 3 thông điệp mẫu."""
    rank = {Severity.INFO: 0, Severity.WARNING: 1, Severity.ERROR: 2}
    grouped: dict[str, dict[str, Any]] = {}
    for issue in issues:
        entry = grouped.setdefault(
            issue.code, {"severity": issue.severity, "count": 0, "examples": []}
        )
        entry["count"] += 1
        if rank[Severity(issue.severity)] > rank[Severity(entry["severity"])]:
            entry["severity"] = issue.severity
        if len(entry["examples"]) < MAX_EXAMPLES:
            text = issue.message[:MAX_MESSAGE]
            if issue.entity_id and issue.entity_id not in text:
                text = f"{text} [{issue.entity_type}:{issue.entity_id}]"
            entry["examples"].append(text)
    return {code: {**v, "severity": str(v["severity"])} for code, v in sorted(grouped.items())}


def _blocked_issues(missing: Sequence[MissingData]) -> list[Issue]:
    return [
        Issue(
            code=ErrorCode.PLAYBOOK_MISSING_DATA.value,
            severity=Severity.ERROR,
            message=f"Playbook thiếu dữ liệu: {item.reason}",
            entity_type=item.entity_type,
            entity_id=item.entity_id,
        )
        for item in missing
        if item.source == "playbook"
    ] or [
        Issue(
            code=ErrorCode.PLAYBOOK_MISSING_DATA.value,
            severity=Severity.ERROR,
            message=f"Thiếu dữ liệu: {item.reason}",
            entity_type=item.entity_type,
            entity_id=item.entity_id,
        )
        for item in missing
    ]


class PanelPlanBuilder:
    """Bind ``PanelDesignContext`` đã ghim + ``PanelDraftService`` của lượt chạy.

    ``model_revision``: revision của working model mà ``service`` đọc hình học tầng; khác revision
    trong context → không đặt vị trí tủ (``STALE_SOURCE``), như ``panel_suggest_location``.
    """

    def __init__(
        self,
        context: PanelDesignContext,
        service: PanelDraftService,
        model_revision: str | None = None,
    ):
        self.context = context
        self.service = service
        self.model_revision = model_revision
        self.storey_names = {s.storey_id: s.name for s in context.storeys}

    # --- overview -------------------------------------------------------------------------

    def _storey(self, storey_id: str) -> str:
        return self.storey_names.get(storey_id, storey_id)

    def _option(
        self, mode: TopologyMode, service_groups: Sequence[ServiceGroupSpec]
    ) -> TopologyOverview:
        groups = list(service_groups) if mode == "service_groups" else []
        try:
            output, missing = suggest_topology(
                self.context, SuggestTopologyInput(mode=mode, service_groups=groups)
            )
        except TopologyBlocked as blocked:
            return TopologyOverview(
                mode=mode,
                status="blocked",
                blocked_reasons=[f"{m.field}: {m.reason}" for m in blocked.missing],
            )
        except ValueError as error:
            return TopologyOverview(mode=mode, status="error", blocked_reasons=[str(error)])
        option = output.option
        return TopologyOverview(
            mode=mode,
            status="partial" if missing else "ok",
            panels=[
                [p.panel_id, p.name, p.role, self._storey(p.storey_id), len(p.served_storey_ids)]
                for p in option.panels
            ],
            metrics={k: round(v, 2) for k, v in option.metrics.items()},
            rationale=option.rationale,
        )

    def panel_get_overview(
        self, service_groups: list[ServiceGroupSpec] | None = None
    ) -> ToolResult[PanelOverviewOutput]:
        """START HERE. One call returns: installed/demand load per storey × circuit group, load centre per storey, device count per circuit group, and the three topology options (centralized, per_storey, service_groups) with their panels [panel_id, name, role, storey, served storeys], metrics (panel_count, feeder_count, total_length_est_m...) and rationale. service_groups (e.g. [{"name":"Bơm","circuit_groups":["Bơm nước"]}]) is only needed to evaluate the service_groups option. Read-only; nothing is saved."""
        summary, missing = summarize_loads(self.context, ["storey", "circuit_group"])
        loads = [
            [
                self._storey(b.key.get("storey_id", "")),
                b.key.get("circuit_group", ""),
                b.device_count,
                _round(b.p_installed_w),
                _round(b.p_demand_w),
            ]
            for b in summary.buckets
        ]
        centers: list[list[str | float]] = [
            [
                self._storey(c.scope_id or ""),
                round(c.point_m.x, 2),
                round(c.point_m.y, 2),
                round(c.point_m.z, 2),
                round(c.weight_w, 1),
            ]
            for c in summary.load_centers
            if c.scope == "storey"
        ]
        groups: dict[str, int] = {}
        for device in self.context.devices:
            if device.requires_supply:
                key = device.circuit_group or "(không xác định)"
                groups[key] = groups.get(key, 0) + 1
        options = [self._option(mode, service_groups or []) for mode in MODES]
        output = PanelOverviewOutput(
            total_p_installed_w=_round(summary.total_p_installed_w),
            total_p_demand_w=_round(summary.total_p_demand_w),
            total_ib_a=_round(summary.total_ib_a, 2),
            exceeds_supply_max_demand=summary.exceeds_supply_max_demand,
            loads_columns=["storey", "circuit_group", "devices", "p_installed_w", "p_demand_w"],
            loads=loads,
            load_centers=centers,
            circuit_groups=dict(sorted(groups.items())),
            options=options,
            missing_data=missing_summary([*self.context.missing_data, *missing]),
        )
        return ToolResult[PanelOverviewOutput](
            status="partial" if output.missing_data else "ok", data=output
        )

    # --- dựng phương án -------------------------------------------------------------------

    def _dedicated_context(self, device_ids: Sequence[str]) -> PanelDesignContext:
        if not device_ids:
            return self.context
        wanted = set(device_ids)
        known = {d.device_id for d in self.context.devices if d.requires_supply}
        unknown = sorted(wanted - known)
        if unknown:
            raise ValueError(
                "dedicated_device_ids có thiết bị không cần cấp điện/không tồn tại: "
                + ", ".join(unknown)
            )
        devices = [
            d.model_copy(update={"dedicated_circuit": True}) if d.device_id in wanted else d
            for d in self.context.devices
        ]
        return self.context.model_copy(update={"devices": devices})

    def _center(self, panel: Panel, circuits: Sequence[Circuit]) -> Any:
        ids = {i for c in circuits if c.panel_id == panel.panel_id for i in c.device_ids}
        rules = self.context.circuit_rules

        def centre(devices: Iterable[LoadDevice]) -> Any:
            loads, _ = device_loads(devices, rules)
            found = load_center(loads)
            return None if found is None else found[0]

        on_storey = [d for d in self.context.devices if d.storey_id == panel.storey_id]
        return (
            centre(d for d in on_storey if d.device_id in ids)
            or centre(on_storey)
            or centre(self.context.devices)
        )

    def _locate(
        self,
        panels: Sequence[Panel],
        circuits: Sequence[Circuit],
        preferences: Sequence[PanelPlacementPreference],
        notes: list[str],
    ) -> list[Panel]:
        """Bước 2.8: ứng viên tốt nhất của ``suggest_location`` cho mỗi tủ.

        Tủ không chỉ định kiểu lắp: thử âm tường trước, không có ứng viên thì lắp nổi (ghi chú).
        Tủ trên cùng tầng được đặt lần lượt; vị trí tủ trước tính như vật cản qua kiểm tra lại.
        """
        prefs = {p.panel_id: p for p in preferences}
        unknown = sorted(set(prefs) - {p.panel_id for p in panels})
        if unknown:
            raise ValueError("placements có panel_id không thuộc phương án: " + ", ".join(unknown))
        if self.model_revision is not None and (
            self.model_revision != self.context.source_refs.model_revision
        ):
            notes.append("STALE_SOURCE: working model khác model_revision đã ghim; chưa đặt tủ")
            return list(panels)
        located: list[Panel] = []
        for panel in panels:
            geometry = self.service.storey(panel.storey_id)
            centre = self._center(panel, circuits)
            if geometry is None or centre is None:
                notes.append(f"{panel.name}: không có hình học tầng hoặc tâm tải, chưa đặt vị trí")
                located.append(panel)
                continue
            pref = prefs.get(panel.panel_id)
            mountings = (pref.mounting,) if pref and pref.mounting else MOUNTING_ORDER
            chosen = None
            reasons: list[str] = []
            for mounting in mountings:
                request = SuggestLocationInput(
                    panel_id=panel.panel_id,
                    panel_role=panel.role,
                    storey_id=panel.storey_id,
                    load_center_m=centre,
                    envelope_m=panel.envelope_m,
                    mounting=mounting,
                    max_candidates=1,
                    preferred_space_ids=pref.preferred_space_ids if pref else [],
                )
                try:
                    output, issues, _ = suggest_location(self.context, request, geometry)
                except PlaybookBlocked as blocked:
                    reasons += [f"{mounting}: {m.reason}" for m in blocked.missing]
                    continue
                if output.candidates:
                    chosen = output.candidates[0]
                    if mounting != mountings[0]:
                        notes.append(
                            f"{panel.name}: không có vị trí lắp {mountings[0]} hợp lệ "
                            f"({'; '.join(reasons) or 'tường không đạt'}), dùng {mounting}"
                        )
                    break
                reasons += [f"{mounting}: {i.message}" for i in issues if i.severity == "error"]
            if chosen is None:
                notes.append(f"{panel.name}: không tìm được vị trí hợp lệ ({'; '.join(reasons)})")
                located.append(panel)
                continue
            located.append(panel.model_copy(update={"location": chosen.location}))
        return located

    def panel_build_plan(
        self,
        mode: TopologyMode,
        request_id: str,
        service_groups: list[ServiceGroupSpec] | None = None,
        dedicated_device_ids: list[str] | None = None,
        placements: list[PanelPlacementPreference] | None = None,
    ) -> ToolResult[BuildPlanOutput]:
        """Build AND SAVE a complete panel plan for the chosen topology mode as the next draft revision (SLD rendered). Backend runs the deterministic chain: topology → circuits per playbook rules → Ptt/Ib → phase balancing → RCD groups → best wall location per panel → validation. You only decide: mode; service_groups (required for mode service_groups); dedicated_device_ids (devices that must get their own circuit, beyond playbook rules); placements (per panel_id from panel_get_overview: preferred_space_ids and/or mounting recessed|surface). Returns compact tables (panels, feeders, circuits with circuit_id, RCD groups, phase loads) and issues grouped by code. Same request_id = idempotent; a new request_id replaces the whole plan (LOCK_CONFLICT if it changes engineer-locked fields — then use panel_modify_draft instead)."""
        request = BuildPlanInput(
            mode=mode,
            service_groups=service_groups or [],
            dedicated_device_ids=dedicated_device_ids or [],
            placements=placements or [],
            request_id=request_id,
        )
        groups = request.service_groups if mode == "service_groups" else []
        if request.service_groups and mode != "service_groups":
            raise ValueError("service_groups chỉ dùng với mode 'service_groups'")
        missing: list[MissingData] = []
        notes: list[str] = []
        try:
            topology, lack = suggest_topology(
                self.context, SuggestTopologyInput(mode=mode, service_groups=groups)
            )
        except TopologyBlocked as blocked:
            return ToolResult[BuildPlanOutput](
                status="blocked",
                issues=_blocked_issues(blocked.missing),
                missing_data=blocked.missing,
            )
        missing += lack
        option = topology.option
        group_to_panel: dict[str, str] = {}
        by_name = {p.name: p.panel_id for p in option.panels if p.role == "sub"}
        for group in groups:
            panel_id = by_name.get(f"TĐ-{group.name}")
            if panel_id is not None:
                group_to_panel |= {g: panel_id for g in group.circuit_groups}

        proposed, lack, propose_issues = propose_circuits(
            self._dedicated_context(request.dedicated_device_ids),
            ProposeCircuitsInput(
                panels=option.panels,
                storey_to_panel=option.storey_to_panel,
                circuit_group_to_panel=group_to_panel,
            ),
        )
        missing += lack
        currents, lack = calc_currents(
            self.context,
            CalcCurrentsInput(
                circuits=proposed.circuits, feeders=option.feeders, panels=option.panels
            ),
        )
        missing += lack
        balanced, lack, balance_issues = balance_phases(
            self.context,
            BalancePhasesInput(
                circuits=currents.circuits, panels=option.panels, feeders=currents.feeders
            ),
        )
        missing += lack
        try:
            rcd, rcd_notes = group_rcd(
                self.context, GroupRcdInput(circuits=balanced.circuits, panels=option.panels)
            )
        except PlaybookBlocked as blocked:
            return ToolResult[BuildPlanOutput](
                status="blocked",
                issues=_blocked_issues(blocked.missing),
                missing_data=blocked.missing,
            )
        notes += rcd_notes
        panels = self._locate(option.panels, rcd.circuits, request.placements, notes)
        payload = PanelPlanPayload(
            context_id=self.context.context_id,
            topology_mode=mode,
            supply_profile_id=self.context.supply.supply_profile_id,
            panels=panels,
            feeders=balanced.feeders,
            circuits=rcd.circuits,
            rcd_groups=rcd.rcd_groups,
            phase_loads=balanced.phase_loads,
            unassigned_device_ids=proposed.unassigned_device_ids,
        )
        saved, lack = self.service.save_payload(payload, request.request_id)
        missing = dedupe_missing([*missing, *lack])
        plan = self._saved_plan(saved.version)
        issues = [*propose_issues, *balance_issues, *saved.validation.issues]
        output = self.summary(plan, saved.plan_id, saved.version, saved.validation.valid)
        output = output.model_copy(
            update={
                "rationale": option.rationale,
                "issues": issue_summary(i for i in issues if i.severity != Severity.INFO),
                "missing_data": missing_summary(missing),
                "notes": notes,
                "artifacts": {a.artifact_id: a.status for a in saved.artifacts},
            }
        )
        log.info(
            "panel plan built",
            extra={
                "project_id": self.service.project_id,
                "stage": "panels",
                "mode": mode,
                "version": saved.version,
                "circuits": len(plan.circuits),
                "valid": saved.validation.valid,
            },
        )
        errors = [i for i in saved.validation.issues if i.severity == Severity.ERROR]
        return ToolResult[BuildPlanOutput](
            status="ok" if saved.validation.valid else "partial",
            data=output,
            issues=errors[:5],
        )

    def _saved_plan(self, version: int) -> PanelPlanPayload:
        """Payload đã lưu (sau tính lại/gán meta). Lưu lại cùng request_id trả version cũ."""
        latest = self.service.latest()
        if latest is None or int(latest["version"]) != version:
            latest = self.service.revisions.get(self.service.project_id, Stage.PANELS, version)
        plan = self.service.payload_of(latest)
        if plan is None:
            raise ValueError(f"Không đọc lại được draft panels phiên bản {version}")
        return plan

    def summary(
        self, plan: PanelPlanPayload, plan_id: str, version: int, valid: bool
    ) -> BuildPlanOutput:
        """Bảng gọn của một draft (không có device_ids/meta) — dùng cho kết quả build."""
        names = {p.panel_id: p.name for p in plan.panels}
        rcd_names = {g.rcd_group_id: g.name for g in plan.rcd_groups}
        circuits = sorted(plan.circuits, key=lambda c: (names.get(c.panel_id, ""), c.number))
        return BuildPlanOutput(
            plan_id=plan_id,
            version=version,
            valid=valid,
            topology_mode=plan.topology_mode,
            rationale=[],
            panels=[
                [
                    p.panel_id,
                    p.name,
                    p.role,
                    self._storey(p.storey_id),
                    p.location.space_id if p.location else None,
                    p.location.mounting if p.location else None,
                    _round(p.location.score, 2) if p.location else None,
                ]
                for p in plan.panels
            ],
            feeders=[
                [f.feeder_id, f.name, _round(f.p_demand_w), _round(f.ib_a, 2), "".join(f.phases)]
                for f in plan.feeders
            ],
            circuits_columns=CIRCUIT_COLUMNS,
            circuits=[
                [
                    c.circuit_id,
                    names.get(c.panel_id, c.panel_id),
                    c.number,
                    c.name,
                    c.kind,
                    c.circuit_group,
                    len(c.device_ids),
                    _round(c.p_demand_w),
                    _round(c.ib_a, 2),
                    "".join(c.phases),
                    rcd_names.get(c.rcd_group_id or "", c.rcd_group_id),
                ]
                for c in circuits
            ],
            rcd_groups=[
                [
                    g.rcd_group_id,
                    g.name,
                    names.get(g.panel_id, g.panel_id),
                    len(g.circuit_ids),
                    g.implementation,
                    g.required_idn_ma,
                ]
                for g in plan.rcd_groups
            ],
            phase_loads=[
                [
                    names.get(x.panel_id, x.panel_id),
                    round(x.l1_w, 1),
                    round(x.l2_w, 1),
                    round(x.l3_w, 1),
                    round(x.unbalance_pct, 1),
                ]
                for x in plan.phase_loads
            ],
            unassigned_device_ids=plan.unassigned_device_ids,
            issues={},
            missing_data={},
            notes=[],
            artifacts={},
        )

    def tools(self) -> list[Any]:
        return [self.panel_get_overview, self.panel_build_plan]
