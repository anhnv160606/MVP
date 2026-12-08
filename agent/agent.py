"""Bounded, provider-independent tool-calling loop.

F037: mỗi vòng LLM và mỗi tool call được ghi qua ``AgentTracer`` (``agent/trace.py``); chính sách dev
giới hạn số lần gọi mỗi tool (``TOOL_CALL_LIMIT``) và tổng token của lượt (``AGENT_BUDGET_EXCEEDED``).
"""

import asyncio
import inspect
import logging
import time
from collections import Counter
from collections.abc import Mapping

from agent.trace import AgentTracer
from contracts.common import ErrorCode
from llm.base import BaseLLM, LLMError, LLMResponse
from tools.registry import ToolRegistry, error_result

log = logging.getLogger(__name__)


class AgentLimitError(RuntimeError):
    """The LLM exhausted its tool-call budget without completing the task."""


class AgentBudgetError(AgentLimitError):
    """The run exceeded the token budget of the stage policy (F037)."""

    code = ErrorCode.AGENT_BUDGET_EXCEEDED.value


async def emit(callback, event):
    if callback:
        result = callback(event)
        if inspect.isawaitable(result):
            await result


def _ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


class Agent:
    def __init__(
        self,
        llm: BaseLLM,
        registry: ToolRegistry,
        max_rounds: int = 24,
        *,
        tracer: AgentTracer | None = None,
        max_calls: Mapping[str, int] | None = None,
        max_total_tokens: int | None = None,
        heartbeat_s: float = 15.0,
    ):
        if max_rounds < 1:
            raise ValueError("max_rounds must be positive")
        self.llm, self.registry, self.max_rounds = llm, registry, max_rounds
        self.tracer = tracer or AgentTracer(None, "", "")
        self.max_calls = dict(max_calls or {})
        self.max_total_tokens = max_total_tokens
        self.heartbeat_s = heartbeat_s

    async def run(self, message: str, *, on_event=None) -> str:
        schemas = self.registry.schemas()
        self.llm.set_tools(schemas)
        await self.tracer.begin(message, schemas)
        try:
            text = await self._loop(message, on_event)
        except AgentBudgetError as error:
            await self.tracer.finish("budget", error_code=error.code)
            raise
        except AgentLimitError:
            await self.tracer.finish("limit", error_code="AGENT_LIMIT")
            raise
        except asyncio.CancelledError:
            await asyncio.shield(self.tracer.finish("cancelled", error_code="INTERRUPTED"))
            raise
        except Exception as error:
            code = getattr(error, "code", None)
            await self.tracer.finish(
                "error", error_code=code if isinstance(code, str) else ErrorCode.TOOL_FAILED.value
            )
            raise
        await self.tracer.finish("done", text)
        return text

    async def _generate(self, message: str | None, round_no: int, on_event) -> LLMResponse:
        """Gọi model, phát ``phase=llm_call`` rồi ``llm_wait`` mỗi ``heartbeat_s`` giây khi chờ, để
        UI thấy lượt chạy còn sống; lỗi model được log kèm thông điệp gốc rồi ném lên."""
        model = getattr(self.llm, "model", None)
        await emit(on_event, {"type": "phase", "phase": "llm_call", "round": round_no + 1})
        started = time.perf_counter()
        task = asyncio.create_task(self.llm.generate(message))
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=self.heartbeat_s)
                if done:
                    break
                elapsed = round(time.perf_counter() - started)
                log.info("waiting for LLM: round=%d elapsed=%ds", round_no + 1, elapsed)
                await emit(
                    on_event,
                    {
                        "type": "phase",
                        "phase": "llm_wait",
                        "round": round_no + 1,
                        "elapsed_s": elapsed,
                    },
                )
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise
        try:
            response = task.result()
        except LLMError as error:
            log.error("LLM call failed: round=%d %s", round_no + 1, error, extra=error.as_dict())
            raise
        except Exception as error:
            log.error("LLM call failed: round=%d model=%s", round_no + 1, model, exc_info=True)
            raise LLMError(
                f"{type(error).__name__}: {error}"[:1500],
                reason="provider",
                provider=type(self.llm).__name__,
                model=model,
            ) from error
        usage = response.usage or {}
        await emit(
            on_event,
            {
                "type": "phase",
                "phase": "llm_done",
                "round": round_no + 1,
                "duration_ms": _ms(started),
                "tool_calls": len(response.tool_calls),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            },
        )
        return response

    def _call_limited(self, name: str, counts: Counter) -> bool:
        limit = self.max_calls.get(name)
        return limit is not None and counts[name] >= limit

    async def _loop(self, message: str, on_event) -> str:
        counts: Counter[str] = Counter()
        for round_no in range(self.max_rounds):
            started = time.perf_counter()
            response = await self._generate(message, round_no, on_event)
            await self.tracer.llm_step(round_no, response, _ms(started))
            message = None
            if response.text:
                await emit(on_event, {"type": "message", "text": response.text})
            if not response.tool_calls:
                return response.text
            results = []
            ids = [call.id for call in response.tool_calls]
            if len(set(ids)) != len(ids):
                raise ValueError("LLM returned duplicate tool-call IDs")
            timings = []
            for call in response.tool_calls:
                await emit(on_event, {"type": "tool_start", "name": call.name})
                started = time.perf_counter()
                if self._call_limited(call.name, counts):
                    result = error_result(
                        ErrorCode.TOOL_CALL_LIMIT,
                        f"Tool {call.name} đã dùng hết {self.max_calls[call.name]} lần gọi của lượt"
                        " này; dùng kết quả đã có hoặc kết thúc lượt.",
                    )
                else:
                    # ToolRegistry.execute() luôn trả ToolResult (INVALID_TOOL_CALL/TOOL_FAILED).
                    operation = asyncio.create_task(
                        asyncio.to_thread(self.registry.execute, call.name, call.arguments)
                    )
                    try:
                        result = await asyncio.shield(operation)
                    except asyncio.CancelledError:
                        # A DB write already running in a worker cannot be cancelled.
                        # Wait for its draft pointer before handing control back.
                        await asyncio.gather(operation, return_exceptions=True)
                        raise
                counts[call.name] += 1
                results.append((call.id, result))
                timings.append(_ms(started))
                await emit(on_event, {"type": "tool_result", "name": call.name, "result": result})
            self.llm.add_tool_results(results)
            sent = self.llm.sent_tool_chars()
            for call, (_, result), duration_ms in zip(
                response.tool_calls, results, timings, strict=True
            ):
                await self.tracer.tool_step(round_no, call, result, duration_ms, sent.get(call.id))
            if self.max_total_tokens is not None and (
                self.tracer.total_tokens >= self.max_total_tokens
            ):
                raise AgentBudgetError(
                    f"Lượt Agent đã dùng {self.tracer.total_tokens} token (trần"
                    f" {self.max_total_tokens}); draft đã lưu vẫn còn"
                )
        raise AgentLimitError("Agent tool-call budget exhausted; saved drafts remain available")
