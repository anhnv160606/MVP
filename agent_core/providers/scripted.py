"""LLM giả theo kịch bản: mọi test của lõi agent dùng cái này, không gọi mạng."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from agent_core.providers.base import (
    ChatEvent,
    ChatRequest,
    Finished,
    ProviderError,
    TextDelta,
    ToolCallDelta,
    ToolCallReady,
    UsageReport,
)
from contracts.agent import TokenUsage, ToolCall


class ScriptError(AssertionError):
    """Vòng lặp gọi ngoài kịch bản, hoặc yêu cầu không đúng điều kiện của bước."""


@dataclass(frozen=True)
class Step:
    """Một lần gọi model. ``calls`` là (tên tool, tham số); tham số dạng chuỗi được gửi nguyên văn,
    dạng hàm được tính từ yêu cầu vừa nhận (ví dụ lấy version trong kết quả tool trước)."""

    text: str = ""
    calls: Sequence[tuple[str, Any]] = ()
    usage: TokenUsage | None = field(
        default_factory=lambda: TokenUsage(input_tokens=100, output_tokens=20)
    )
    error: ProviderError | None = None  # phát sau phần chữ
    expect: Callable[[ChatRequest], bool] | None = None
    reason: str | None = None  # "length": chạm giới hạn đầu ra của chính model
    hold: asyncio.Event | None = None  # đứng chờ sau phần chữ, để thử nút Dừng


class ScriptedProvider:
    def __init__(self, steps: Sequence[Step]):
        self.steps = list(steps)
        self.requests: list[ChatRequest] = []

    @property
    def finished(self) -> bool:
        return len(self.requests) == len(self.steps)

    async def complete(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        index = len(self.requests)
        self.requests.append(request)
        if index >= len(self.steps):
            raise ScriptError(f"Kịch bản có {len(self.steps)} bước, vòng lặp gọi lần {index + 1}")
        step = self.steps[index]
        if step.expect is not None and not step.expect(request):
            raise ScriptError(f"Yêu cầu của bước {index + 1} không khớp điều kiện trong kịch bản")
        for word in step.text.splitlines(keepends=True):
            yield TextDelta(word)
        if step.hold is not None:
            await step.hold.wait()
        if step.error is not None:
            raise step.error
        for order, (name, arguments) in enumerate(step.calls):
            value = arguments(request) if callable(arguments) else arguments
            raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            yield ToolCallDelta(len(raw))
            yield ToolCallReady(ToolCall(call_id=f"c{index}-{order}", name=name, arguments=raw))
        if step.usage is not None:
            yield UsageReport(step.usage)
        yield Finished(step.reason or ("tool_calls" if step.calls else "stop"))
