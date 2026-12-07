"""Trace một lượt Agent và áp chính sách tool/ngân sách token (docs/architecture.md §7.5, F037).

- ``AgentTracer``: đếm vòng/tool call/token, ghi ``agent_runs`` + ``agent_steps`` qua ``TraceSink``
  (``database/agent_trace_store.py``). Lưu **toàn bộ** prompt, lịch sử, schema tool, phản hồi LLM và
  tham số/kết quả tool (quyết định người dùng 2026-12-08), đã che secret. Ghi lỗi chỉ log ``WARNING``,
  không làm hỏng lượt chạy. Cuối lượt log ``INFO`` tóm tắt (RELIABILITY §2), không kèm nội dung prompt.
- ``run_traced_agent()``: đọc ``AgentPolicy`` của stage, thu hẹp toolset, chạy ``Agent`` có tracer.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Protocol

from config.logging import redact
from contracts.agent_trace import AgentPolicy, AgentRunStatus, AgentStep, TokenUsage
from contracts.common import Stage
from llm.base import BaseLLM, LLMResponse, ToolCall
from tools.registry import ToolRegistry

log = logging.getLogger(__name__)

# Trần kích thước một chuỗi khi lưu trace (bảo vệ bảng; không phải giá trị kỹ thuật điện).
MAX_TRACE_STRING_CHARS = 200_000
USAGE_FIELDS = tuple(TokenUsage.model_fields)


class TraceSink(Protocol):
    def start_run(self, row: Mapping[str, Any]) -> None: ...

    def append_step(self, agent_run_id: str, project_id: str, step: AgentStep) -> None: ...

    def finish_run(self, agent_run_id: str, patch: Mapping[str, Any]) -> None: ...


class PolicySource(Protocol):
    def policy(self, stage: Stage) -> AgentPolicy: ...


def scrub(value: Any) -> Any:
    """Bản JSON của ``value`` đã che secret và cắt chuỗi quá dài (giữ cấu trúc)."""
    if isinstance(value, str):
        text = redact(value)
        if len(text) > MAX_TRACE_STRING_CHARS:
            dropped = len(text) - MAX_TRACE_STRING_CHARS
            text = text[:MAX_TRACE_STRING_CHARS] + f"…[trace cắt {dropped} ký tự]"
        return text
    if isinstance(value, Mapping):
        return {str(k): scrub(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [scrub(v) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    if hasattr(value, "model_dump"):
        return scrub(value.model_dump(mode="json"))
    return scrub(str(value))


def json_chars(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str))


def usage_of(response: LLMResponse) -> TokenUsage:
    raw = response.usage or {}
    return TokenUsage.model_validate({k: raw.get(k) for k in USAGE_FIELDS})


def issue_codes(result: Mapping[str, Any]) -> list[str]:
    codes = []
    for issue in result.get("issues") or []:
        code = issue.get("code") if isinstance(issue, Mapping) else None
        if isinstance(code, str) and code not in codes:
            codes.append(code)
    return codes


class AgentTracer:
    """Bộ đếm + ghi trace của một lượt Agent. ``sink=None`` → chỉ đếm và log tóm tắt."""

    def __init__(
        self,
        sink: TraceSink | None,
        project_id: str,
        stage: Stage | str,
        *,
        run_id: str | None = None,
        system_prompt: str = "",
        history: Sequence[Mapping[str, Any]] = (),
        policy: AgentPolicy | None = None,
        provider: str | None = None,
        model: str | None = None,
    ):
        self.sink, self.project_id, self.stage, self.run_id = sink, project_id, str(stage), run_id
        self.id = str(uuid.uuid4())
        self.system_prompt, self.history = system_prompt or "", list(history)
        self.policy, self.provider, self.model = policy, provider, model
        self.seq = 0
        self.rounds = 0
        self.calls: Counter[str] = Counter()
        self.tool_errors = 0
        self.usage = {field: None for field in USAGE_FIELDS}
        self.started = 0.0
        self.persisting = sink is not None

    # --- tổng --------------------------------------------------------------

    @property
    def total_tokens(self) -> int:
        """prompt + completion đã được provider báo (0 khi provider không trả usage)."""
        return int((self.usage["prompt_tokens"] or 0) + (self.usage["completion_tokens"] or 0))

    def _add_usage(self, usage: TokenUsage) -> None:
        for field in USAGE_FIELDS:
            value = getattr(usage, field)
            if value is not None:
                self.usage[field] = (self.usage[field] or 0) + value

    async def _write(self, fn: Callable[..., None], *args: Any) -> None:
        if not self.persisting:
            return
        try:
            await asyncio.to_thread(fn, *args)
        except Exception:  # noqa: BLE001 — biên: trace hỏng không được làm hỏng lượt chạy
            log.warning("agent trace not persisted; tracing disabled for this run", exc_info=True)
            self.persisting = False

    def _next_seq(self) -> int:
        seq, self.seq = self.seq, self.seq + 1
        return seq

    # --- vòng đời ----------------------------------------------------------

    async def begin(self, message: str | None, tools: Sequence[Mapping[str, Any]]) -> None:
        self.started = asyncio.get_running_loop().time()
        tool_chars = {str(t.get("name")): json_chars(t) for t in tools}
        static_chars = {
            "system_prompt": len(self.system_prompt),
            "history": json_chars(self.history),
            "message": len(message or ""),
            "tools_total": sum(tool_chars.values()),
            "tools": tool_chars,
        }
        if self.sink is None:
            return
        row = {
            "id": self.id,
            "run_id": self.run_id,
            "project_id": self.project_id,
            "stage": self.stage,
            "provider": self.provider,
            "model": self.model,
            "system_prompt": scrub(self.system_prompt),
            "user_message": scrub(message or ""),
            "history": scrub(self.history),
            "tools": scrub(list(tools)),
            "policy": self.policy.model_dump(mode="json") if self.policy else {},
            "static_chars": static_chars,
        }
        await self._write(self.sink.start_run, row)

    async def llm_step(self, round_no: int, response: LLMResponse, duration_ms: int) -> None:
        self.rounds = round_no + 1
        usage = usage_of(response)
        self._add_usage(usage)
        if response.model and not self.model:
            self.model = response.model
        if self.sink is None:
            return
        step = AgentStep(
            seq=self._next_seq(),
            round=round_no,
            kind="llm",
            duration_ms=duration_ms,
            **usage.model_dump(),
            content=scrub(
                {
                    "text": response.text,
                    "reasoning": response.reasoning,
                    "model": response.model,
                    "tool_calls": [
                        {"id": c.id, "name": c.name, "arguments": c.arguments}
                        for c in response.tool_calls
                    ],
                }
            ),
        )
        await self._write(self.sink.append_step, self.id, self.project_id, step)

    async def tool_step(
        self,
        round_no: int,
        call: ToolCall,
        result: Mapping[str, Any],
        duration_ms: int,
        sent_chars: int | None,
    ) -> None:
        self.calls[call.name] += 1
        status = result.get("status")
        if status == "error":
            self.tool_errors += 1
        if self.sink is None:
            return
        step = AgentStep(
            seq=self._next_seq(),
            round=round_no,
            kind="tool",
            name=call.name,
            status=status if isinstance(status, str) else None,
            error_codes=issue_codes(result),
            duration_ms=duration_ms,
            result_chars=json_chars(result),
            sent_chars=sent_chars,
            content=scrub({"call_id": call.id, "arguments": call.arguments, "result": result}),
        )
        await self._write(self.sink.append_step, self.id, self.project_id, step)

    async def finish(
        self, status: AgentRunStatus, text: str = "", error_code: str | None = None
    ) -> None:
        duration_ms = round((asyncio.get_running_loop().time() - self.started) * 1000)
        log.info(
            "agent run finished: status=%s rounds=%d tool_calls=%s tool_errors=%d "
            "prompt_tokens=%s completion_tokens=%s cached_tokens=%s",
            status,
            self.rounds,
            dict(sorted(self.calls.items())),
            self.tool_errors,
            self.usage["prompt_tokens"],
            self.usage["completion_tokens"],
            self.usage["cached_tokens"],
            extra={"duration_ms": duration_ms, "error_code": error_code},
        )
        if self.sink is None:
            return
        patch = {
            "status": status,
            "rounds": self.rounds,
            "tool_calls": sum(self.calls.values()),
            "tool_errors": self.tool_errors,
            **self.usage,
            "duration_ms": duration_ms,
            "final_text": scrub(text),
            "error_code": error_code,
        }
        await self._write(self.sink.finish_run, self.id, patch)


def load_policy(source: PolicySource | None, stage: Stage) -> AgentPolicy:
    """Chính sách của stage; không đọc được (ví dụ bảng chưa migrate) → mặc định + ``WARNING``."""
    if source is None:
        return AgentPolicy(stage=stage)
    try:
        return source.policy(stage)
    except Exception:  # noqa: BLE001 — biên: thiếu chính sách không được chặn lượt chạy
        log.warning("agent policy unavailable; using defaults", exc_info=True)
        return AgentPolicy(stage=stage)


def apply_policy(
    registry: ToolRegistry, toolset: Iterable[str], policy: AgentPolicy
) -> ToolRegistry:
    """Chỉ thu hẹp: ``toolset`` (đã an toàn theo §7.2) trừ tool bị tắt."""
    return registry.subset(set(toolset) - policy.disabled_tools())


async def run_traced_agent(
    *,
    llm: BaseLLM,
    registry: ToolRegistry,
    toolset: Iterable[str],
    message: str,
    project_id: str,
    stage: Stage,
    default_max_rounds: int,
    store: Any = None,
    run_id: str | None = None,
    system_prompt: str = "",
    history: Sequence[Mapping[str, Any]] = (),
    on_event: Any = None,
) -> str:
    """Chạy ``Agent`` của một stage với chính sách + trace (``store``: ``AgentTraceStore``)."""
    from agent.agent import Agent

    policy = await asyncio.to_thread(load_policy, store, stage)
    tracer = AgentTracer(
        store,
        project_id,
        stage,
        run_id=run_id,
        system_prompt=system_prompt,
        history=history,
        policy=policy,
        provider=type(llm).__name__,
        model=getattr(llm, "model", None),
    )
    agent = Agent(
        llm,
        apply_policy(registry, toolset, policy),
        policy.budget.max_rounds or default_max_rounds,
        tracer=tracer,
        max_calls=policy.max_calls(),
        max_total_tokens=policy.budget.max_total_tokens,
    )
    return await agent.run(message, on_event=on_event)
