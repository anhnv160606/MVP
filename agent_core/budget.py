"""Đếm token của hội thoại và chặn trước khi vượt trần (docs/agent-flow.md §6.5)."""

from __future__ import annotations

import json

from agent_core.providers.base import ChatRequest
from contracts.agent import TokenUsage

CHARS_PER_TOKEN = 2.5  # tiếng Việt có dấu; chỉnh dần theo usage thật
IMAGE_TOKENS = 1_500  # ước tính cho một ảnh mặt bằng
WARN_AT = 0.8


class TokenBudget:
    def __init__(self, limit: int, used: int = 0):
        self.limit, self.used = limit, used
        self._chars_per_token = CHARS_PER_TOKEN
        self._warned = used >= limit * WARN_AT

    @staticmethod
    def _chars(request: ChatRequest) -> int:
        text = len(request.system) + len(json.dumps(request.tools, ensure_ascii=False))
        for message in request.messages:
            text += len(message.content) + 16
            text += sum(len(c.name) + len(c.arguments) + 32 for c in message.tool_calls)
        return text

    def estimate_input(self, request: ChatRequest) -> int:
        images = sum(len(m.images) for m in request.messages)
        return round(self._chars(request) / self._chars_per_token) + images * IMAGE_TOKENS

    def allows(self, request: ChatRequest) -> bool:
        return self.used + self.estimate_input(request) + request.max_output_tokens <= self.limit

    def add(self, request: ChatRequest, usage: TokenUsage | None, output_chars: int) -> TokenUsage:
        """Cộng một lần gọi; không có usage (API không trả, hoặc bị ngắt giữa chừng) thì ước tính."""
        if usage is None:
            usage = TokenUsage(
                input_tokens=self.estimate_input(request),
                output_tokens=round(output_chars / self._chars_per_token),
                estimated=True,
            )
        elif usage.input_tokens and not any(m.images for m in request.messages):
            measured = self._chars(request) / usage.input_tokens
            self._chars_per_token = min(max(measured, 1.0), 4.0)
        self.used += usage.total
        return usage

    def crossed_warning(self) -> bool:
        """Đúng một lần, khi vừa qua 80 % trần."""
        if self._warned or self.used < self.limit * WARN_AT:
            return False
        self._warned = True
        return True
