"""Đếm token của hội thoại và chặn trước khi vượt trần (docs/agent-flow.md §6.5)."""

from __future__ import annotations

import json

from agent_core.providers.base import ChatRequest
from contracts.agent import TokenUsage

CHARS_PER_TOKEN = 2.5  # tiếng Việt có dấu; chỉnh dần theo usage thật
IMAGE_TOKENS = 1_500  # ước tính cho một ảnh mặt bằng
WARN_AT = 0.8


def estimate_tokens(text: str) -> int:
    return round(len(text) / CHARS_PER_TOKEN)


class TokenBudget:
    """Hai trần: cả hội thoại (``limit``, kỹ sư nâng được) và một lượt (``turn_limit``, bấm Tiếp tục để đi tiếp).
    Trần mỗi lượt giữ cho một lượt lạc hướng không dùng hết phần của cả hội thoại."""

    def __init__(self, limit: int, used: int = 0, turn_limit: int | None = None):
        self.limit, self.used = limit, used
        self.turn_limit, self.turn_used = turn_limit, 0
        self.turn_estimated = False  # có lần gọi của lượt này phải ước tính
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

    def _next(self, request: ChatRequest) -> int:
        return self.estimate_input(request) + request.max_output_tokens

    def allows(self, request: ChatRequest) -> bool:
        return self.used + self._next(request) <= self.limit

    def turn_allows(self, request: ChatRequest) -> bool:
        """Lần gọi đầu của lượt luôn được phép, để đặt trần thấp không làm chat đứng hẳn."""
        if self.turn_limit is None or not self.turn_used:
            return True
        return self.turn_used + self._next(request) <= self.turn_limit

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
        self.turn_used += usage.total
        self.turn_estimated = self.turn_estimated or usage.estimated
        return usage

    def crossed_warning(self) -> bool:
        """Đúng một lần, khi vừa qua 80 % trần."""
        if self._warned or self.used < self.limit * WARN_AT:
            return False
        self._warned = True
        return True
