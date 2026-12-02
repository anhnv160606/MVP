"""Tool chung mọi stage (docs/architecture.md §8.6, §5.5): ``pipeline_get_status``,
``pipeline_propose_change``.

Agent chỉ *đề xuất* mở lại stage trước: proposal ``pending`` được ghi vào ``change_proposals``,
không đổi ``stage_states``. Chỉ kỹ sư chấp nhận/từ chối (API, ``Orchestrator.accept_proposal``).
"""

from __future__ import annotations

from typing import Any, Literal

from contracts.common import Issue, Stage, ToolResult
from contracts.pipeline import (
    PipelineStatusOutput,
    ProposeChangeInput,
    ProposeChangeOutput,
    StageStateView,
)
from database.project_store import ProjectStore
from database.proposal_store import ProposalStore
from database.revision_store import RevisionStore

# Stage có thể mở lại qua proposal (questionnaire do kỹ sư nộp lại; export không có revision).
REOPENABLE: tuple[Stage, ...] = (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING)
_ORDER = tuple(Stage)
ReopenableStage = Literal["devices", "panels", "routing", "sizing"]


class PipelineTools:
    """Bind ``project_id`` và stage đang chạy; store đọc/ghi Supabase."""

    def __init__(
        self,
        project_id: str,
        stage: Stage,
        *,
        projects: ProjectStore,
        revisions: RevisionStore,
        proposals: ProposalStore,
    ):
        self.project_id, self.stage = project_id, Stage(stage)
        self.projects, self.revisions, self.proposals = projects, revisions, proposals

    def pipeline_get_status(self) -> ToolResult[PipelineStatusOutput]:
        """Read pipeline status: phase, each stage's status/draft_version/approved_version/stale_reason and the number of pending change proposals. Read-only."""
        states = self.revisions.stage_states(self.project_id)
        record = self.projects.get_state(self.project_id)
        output = PipelineStatusOutput(
            phase=record.phase,
            stages=[
                StageStateView(
                    stage=stage,
                    status=states[stage].status,
                    draft_version=states[stage].draft_version,
                    approved_version=states[stage].approved_version,
                    stale_reason=states[stage].stale_reason,
                )
                for stage in _ORDER
            ],
            pending_proposals=len(self.proposals.list(self.project_id, status="pending")),
        )
        return ToolResult(status="ok", data=output)

    def pipeline_propose_change(
        self,
        target_stage: ReopenableStage,
        reason: str,
        evidence: list[Issue],
        suggested_actions: list[str],
    ) -> ToolResult[ProposeChangeOutput]:
        """Propose reopening an earlier (or the current) APPROVED stage when a problem cannot be solved in this stage, e.g. VOLTAGE_DROP_UNRESOLVABLE or no valid panel location. Creates a pending change proposal only; nothing changes until the engineer accepts it. evidence = the original issues (1-50), suggested_actions = concrete changes for the target stage (1-20), reason 10-1000 chars. Calling again with the same target and reason returns the existing pending proposal."""
        data = ProposeChangeInput(
            target_stage=target_stage,
            reason=reason,
            evidence=evidence,
            suggested_actions=suggested_actions,
        )
        target = data.target_stage
        if target not in REOPENABLE:
            raise ValueError(f"target_stage={target} không mở lại được qua proposal")
        if _ORDER.index(target) > _ORDER.index(self.stage):
            raise ValueError(
                f"target_stage={target} phải đứng trước hoặc bằng stage hiện tại ({self.stage})"
            )
        if self.revisions.stage_state(self.project_id, target).approved_version is None:
            raise ValueError(f"Stage {target} chưa từng được duyệt nên không thể đề xuất mở lại")
        existing = self._pending_duplicate(target, data.reason)
        row = existing or self.proposals.create(
            self.project_id,
            created_by="agent",
            source_stage=self.stage,
            target_stage=target,
            reason=data.reason,
            evidence=[issue.model_dump(mode="json") for issue in data.evidence],
            suggested_actions=data.suggested_actions,
        )
        return ToolResult(
            status="ok", data=ProposeChangeOutput(proposal_id=str(row["id"]), status="pending")
        )

    def _pending_duplicate(self, target: Stage, reason: str) -> dict[str, Any] | None:
        for row in self.proposals.list(self.project_id, status="pending", target_stage=target):
            if row["source_stage"] == self.stage and row["reason"] == reason:
                return row
        return None

    def tools(self) -> tuple[Any, ...]:
        return (self.pipeline_get_status, self.pipeline_propose_change)


def register_pipeline_tools(registry: Any, tools: PipelineTools) -> None:
    for tool in tools.tools():
        registry.add(tool)
