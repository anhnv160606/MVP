"""Điều khiển Agent cho dev (§7.5, F037): xem trace, sửa chính sách tool/ngân sách theo stage.

API ``/dev/agent/*`` gọi lớp này (tầng ``api/`` không ghi DB trực tiếp). Chính sách chỉ **thu hẹp**
``TOOLSETS[stage]``: tool ngoài toolset (kể cả tool cấm ``*_approve/*_apply/export_*``) bị từ chối.
"""

from __future__ import annotations

from typing import Any

from agent.pipeline import RECONCILE_TOOLSETS, TOOLSETS
from contracts.agent_trace import AGENT_STAGES, AgentPolicy, AgentPolicyUpdate, AgentRunSummary
from contracts.common import Stage
from database.agent_trace_store import AgentTraceStore
from tools.registry import is_forbidden_agent_tool


def stage_tools(stage: Stage) -> list[str]:
    """Tool Agent được phép của stage (gồm toolset đối soát nếu có), đã sắp xếp."""
    names = set(TOOLSETS.get(stage, frozenset())) | set(RECONCILE_TOOLSETS.get(stage, frozenset()))
    return sorted(name for name in names if not is_forbidden_agent_tool(name))


class AgentDevControl:
    def __init__(self, store: AgentTraceStore):
        self.store = store

    def runs(
        self, *, project_id: str | None = None, stage: Stage | None = None, limit: int = 50
    ) -> list[AgentRunSummary]:
        return self.store.list_runs(project_id=project_id, stage=stage, limit=limit)

    def run(self, agent_run_id: str) -> dict[str, Any]:
        run = self.store.get_run(agent_run_id)
        if run is None:
            raise KeyError(agent_run_id)
        return run

    def policies(self) -> list[dict[str, Any]]:
        return [
            {
                "stage": str(stage),
                "available_tools": stage_tools(stage),
                "policy": self.store.policy(stage).model_dump(mode="json"),
            }
            for stage in AGENT_STAGES
        ]

    def save_policy(self, stage: Stage, update: AgentPolicyUpdate) -> AgentPolicy:
        if stage not in AGENT_STAGES:
            raise ValueError(f"Stage {stage} không chạy Agent; không có chính sách tool")
        allowed = set(stage_tools(stage))
        names = [tool.tool_name for tool in update.tools]
        unknown = sorted(set(names) - allowed)
        if unknown:
            raise ValueError(
                f"Tool không thuộc TOOLSETS[{stage}] (chính sách chỉ thu hẹp): {', '.join(unknown)}"
            )
        if len(names) != len(set(names)):
            raise ValueError("Mỗi tool chỉ được khai báo một lần trong chính sách")
        policy = AgentPolicy(
            stage=stage,
            tools=sorted(update.tools, key=lambda tool: tool.tool_name),
            budget=update.budget,
        )
        return self.store.save_policy(policy)
