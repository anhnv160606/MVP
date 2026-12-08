"""``run_sizing`` (§12.6): 3.3 → 3.4 → vòng lặp 3.5/3.6 tới khi không còn thay đổi.

Mỗi lượt (tối đa ``SO_VONG_LAP_TOI_DA``), xử lý từ gốc xuống lá:

1. Chọn lại cáp/CB (3.4) với tiết diện tối thiểu và Icn tối thiểu đã đặt ở các lượt trước.
2. Sụt áp (3.5): feeder không đạt → tăng tới ``suggested_phase_mm2``; mạch nhánh không đạt mà feeder
   trong chuỗi chiếm > ``SUT_AP_PHAN_BO_TRUC_PCT`` → ưu tiên tăng feeder đó. Có thay đổi feeder →
   sang lượt mới (tổng trở phía sau đổi), chưa đụng mạch nhánh.
3. Không đổi feeder: mạch nhánh sụt áp không đạt → tăng tới tiết diện gợi ý; ngắn mạch (3.6)
   ``increase_section`` → tiết diện kế tiếp, ``increase_breaking_capacity`` → Icn ≥ Ik max (nếu
   catalog có). ``change_curve``/``add_rcd`` không tự làm (để Agent/kỹ sư quyết).

Trường kỹ sư khóa (``meta.locked_fields`` của bản trước: ``cable*``, ``protection*``) không bao giờ
tự đổi; kiểm tra fail → issue error. Lỗi còn lại sau vòng lặp → ``unresolved``.
Sau vòng lặp (``run_sizing``): 3.7 (RCD, CB tổng, chọn lọc CB đầu feeder, vỏ tủ); CB đầu feeder đổi
theo chọn lọc → tính lại 3.5/3.6 một lần cho mọi tuyến (không lặp); rồi 3.8 (ống/máng) trên cáp
cuối cùng. ``run_sizing_loop`` chỉ chạy 3.3 → 3.6. Hàm thuần.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from contracts.common import ErrorCode, Issue, Severity
from contracts.sizing import (
    BusbarFault,
    ContainmentSizing,
    InstallationCondition,
    LineSizing,
    PanelSelection,
    RcdSelection,
    ShortCircuitResult,
    SizingWorkspace,
    VoltageDropResult,
)
from engines.sizing.cabinet import select_rcd_and_cabinets
from engines.sizing.cable import Owner, apply_locked, line_owners, select_cable_protection
from engines.sizing.common import MAX_ITERATIONS, is_locked, require_params
from engines.sizing.containment import size_containment
from engines.sizing.installation import assign_installation
from engines.sizing.protection import protection_candidates
from engines.sizing.short_circuit import ShortCircuitContext, check_short_circuit
from engines.sizing.voltage_drop import (
    FEEDER_ALLOCATION,
    VoltageDropContext,
    check_voltage_drop,
)

TOL = 1e-9


@dataclass(frozen=True)
class SizingLoopResult:
    conditions: list[InstallationCondition]
    lines: list[LineSizing]  # đã gắn voltage_drop/short_circuit/iterations
    voltage_drop: list[VoltageDropResult]
    short_circuit: list[ShortCircuitResult]
    busbars: list[BusbarFault]
    unresolved: list[Issue]
    iterations_total: int  # số lượt có thay đổi
    rcd_selections: list[RcdSelection] = field(default_factory=list)  # 3.7
    panel_selections: list[PanelSelection] = field(default_factory=list)  # 3.7
    containment_sizings: list[ContainmentSizing] = field(default_factory=list)  # 3.8
    feeder_protection_updates: list[str] = field(default_factory=list)  # owner_id đổi CB ở 3.7
    # Tách issue để tính lại 3.5/3.6 sau 3.7: (3.3/3.4 + quá tải) và (3.5/3.6).
    base_issues: list[Issue] = field(default_factory=list)
    check_issues: list[Issue] = field(default_factory=list)


@dataclass
class _Overrides:
    sections: dict[str, float]
    breaking: dict[str, float]
    upsizes: Counter[str]


def _ordered(lines: Sequence[LineSizing]) -> list[LineSizing]:
    return sorted(lines, key=lambda line: (line.owner_type != "feeder", line.owner_id))


def _dedupe(issues: Sequence[Issue]) -> list[Issue]:
    seen: set[tuple[str, str | None, str]] = set()
    out = []
    for issue in issues:
        key = (issue.code, issue.entity_id, issue.message)
        if key not in seen:
            seen.add(key)
            out.append(issue)
    return out


class _Planner:
    def __init__(
        self,
        ws: SizingWorkspace,
        targets: set[str] | None,
        allocation_pct: float,
        overrides: _Overrides,
    ):
        self.ws = ws
        self.targets = targets
        self.allocation = allocation_pct
        self.o = overrides
        self.owners: dict[str, Owner] = {o.owner_id: o for o in line_owners(ws)}

    def _in_scope(self, line: LineSizing) -> bool:
        return self.targets is None or line.owner_id in self.targets

    def cable_editable(self, line: LineSizing) -> bool:
        return self._in_scope(line) and not is_locked(line.meta.locked_fields, "cable")

    def protection_editable(self, line: LineSizing) -> bool:
        return self._in_scope(line) and not is_locked(line.meta.locked_fields, "protection")

    def _set_section(self, line: LineSizing, section: float | None) -> bool:
        if section is None or section <= line.cable.phase_mm2 + TOL:
            return False
        if section <= self.o.sections.get(line.owner_id, 0.0) + TOL:
            return False
        self.o.sections[line.owner_id] = section
        self.o.upsizes[line.owner_id] += 1
        return True

    def _set_breaking(self, line: LineSizing, required_ka: float) -> bool:
        if required_ka <= self.o.breaking.get(line.owner_id, 0.0) + TOL:
            return False
        owner = self.owners.get(line.owner_id)
        if owner is None:
            return False
        candidates = protection_candidates(
            self.ws.playbook.catalog, owner.kinds, len(owner.phases), owner.rule
        )
        available = any(
            in_a + TOL >= line.protection.in_a
            and (cap := item.specs.get("breaking_capacity_ka")) is not None
            and isinstance(cap, int | float)
            and float(cap) + TOL >= required_ka
            for in_a, _poles, _cid, item, _curve in candidates
        )
        if not available:
            return False
        self.o.breaking[line.owner_id] = required_ka
        self.o.upsizes[line.owner_id] += 1
        return True

    def plan(
        self,
        lines: Sequence[LineSizing],
        vd: Sequence[VoltageDropResult],
        sc: Sequence[ShortCircuitResult],
        vd_ctx: VoltageDropContext,
    ) -> bool:
        by_owner = {line.owner_id: line for line in lines}
        vd_by = {r.owner_id: r for r in vd}
        changed = False
        # Lượt gốc: feeder trước.
        for line in lines:
            r = vd_by.get(line.owner_id)
            if line.owner_type == "feeder" and r and not r.check.ok and self.cable_editable(line):
                changed |= self._set_section(line, r.suggested_phase_mm2)
        for line in lines:
            r = vd_by.get(line.owner_id)
            if line.owner_type != "circuit" or r is None or r.check.ok:
                continue
            for feeder in vd_ctx.net.upstream(line):
                fl, fr = by_owner.get(feeder.feeder_id), vd_by.get(feeder.feeder_id)
                if fl is None or fr is None or not self.cable_editable(fl):
                    continue
                if fr.check.du_own_pct > self.allocation + TOL:
                    if self._set_section(fl, vd_ctx.allocation_section(fl, self.allocation)):
                        changed = True
                        break
        if changed:
            return True
        # Lá: mạch nhánh, rồi hành động ngắn mạch.
        for line in lines:
            r = vd_by.get(line.owner_id)
            if line.owner_type == "circuit" and r and not r.check.ok and self.cable_editable(line):
                changed |= self._set_section(line, r.suggested_phase_mm2)
        for result in sc:
            line = by_owner[result.owner_id]
            if result.suggested_action == "increase_section" and self.cable_editable(line):
                changed |= self._set_section(line, vd_ctx.next_section(line))
            elif result.suggested_action == "increase_breaking_capacity":
                if self.protection_editable(line):
                    changed |= self._set_breaking(line, result.check.ik_max_origin_ka)
        return changed


def _overload_issues(lines: Sequence[LineSizing]) -> list[Issue]:
    return [
        Issue(
            code=ErrorCode.OVERLOAD_COORDINATION_FAILED,
            severity=Severity.ERROR,
            message="Cáp/thiết bị đã khóa không thỏa Ib ≤ In ≤ Iz, I2 ≤ 1,45·Iz",
            entity_type=line.owner_type,
            entity_id=line.owner_id,
            data={"locked_fields": list(line.meta.locked_fields), **line.overload.model_dump()},
        )
        for line in lines
        if not line.overload.ok
    ]


def attach_checks(
    ws: SizingWorkspace, lines: Sequence[LineSizing]
) -> tuple[
    list[LineSizing],
    list[VoltageDropResult],
    list[ShortCircuitResult],
    list[BusbarFault],
    list[Issue],
]:
    """Tính lại 3.5/3.6 (không lặp) và gắn kết quả vào từng tuyến."""
    lines = _ordered(lines)
    vd_ctx = VoltageDropContext.build(ws, lines)
    vd, vd_issues = check_voltage_drop(ws, lines, context=vd_ctx)
    sc, busbars, sc_issues = check_short_circuit(
        ws, lines, context=ShortCircuitContext.build(ws, lines)
    )
    vd_by = {r.owner_id: r.check for r in vd}
    sc_by = {r.owner_id: r.check for r in sc}
    out = []
    for line in lines:
        update: dict[str, object] = {}
        if line.owner_id in vd_by:
            update["voltage_drop"] = vd_by[line.owner_id]
        if line.owner_id in sc_by:
            update["short_circuit"] = sc_by[line.owner_id]
        out.append(line.model_copy(update=update))
    return out, vd, sc, busbars, [*vd_issues, *sc_issues]


def run_sizing(
    ws: SizingWorkspace,
    *,
    mode: Literal["full", "affected_only"] = "full",
    affected_owner_ids: Sequence[str] = (),
    previous: Sequence[LineSizing] = (),
    locked_cabinets: Mapping[str, str] | None = None,
    locked_containments: Mapping[str, str] | None = None,
) -> SizingLoopResult:
    """Chạy 3.3 → 3.8: vòng lặp 3.3–3.6 (``run_sizing_loop``), rồi 3.7 và 3.8.

    ``locked_cabinets`` (``panel_id → cabinet_catalog_id``) và ``locked_containments``
    (``containment_id → catalog_id``): lựa chọn kỹ sư đã khóa, giữ nguyên và kiểm tra lại (F027)."""
    loop = run_sizing_loop(ws, mode=mode, affected_owner_ids=affected_owner_ids, previous=previous)
    rc = select_rcd_and_cabinets(
        ws, loop.lines, busbars=loop.busbars, locked_cabinets=locked_cabinets
    )
    lines, vd, sc, busbars = loop.lines, loop.voltage_drop, loop.short_circuit, loop.busbars
    check_issues = loop.check_issues
    if rc.feeder_protection_updates:
        changed = {line.owner_id: line for line in rc.feeder_protection_updates}
        lines = [changed.get(line.owner_id, line) for line in lines]
        lines, vd, sc, busbars, check_issues = attach_checks(ws, lines)
    containment, containment_issues = size_containment(ws, lines, locked=locked_containments)
    unresolved = _dedupe([*loop.base_issues, *check_issues, *rc.issues, *containment_issues])
    return SizingLoopResult(
        conditions=loop.conditions,
        lines=lines,
        voltage_drop=vd,
        short_circuit=sc,
        busbars=busbars,
        unresolved=unresolved,
        iterations_total=loop.iterations_total,
        rcd_selections=rc.rcd_selections,
        panel_selections=rc.panel_selections,
        containment_sizings=containment,
        feeder_protection_updates=sorted(line.owner_id for line in rc.feeder_protection_updates),
        base_issues=loop.base_issues,
        check_issues=check_issues,
    )


def run_sizing_loop(
    ws: SizingWorkspace,
    *,
    mode: Literal["full", "affected_only"] = "full",
    affected_owner_ids: Sequence[str] = (),
    previous: Sequence[LineSizing] = (),
) -> SizingLoopResult:
    """Chạy 3.3 → 3.6 có vòng lặp. ``previous``: các tuyến của bản trước (giữ trường khóa;
    ``affected_only`` giữ nguyên tuyến ngoài ``affected_owner_ids``)."""
    params = require_params(ws, [MAX_ITERATIONS, FEEDER_ALLOCATION])
    max_rounds = int(params[MAX_ITERATIONS])
    prev = {line.owner_id: line for line in previous}
    targets = set(affected_owner_ids) if mode == "affected_only" and prev else None
    conditions, cond_issues = assign_installation(ws)
    overrides = _Overrides({}, {}, Counter())
    planner = _Planner(ws, targets, params[FEEDER_ALLOCATION], overrides)
    rounds = 0
    while True:
        computed, sel_issues = select_cable_protection(
            ws,
            conditions,
            owner_ids=sorted(targets) if targets is not None else None,
            min_phase_mm2_override=overrides.sections,
            min_breaking_ka_override=overrides.breaking,
        )
        computed = [
            apply_locked(ws, line, prev[line.owner_id]) if line.owner_id in prev else line
            for line in computed
        ]
        kept = [line for oid, line in prev.items() if targets is not None and oid not in targets]
        lines = _ordered([*kept, *computed])
        vd_ctx = VoltageDropContext.build(ws, lines)
        vd, vd_issues = check_voltage_drop(ws, lines, context=vd_ctx)
        sc, busbars, sc_issues = check_short_circuit(
            ws, lines, context=ShortCircuitContext.build(ws, lines)
        )
        if rounds >= max_rounds or not planner.plan(lines, vd, sc, vd_ctx):
            break
        rounds += 1
    vd_by = {r.owner_id: r.check for r in vd}
    sc_by = {r.owner_id: r.check for r in sc}
    computed_ids = {line.owner_id for line in computed}
    final = []
    for line in lines:
        update: dict[str, object] = {}
        if line.owner_id in vd_by:
            update["voltage_drop"] = vd_by[line.owner_id]
        if line.owner_id in sc_by:
            update["short_circuit"] = sc_by[line.owner_id]
        if line.owner_id in computed_ids:
            update["iterations"] = overrides.upsizes[line.owner_id]
        final.append(line.model_copy(update=update))
    base_issues = [*cond_issues, *sel_issues, *_overload_issues(final)]
    unresolved = _dedupe([*base_issues, *vd_issues, *sc_issues])
    return SizingLoopResult(
        conditions=conditions,
        lines=final,
        voltage_drop=vd,
        short_circuit=sc,
        busbars=busbars,
        unresolved=unresolved,
        iterations_total=rounds,
        base_issues=base_issues,
        check_issues=[*vd_issues, *sc_issues],
    )
