"""Đề xuất có thao tác (docs/agent-flow.md §5.4, M42): engine tìm, tính thử, xếp hạng; kỹ sư quyết định.

Agent chỉ chọn ``proposal_id`` và viết lời giải thích. Đồng ý, giữ nguyên, chọn vị trí khác là hành động của
kỹ sư trên Workbench, không có tool nào cho agent.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from contracts.changes import DesignChange
from contracts.common import (
    DraftOperation,
    ErrorCode,
    Issue,
    Point3,
    Severity,
    Stage,
    canonical_hash,
)
from contracts.dry_run import DryRunResult, StageOperations
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.playbook import DesignParameter
from contracts.proposals import (
    AlternativeInput,
    PlanMarker,
    Proposal,
    ProposalCandidate,
    ProposalDecision,
)
from contracts.routing import RoutingPayload
from contracts.sizing import SizingPayload
from database.errors import StoreConflict
from database.proposal_store import ProposalStore, not_pending
from engines.circuits.common import PlaybookBlocked
from engines.proposals.plans import Plan, plans_for
from engines.proposals.problems import Design, Problem, Thresholds, find_problems
from workflow.pipeline import DESIGN_STAGES, TransitionError

if TYPE_CHECKING:
    from workflow.orchestrator import Orchestrator

log = logging.getLogger(__name__)

# Giới hạn thời gian chờ và số thẻ, không phải giá trị kỹ thuật điện.
MAX_PROPOSALS = 5
MAX_TRIALS_PER_PROBLEM = 3
MAX_TRIALS = 15
MAX_NAMED = 3  # phần tử nêu tên trong tóm tắt thẻ, còn lại chỉ đếm
STAGE_NAMES = {
    Stage.DEVICES: "thiết bị",
    Stage.PANELS: "tủ điện và mạch",
    Stage.ROUTING: "tuyến cáp",
    Stage.SIZING: "chọn cáp",
}

ParametersOf = Callable[[str], Sequence[DesignParameter]]


class ProposalService:
    def __init__(self, orchestrator: Orchestrator, store: ProposalStore, parameters: ParametersOf):
        self.orch, self.store, self._parameters = orchestrator, store, parameters

    # --- tìm --------------------------------------------------------------------------------

    async def find(self, project_id: str, *, created_by: str) -> list[Proposal]:
        """Tối đa ``MAX_PROPOSALS`` phương án đáng đề xuất, tốt nhất trước, ghi ở trạng thái ``found``.
        Tình hình đang có thẻ chờ hoặc kỹ sư đã bấm giữ nguyên thì không nêu lại."""
        orch = self.orch
        ready = await asyncio.to_thread(orch.dry_runner.ready, project_id)
        if Stage.PANELS not in ready:
            raise TransitionError(
                "Cần có phương án tủ và mạch trước khi tìm đề xuất", reason="no_draft"
            )
        rows = await asyncio.to_thread(orch.dry_runner.rows, project_id, ready)
        limits = await asyncio.to_thread(self.limits, rows)
        design = design_of(rows)
        known = {
            p.situation_hash
            for p in await asyncio.to_thread(self.store.proposals, project_id, ("pending", "kept"))
        }
        await asyncio.to_thread(self.store.drop_found, project_id)
        problems = [p for p in find_problems(design, limits) if p.situation_hash not in known]
        found: list[ProposalCandidate] = []
        trials = 0
        for problem in problems:
            best: ProposalCandidate | None = None
            for plan in plans_for(design, problem, limits)[:MAX_TRIALS_PER_PROBLEM]:
                if trials >= MAX_TRIALS:
                    break
                trials += 1
                candidate = await self._try(project_id, design, problem, plan, limits)
                if candidate and (best is None or candidate.benefit > best.benefit):
                    best = candidate
            if best is not None:
                found.append(best)
        found.sort(key=lambda c: -c.benefit)
        log.info(
            "proposals searched",
            extra={
                "project_id": project_id,
                "problems": len(problems),
                "trials": trials,
                "found": len(found),
            },
        )
        return [
            await asyncio.to_thread(self.store.add, project_id, c, created_by=created_by)
            for c in found[:MAX_PROPOSALS]
        ]

    def limits(self, rows: Mapping[Stage, Mapping[str, Any]]) -> Thresholds:
        revision = str(rows[Stage.DEVICES]["source_refs"]["playbook_revision"])
        try:
            return Thresholds.of(self._parameters(revision))
        except PlaybookBlocked as error:
            raise TransitionError(
                "Playbook thiếu dữ liệu: "
                + "; ".join(f"{m.entity_id} ({m.reason})" for m in error.missing),
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                missing=[m.model_dump(mode="json") for m in error.missing],
            ) from error

    async def _try(
        self, project_id: str, design: Design, problem: Problem, plan: Plan, limits: Thresholds
    ) -> ProposalCandidate | None:
        try:
            result = await self.orch.dry_runner.dry_run(project_id, plan.operations)
        except StoreConflict:
            raise  # bản nháp vừa đổi hoặc đang chạy: dừng cả lượt tìm
        except Exception:  # noqa: BLE001 — một phương án làm engine lỗi thì bỏ, còn phương án khác
            log.warning("proposal trial failed", exc_info=True, extra={"plan": plan.summary})
            return None
        if not result.feasible or _moved_m(result) > limits.move_radius_m + 1e-6:
            return None
        benefit = benefit_of(problem, result, limits)
        if benefit is None:
            return None
        return ProposalCandidate(
            problem=problem.issue,
            summary=plan.summary,
            target_stage=plan.stage,
            operations=list(plan.operations),
            dry_run=result,
            benefit=benefit,
            situation_hash=problem.situation_hash,
            markers=markers_of(design, result),
        )

    async def propose_edit(
        self,
        project_id: str,
        stage: Stage,
        operations: Sequence[DraftOperation],
        *,
        quote: str | None = None,
    ) -> Proposal | DryRunResult:
        """Agent sửa một giai đoạn trước: tính thử rồi hiện thẻ, không lưu bản nháp. Trả ``DryRunResult``
        khi không hiện được thẻ: thao tác bị từ chối, sinh lỗi mới, hoặc không đổi gì."""
        plan = [StageOperations(stage=stage, operations=list(operations))]
        what = [op.model_dump(mode="json", exclude={"reason"}) for op in operations]
        situation = canonical_hash({"agent_edit": str(stage), "operations": what})
        for old in await asyncio.to_thread(self.store.proposals, project_id, ("pending", "kept")):
            if old.situation_hash != situation:
                continue
            if old.status == "pending":
                return old
            if quote is None:  # kỹ sư đã bấm giữ nguyên, và chưa nhờ lại
                raise TransitionError(
                    "Kỹ sư đã chọn giữ nguyên đúng thay đổi này", reason="already_kept"
                )
        result = await self.orch.dry_runner.dry_run(project_id, plan)
        direct = [c for c in result.changes if c.cause == "direct"]
        if not (result.feasible and direct):
            return result

        def write() -> Proposal:
            rows = self.orch.dry_runner.rows(project_id, DESIGN_STAGES)
            reasons = list(
                dict.fromkeys(r for op in operations if (r := (op.reason or "").strip()))
            )
            asked = f"Bạn yêu cầu: “{quote.strip()[:300]}”" if quote else None
            candidate = ProposalCandidate(
                problem=Issue(
                    code=ErrorCode.PROPOSAL_REQUIRED,
                    severity=Severity.WARNING,
                    message=asked or f"Trợ lý đề nghị sửa giai đoạn {STAGE_NAMES[stage]}",
                ),
                summary=_edit_summary(direct),
                target_stage=stage,
                operations=plan,
                dry_run=result,
                benefit=0.0,
                situation_hash=situation,
                markers=markers_of(design_of(rows), result),
            )
            added = self.store.add(project_id, candidate, created_by="agent")
            return self.store.present(
                project_id, added.proposal_id, "; ".join(reasons)[:2000] or None
            )

        return await asyncio.to_thread(write)

    async def present(
        self, project_id: str, proposal_id: str, explanation: str | None = None
    ) -> Proposal:
        """Hiện phương án vừa tìm cho kỹ sư, kèm lời giải thích của agent (nếu có)."""
        return await asyncio.to_thread(self.store.present, project_id, proposal_id, explanation)

    # --- quyết định của kỹ sư ---------------------------------------------------------------

    async def accept(self, project_id: str, proposal_id: str) -> ProposalDecision:
        """Áp dụng đúng kết quả đã hiện. Bản nháp đã đổi thì tính thử lại: kết quả như cũ thì áp dụng,
        khác thì hiện thẻ mới và hỏi lại."""
        shown = await self._pending(project_id, proposal_id)
        dry = self.orch.dry_runner
        states = await asyncio.to_thread(self.orch._states, project_id)
        now = {s: v for s in DESIGN_STAGES if (v := states[s].draft_version) is not None}
        result = shown.dry_run
        if now != shown.dry_run.base:
            result = await dry.dry_run(project_id, shown.operations)
            if not same_effect(shown.dry_run, result):
                return await self._renew(project_id, shown, result)
        done = await dry.apply(
            project_id,
            shown.operations,
            expected_hash=result.result_hash,
            proposal_id=proposal_id,
        )
        if done.change_set is None:
            return await self._renew(project_id, shown, done.result)
        accepted = await asyncio.to_thread(self.store.find, project_id, proposal_id)
        return ProposalDecision(result="applied", proposal=accepted, change_set=done.change_set)

    async def _renew(
        self, project_id: str, shown: Proposal, result: DryRunResult
    ) -> ProposalDecision:
        if not result.feasible:
            closed = await asyncio.to_thread(
                self.store.decide, project_id, shown.proposal_id, "outdated"
            )
            return ProposalDecision(result="outdated", proposal=closed, reasons=result.new_issues)
        fresh = await self._replace(project_id, shown, {"dry_run": result})
        return ProposalDecision(result="changed", proposal=fresh)

    async def keep(self, project_id: str, proposal_id: str) -> ProposalDecision:
        kept = await asyncio.to_thread(self.store.decide, project_id, proposal_id, "kept")
        return ProposalDecision(result="kept", proposal=kept)

    async def alternative(
        self, project_id: str, proposal_id: str, point: AlternativeInput
    ) -> ProposalDecision:
        """Tính thử vị trí kỹ sư vừa bấm. Được thì thay thẻ cũ bằng thẻ có số của vị trí đó."""
        shown = await self._pending(project_id, proposal_id)
        operations = _at_point(shown, point)
        dry = self.orch.dry_runner
        result = await dry.dry_run(project_id, operations)
        reasons = result.new_issues
        if result.feasible:
            rows = await asyncio.to_thread(dry.rows, project_id, (Stage.DEVICES,))
            limits = await asyncio.to_thread(self.limits, rows)
            reasons = _not_where_clicked(result, point, limits.move_radius_m)
        if not result.feasible or reasons:
            return ProposalDecision(result="not_possible", proposal=shown, reasons=reasons)
        fresh = await self._replace(
            project_id,
            shown,
            {
                "dry_run": result,
                "operations": operations,
                "summary": f"{shown.summary.split(' · ')[0]} · vị trí bạn chọn",
            },
        )
        return ProposalDecision(result="changed", proposal=fresh)

    async def _pending(self, project_id: str, proposal_id: str) -> Proposal:
        found = await asyncio.to_thread(self.store.find, project_id, proposal_id)
        if found.status != "pending":
            raise not_pending(proposal_id)
        return found

    async def _replace(
        self, project_id: str, shown: Proposal, update: Mapping[str, Any]
    ) -> Proposal:
        """Thẻ mới thay thẻ cũ. Lời giải thích cũ nêu số cũ nên không mang theo."""

        def write() -> Proposal:
            rows = self.orch.dry_runner.rows(project_id, DESIGN_STAGES)
            base = shown.model_dump(include=set(ProposalCandidate.model_fields))
            candidate = ProposalCandidate.model_validate({**base, **update})
            candidate.markers = markers_of(design_of(rows), candidate.dry_run)
            fresh = self.store.add(project_id, candidate, created_by="engineer")
            self.store.decide(
                project_id, shown.proposal_id, "replaced", replaced_by=fresh.proposal_id
            )
            return self.store.present(project_id, fresh.proposal_id, None)

        return await asyncio.to_thread(write)


# --- hàm thuần ---------------------------------------------------------------------------------


def design_of(rows: Mapping[Stage, Mapping[str, Any]]) -> Design:
    payloads = {stage: row["payload"] for stage, row in rows.items()}
    devices = PlacementPayload.model_validate(payloads[Stage.DEVICES]).devices
    routing = payloads.get(Stage.ROUTING)
    sizing = payloads.get(Stage.SIZING)
    return Design(
        devices={d.device_id: d for d in devices},
        plan=PanelPlanPayload.model_validate(payloads[Stage.PANELS]),
        route_list=[] if routing is None else RoutingPayload.model_validate(routing).routes,
        lines=[] if sizing is None else SizingPayload.model_validate(sizing).lines,
        issues=[
            Issue.model_validate(i)
            for row in rows.values()
            for i in (row.get("validation") or {}).get("issues") or []
        ],
    )


def _edit_summary(changes: Sequence[DesignChange]) -> str:
    """Thẻ sửa đổi gì, đọc từ kết quả tính thử chứ không từ lời model."""
    verbs = {"added": "Thêm", "removed": "Xóa", "modified": "Sửa", "kept_locked": "Giữ"}
    groups: dict[str, list[str]] = {}
    for change in changes:
        moved = any(f.path in ("position_m", "location") for f in change.fields)
        verb = "Dời" if change.kind == "modified" and moved else verbs[change.kind]
        groups.setdefault(verb, []).append(change.label)
    parts = []
    for verb, labels in groups.items():
        more = f" và {len(labels) - MAX_NAMED} phần tử khác" if len(labels) > MAX_NAMED else ""
        parts.append(f"{verb} {', '.join(labels[:MAX_NAMED])}{more}")
    return "; ".join(parts)


def _direct_points(result: DryRunResult) -> list[tuple[str, str, str, Any, Any]]:
    """(loại, id, nhãn, điểm trước, điểm sau) của phần tử được dời."""
    found = []
    for change in result.changes:
        if change.cause != "direct" or change.entity_type not in ("device", "panel"):
            continue
        for item in change.fields:
            before, after = item.before, item.after
            if item.path == "location":
                before = before.get("position_m") if isinstance(before, dict) else None
                after = after.get("position_m") if isinstance(after, dict) else None
            elif item.path != "position_m":
                continue
            found.append((change.entity_type, change.entity_id, change.label, before, after))
    return found


def _moved_m(result: DryRunResult) -> float:
    """Khoảng dời xa nhất của thiết bị sau khi bắt vào tường. Tủ không giới hạn khoảng dời."""
    far = 0.0
    for kind, _id, _label, before, after in _direct_points(result):
        if kind == "device" and before and after:
            far = max(
                far, ((after["x"] - before["x"]) ** 2 + (after["y"] - before["y"]) ** 2) ** 0.5
            )
    return far


def markers_of(design: Design, result: DryRunResult) -> list[PlanMarker]:
    storeys = {i: d.storey_id for i, d in design.devices.items()}
    storeys |= {i: p.storey_id for i, p in design.panels.items()}
    return [
        PlanMarker.model_validate(
            {
                "entity_type": kind,
                "entity_id": entity_id,
                "label": label,
                "storey_id": storeys[entity_id],
                "before_m": None if before is None else Point3.model_validate(before),
                "after_m": None if after is None else Point3.model_validate(after),
            }
        )
        for kind, entity_id, label, before, after in _direct_points(result)
        if entity_id in storeys
    ]


def _saved(result: DryRunResult, key: str, entity_id: str | None) -> float:
    """Mức giảm của một số đo; không đổi hoặc không so được thì 0."""
    for metric in result.metrics:
        if metric.key == key and metric.entity_id == entity_id:
            if metric.before is not None and metric.after is not None:
                return metric.before - metric.after
    return 0.0


def benefit_of(problem: Problem, result: DryRunResult, limits: Thresholds) -> float | None:
    """Điểm xếp hạng; ``None`` khi cải thiện dưới ngưỡng. Hết một lỗi luôn đứng trên bớt dây, bớt sụt áp."""
    issue = problem.issue
    cable = _saved(result, "cable_length_m", None)
    drop = _saved(result, "voltage_drop_pct", problem.circuit_id) if problem.circuit_id else 0.0
    solved = any(
        i.code == issue.code and i.entity_id == issue.entity_id for i in result.resolved_issues
    )
    if issue.code in (ErrorCode.NO_ROUTE, ErrorCode.CIRCUIT_OVERLOADED):
        worth = solved
    elif issue.code == ErrorCode.VOLTAGE_DROP_NEAR_LIMIT:
        worth = drop >= limits.min_drop_pct
    else:
        worth = cable >= limits.min_cable_m
    if not worth:
        return None
    errors = sum(i.severity == Severity.ERROR for i in result.resolved_issues)
    score = 100.0 * errors + max(cable, 0.0) / limits.min_cable_m
    return round(score + max(drop, 0.0) / limits.min_drop_pct, 3)


def same_effect(shown: DryRunResult, now: DryRunResult) -> bool:
    """Đồng ý bây giờ vẫn đổi đúng những gì thẻ đã nêu. Số cả hệ thống so theo mức chênh: tổng dây khác đi
    vì một chỗ không liên quan vừa sửa thì không phải hỏi lại."""

    def view(result: DryRunResult) -> Any:
        data = result.model_dump(
            mode="json", include={"feasible", "changes", "new_issues", "resolved_issues"}
        )
        metrics = [
            (m.key, m.entity_id, m.before, m.after)
            if m.entity_id or m.before is None or m.after is None
            else (m.key, None, round(m.after - m.before, 2), None)
            for m in result.metrics
        ]
        return data, metrics

    return bool(view(shown) == view(now))


def _not_where_clicked(
    result: DryRunResult, point: AlternativeInput, radius_m: float
) -> list[Issue]:
    """Thiết bị luôn bắt về tường gần nhất trong phòng của nó. Rơi quá xa điểm bấm thì đó không phải chỗ
    kỹ sư chọn; không đổi chỗ thì không có gì để hỏi."""
    landed = [after for *_, after in _direct_points(result) if after]
    if landed and all(
        math.hypot(p["x"] - point.x_m, p["y"] - point.y_m) <= radius_m for p in landed
    ):
        return []
    return [
        Issue(
            code=ErrorCode.INVALID_TOOL_CALL,
            severity=Severity.ERROR,
            message="Không đặt được ở điểm này. Hãy bấm sát tường, trong phòng của thiết bị",
        )
    ]


def _at_point(shown: Proposal, point: AlternativeInput) -> list[StageOperations]:
    if len(shown.operations) == 1 and len(shown.operations[0].operations) == 1:
        item = shown.operations[0]
        op = item.operations[0]
        if op.op == "set" and isinstance(op.value, dict) and {"x_m", "y_m"} <= set(op.value):
            value = {**op.value, "x_m": round(point.x_m, 3), "y_m": round(point.y_m, 3)}
            moved = DraftOperation.model_validate({**op.model_dump(), "value": value})
            return [StageOperations(stage=item.stage, operations=[moved])]
    raise TransitionError(
        "Đề xuất này không dời vị trí nên không chọn điểm khác được", reason="not_a_move"
    )
