"""Trace Agent và chính sách tool/ngân sách token theo stage (docs/architecture.md §7.5, F037).

Bảng Supabase: ``agent_runs``, ``agent_steps``, ``agent_stage_policies``
(migration ``20261209000000_agent_trace.sql``). Chính sách chỉ **thu hẹp** ``TOOLSETS[stage]``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import Contract, Stage

AgentRunStatus = Literal["running", "done", "limit", "budget", "error", "cancelled"]
AgentStepKind = Literal["llm", "tool"]
# Stage có Agent (questionnaire/export không chạy Agent, §7.2).
AGENT_STAGES: tuple[Stage, ...] = (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING)


class TokenUsage(Contract):
    """Usage một lần gọi LLM do provider trả về; ``None`` = provider không báo (không đoán)."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost_usd: float | None = None


class ToolPolicy(Contract):
    tool_name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    max_calls: int | None = Field(default=None, ge=1)  # số lần gọi tối đa trong một lượt


class StageBudget(Contract):
    max_rounds: int | None = Field(default=None, ge=1, le=100)  # None → settings.max_agent_rounds
    max_total_tokens: int | None = Field(default=None, ge=1000)  # prompt + completion cả lượt


class AgentPolicy(Contract):
    stage: Stage
    tools: list[ToolPolicy] = Field(default_factory=list)
    budget: StageBudget = Field(default_factory=StageBudget)

    def disabled_tools(self) -> frozenset[str]:
        return frozenset(t.tool_name for t in self.tools if not t.enabled)

    def max_calls(self) -> dict[str, int]:
        return {t.tool_name: t.max_calls for t in self.tools if t.max_calls is not None}


class AgentPolicyUpdate(Contract):
    """Thân ``PUT /dev/agent/policies/{stage}``: thay toàn bộ chính sách của stage."""

    tools: list[ToolPolicy] = Field(default_factory=list, max_length=200)
    budget: StageBudget = Field(default_factory=StageBudget)


class AgentRunSummary(Contract):
    """Một dòng ``agent_runs`` không kèm nội dung lớn (danh sách trên trang dev)."""

    id: str
    run_id: str | None = None
    project_id: str
    stage: Stage
    provider: str | None = None
    model: str | None = None
    status: AgentRunStatus
    rounds: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost_usd: float | None = None
    duration_ms: int | None = None
    error_code: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class AgentStep(Contract):
    """Một dòng ``agent_steps``. ``content``: llm → {text, reasoning, tool_calls, model};
    tool → {call_id, arguments, result}."""

    seq: int = Field(ge=0)
    round: int = Field(ge=0)
    kind: AgentStepKind
    name: str | None = None
    status: str | None = None
    error_codes: list[str] = Field(default_factory=list)
    duration_ms: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost_usd: float | None = None
    result_chars: int | None = None
    sent_chars: int | None = None
    content: dict[str, JsonValue] = Field(default_factory=dict)
