"""Tính thử và áp dụng một bộ thao tác nhiều stage (docs/agent-flow.md §5.1, M41).

Chạy đúng editor và runner tính lại của từng stage trên lớp revision tạm, nên số trên thẻ đề xuất là số
sẽ có sau khi áp dụng. Tính thử bỏ lớp tạm; áp dụng tính lại rồi lưu cả đợt trong một transaction.
"""

from __future__ import annotations

import asyncio
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from contracts.changes import EditRequest
from contracts.common import ErrorCode, Issue, Severity, Stage, canonical_hash
from contracts.dry_run import ApplyOutcome, DryRunResult, Metric, StageOperations
from database.errors import StoreConflict
from database.revision_overlay import RevisionOverlay, overlay
from workflow.change_list import StageCause, entity_names
from workflow.changes import touched_by
from workflow.pipeline import DESIGN_STAGES, UPSTREAM, StageStatus, TransitionError

if TYPE_CHECKING:
    from workflow.orchestrator import Orchestrator

log = logging.getLogger(__name__)

_BUSY = (StageStatus.RUNNING, StageStatus.APPLYING)
# Lỗi không phải do thao tác: để người gọi thấy, không coi là phương án không khả thi.
_NOT_THE_PLAN = {ErrorCode.TOOL_FAILED, ErrorCode.VERSION_CONFLICT, ErrorCode.INVALID_TRANSITION}


@dataclass
class _Computed:
    layer: RevisionOverlay
    base: dict[str, Any]
    result: DryRunResult
    causes: dict[Stage, StageCause] = field(default_factory=dict)


class DryRunner:
    def __init__(self, orchestrator: Orchestrator):
        self.orch = orchestrator

    async def dry_run(
        self, project_id: str, plan: Sequence[StageOperations], request: EditRequest | None = None
    ) -> DryRunResult:
        """Kết quả nếu áp dụng ``plan``; không ghi gì vào Supabase. Thao tác bị từ chối (khóa, vị trí
        không hợp lệ…) → ``feasible=False`` kèm lý do trong ``new_issues``."""
        return (await self._compute(project_id, plan, request or _PROPOSAL)).result

    async def apply(
        self,
        project_id: str,
        plan: Sequence[StageOperations],
        request: EditRequest | None = None,
        *,
        expected_hash: str | None = None,
        proposal_id: str | None = None,
    ) -> ApplyOutcome:
        """Tính lại rồi lưu. Kết quả khác ``expected_hash`` hoặc không khả thi thì không lưu.
        Bản nháp đổi giữa lúc tính và lúc lưu → ``VersionConflict``."""
        request = request or _PROPOSAL
        found = await self._compute(project_id, plan, request)
        same = expected_hash is None or found.result.result_hash == expected_hash
        if not (found.result.feasible and same):
            return ApplyOutcome(result=found.result)
        async with self.orch._lock(project_id):
            saved = await asyncio.to_thread(
                lambda: self.orch.recorder.commit(
                    found.layer,
                    actor="agent",
                    basis=request.basis,
                    causes=found.causes,
                    base=found.base,
                    request_message_id=request.request_message_id,
                    request_quote=request.request_quote,
                    proposal_id=proposal_id,
                )
            )
            self.orch._drafts_edited(project_id, found.layer.stages)
        return ApplyOutcome(result=found.result, change_set=saved)

    # --- tính trên lớp tạm -----------------------------------------------------------------

    def ready(self, project_id: str) -> list[Stage]:
        """Các stage có bản nháp. Còn phần "cần cập nhật" thì số trước/sau không so được."""
        bundle = self.orch.bundle(project_id)
        old = [s["stage"] for s in bundle["stages"] if s["needs_update"] is not None]
        if old:
            raise TransitionError(
                f"Cần cập nhật {', '.join(map(str, old))} trước khi tính thử",
                reason="needs_update",
                stages=[str(s) for s in old],
            )
        states = self.orch._states(project_id)
        ready = [s for s in DESIGN_STAGES if states[s].draft_version is not None]
        busy = [str(s) for s in ready if states[s].status in _BUSY]
        if busy:
            raise TransitionError(
                f"Chưa tính thử được: {busy} đang chạy", reason="stage_busy", stages=busy
            )
        return ready

    async def _compute(
        self, project_id: str, plan: Sequence[StageOperations], request: EditRequest
    ) -> _Computed:
        orch = self.orch
        ready = await asyncio.to_thread(self.ready, project_id)
        wanted: dict[Stage, list[dict[str, Any]]] = {}
        for item in plan:
            if item.stage not in ready:
                raise TransitionError(f"{item.stage} chưa có bản nháp", reason="no_draft")
            wanted.setdefault(item.stage, []).extend(
                op.model_dump(mode="json") for op in item.operations
            )
        if not wanted:
            raise ValueError("Tính thử cần ít nhất một thao tác")
        base = await asyncio.to_thread(orch.recomputer._base, project_id)
        before = await asyncio.to_thread(self.rows, project_id, ready)
        # playbook đã ghim trong bản nháp: không đọc lại, không tạo snapshot mới
        playbook = str(before[Stage.DEVICES]["source_refs"]["playbook_revision"])
        versions = {stage: int(row["version"]) for stage, row in before.items()}
        causes: dict[Stage, StageCause] = {}
        with overlay(project_id) as layer:
            try:
                await self._write(project_id, layer, ready, wanted, playbook, request, causes)
            except Exception as error:
                code = getattr(error, "code", None)
                if not isinstance(code, str) or code in _NOT_THE_PLAN:
                    raise
                refused = Issue(code=code, severity=Severity.ERROR, message=str(error)[:2000])
                result = DryRunResult(base=versions, feasible=False, new_issues=[refused])
                return _Computed(layer, base, result)
            after = await asyncio.to_thread(self.rows, project_id, ready)
            _, changes = await asyncio.to_thread(orch.recorder.describe, layer, causes)
        new, resolved = compare_issues(before, after)
        result = DryRunResult(
            base=versions,
            feasible=not any(i.severity == Severity.ERROR for i in new),
            metrics=compare_metrics(before, after),
            changes=changes,
            new_issues=new,
            resolved_issues=resolved,
            result_hash=canonical_hash({str(s): r["payload_hash"] for s, r in after.items()}),
        )
        return _Computed(layer, base, result, causes)

    def rows(self, project_id: str, stages: Sequence[Stage]) -> dict[Stage, dict[str, Any]]:
        rows = {s: self.orch.revisions.latest(project_id, s) for s in stages}
        return {s: row for s, row in rows.items() if row is not None}

    async def _write(
        self,
        project_id: str,
        layer: RevisionOverlay,
        ready: Sequence[Stage],
        wanted: Mapping[Stage, list[dict[str, Any]]],
        playbook: str,
        request: EditRequest,
        causes: dict[Stage, StageCause],
    ) -> None:
        """Đi xuôi: stage có đầu vào vừa đổi thì tính lại trước, rồi mới sửa tay trên bản đó."""
        from workflow.orchestrator import RunContext

        orch = self.orch
        for stage in ready:
            if set(layer.stages) & set(UPSTREAM[stage]) and stage in orch.runners:
                context = RunContext(
                    project_id,
                    stage,
                    f"dry-run:{stage}",
                    reconcile=True,
                    playbook_revision=playbook,
                )
                outcome = await orch.runners[stage].run(context)
                causes[stage] = StageCause(False, report=outcome.data.get("report") or {})
            operations = wanted.get(stage)
            if not operations:
                continue
            editor = orch.editors.get(stage)
            if editor is None:
                raise TransitionError(f"Chưa có editor cho stage {stage}", reason="no_editor")
            row = orch.revisions.latest(project_id, stage)
            assert row is not None
            try:
                await asyncio.to_thread(
                    editor.modify,
                    project_id,
                    stage,
                    str(row["plan_id"]),
                    int(row["version"]),
                    operations,
                    "agent",
                )
            except StoreConflict:
                raise
            except ValueError as error:  # editor từ chối đầu vào (ngoài phòng, trùng giá trị…)
                raise StoreConflict(ErrorCode.INVALID_TOOL_CALL, str(error)) from error
            await asyncio.to_thread(orch.recorder._settle_locks, layer, stage, request.basis)
            causes[stage] = StageCause(True, touched_by(operations))


_PROPOSAL = EditRequest(basis="proposal")


# --- so sánh trước và sau ----------------------------------------------------------------------


def _issues(rows: Mapping[Stage, Mapping[str, Any]]) -> list[Issue]:
    return [
        Issue.model_validate(i)
        for row in rows.values()
        for i in (row.get("validation") or {}).get("issues") or []
    ]


def _issue_key(issue: Issue) -> tuple[str, ...]:
    """Cùng vấn đề dù số trong thông điệp đổi. Ống/máng gom lại cho cả nhà nên id không ổn định."""
    kind = issue.entity_type or ""
    key = "" if kind == "containment" else issue.entity_id or ""
    return (issue.code, str(issue.severity), kind, key, str(issue.data.get("check") or ""))


def compare_issues(
    before: Mapping[Stage, Mapping[str, Any]], after: Mapping[Stage, Mapping[str, Any]]
) -> tuple[list[Issue], list[Issue]]:
    """(vấn đề mới, vấn đề đã hết), đếm theo số lần xuất hiện."""
    old, new = _issues(before), _issues(after)

    def extra(items: list[Issue], known: list[Issue]) -> list[Issue]:
        left = Counter(map(_issue_key, known))
        found = []
        for item in items:
            key = _issue_key(item)
            if left[key] > 0:
                left[key] -= 1
            else:
                found.append(item)
        return found

    return extra(new, old), extra(old, new)


def _lengths(rows: Mapping[Stage, Mapping[str, Any]]) -> dict[tuple[str, str], float]:
    routes = rows[Stage.ROUTING]["payload"].get("routes") or [] if Stage.ROUTING in rows else []
    return {(r["owner_type"], r["owner_id"]): float(r["length_total_m"]) for r in routes}


def _drops(rows: Mapping[Stage, Mapping[str, Any]]) -> dict[tuple[str, str], float]:
    lines = rows[Stage.SIZING]["payload"].get("lines") or [] if Stage.SIZING in rows else []
    return {
        (x["owner_type"], x["owner_id"]): float(x["voltage_drop"]["du_total_pct"]) for x in lines
    }


def compare_metrics(
    before: Mapping[Stage, Mapping[str, Any]], after: Mapping[Stage, Mapping[str, Any]]
) -> list[Metric]:
    """Số cả hệ thống trước, rồi mạch và feeder có chiều dài hoặc sụt áp đổi."""

    def number(value: float | None) -> float | None:
        return None if value is None else round(value, 3)

    found: list[Metric] = []
    lengths, drops = [_lengths(r) for r in (before, after)], [_drops(r) for r in (before, after)]
    if Stage.ROUTING in before:
        old, new = (sum(x.values()) for x in lengths)
        found.append(Metric(key="cable_length_m", before=number(old), after=number(new)))
    if Stage.SIZING in before:
        old_max, new_max = (max(x.values(), default=None) for x in drops)
        found.append(Metric(key="voltage_drop_pct", before=number(old_max), after=number(new_max)))
    for key, severity in (("error_count", "error"), ("warning_count", "warning")):
        old, new = (sum(i.severity == severity for i in _issues(r)) for r in (before, after))
        found.append(Metric.model_validate({"key": key, "before": old, "after": new}))
    names: dict[str, str] = {}
    for rows in (before, after):
        if Stage.PANELS in rows:
            names |= entity_names(rows[Stage.PANELS]["payload"])
    for metric, values in (("cable_length_m", lengths), ("voltage_drop_pct", drops)):
        for owner in sorted(set(values[0]) | set(values[1])):
            old_value, new_value = (number(v.get(owner)) for v in values)
            if old_value != new_value:
                found.append(
                    Metric.model_validate(
                        {
                            "key": metric,
                            "entity_type": owner[0],
                            "entity_id": owner[1],
                            "label": names.get(owner[1], owner[1]),
                            "before": old_value,
                            "after": new_value,
                        }
                    )
                )
    return found
