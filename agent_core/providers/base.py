"""Giao diện nhà cung cấp model: một lời gọi là một dòng sự kiện."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from contracts.agent import ChatMessage, TokenUsage, ToolCall
from contracts.common import ErrorCode


@dataclass(frozen=True)
class ChatRequest:
    system: str
    messages: list[ChatMessage]
    tools: list[dict[str, Any]] = field(default_factory=list)  # {name, description, parameters}
    must_call: bool = False  # bắt model gọi một tool, không được chỉ trả lời bằng chữ
    # Chỉ để chừa chỗ khi ước tính token (budget.py); không gửi cho model, câu trả lời dài tùy model.
    max_output_tokens: int = 4_096


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolCallDelta:
    """Đang soạn lời gọi tool. Chỉ có độ dài: tham số dở dang không dùng được vào việc gì."""

    chars: int


@dataclass(frozen=True)
class ToolCallReady:
    call: ToolCall


@dataclass(frozen=True)
class UsageReport:
    usage: TokenUsage


@dataclass(frozen=True)
class Finished:
    reason: str  # stop | tool_calls | length | content_filter


ChatEvent = TextDelta | ToolCallDelta | ToolCallReady | UsageReport | Finished


class ProviderError(Exception):
    """Lỗi gọi model. ``str()`` không bao giờ chứa lời của nhà cung cấp (có thể lộ khóa hay nội dung)."""

    def __init__(
        self,
        code: ErrorCode,
        *,
        retryable: bool = False,
        status: int | None = None,
        retry_after_s: float | None = None,  # nhà cung cấp bảo chờ bao lâu
    ):
        super().__init__(f"{code}" + (f" (HTTP {status})" if status else ""))
        self.code, self.retryable, self.status = code, retryable, status
        self.retry_after_s = retry_after_s


class ChatProvider(Protocol):
    def complete(self, request: ChatRequest) -> AsyncIterator[ChatEvent]: ...
