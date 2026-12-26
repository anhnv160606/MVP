"""Tool chung mọi stage (docs/architecture.md §8.6): ``pipeline_get_status``."""

from __future__ import annotations

from typing import Any

from contracts.common import Stage, ToolResult
from contracts.pipeline import PipelineStatusOutput, StageStateView
from database.project_store import ProjectStore
from database.proposal_store import ProposalStore
from database.revision_store import RevisionStore

_ORDER = tuple(Stage)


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
            pending_proposals=len(self.proposals.proposals(self.project_id)),
        )
        return ToolResult(status="ok", data=output)

    def tools(self) -> tuple[Any, ...]:
        return (self.pipeline_get_status,)


def register_pipeline_tools(registry: Any, tools: PipelineTools) -> None:
    for tool in tools.tools():
        registry.add(tool)
