"""API kiểu OpenAI: Alibaba Cloud Model Studio hôm nay, vLLM tự host sau này (docs/agent-flow.md §6.3)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import openai
from pydantic import SecretStr

from agent_core.providers.base import (
    ChatEvent,
    ChatRequest,
    Finished,
    ProviderError,
    TextDelta,
    ToolCallReady,
    UsageReport,
)
from contracts.agent import ChatMessage, TokenUsage, ToolCall
from contracts.common import ErrorCode

TIMEOUT_S = 120.0
# Mã nhà cung cấp báo hết hạn mức, kể cả chế độ chỉ dùng phần miễn phí của Alibaba.
QUOTA_MARKS = ("quota", "arrearage", "billing")


def to_wire(message: ChatMessage) -> dict[str, Any]:
    if message.role == "tool":
        return {
            "role": "tool",
            "tool_call_id": message.tool_call_id or "",
            "content": message.content,
        }
    if message.role == "assistant":
        wire: dict[str, Any] = {"role": "assistant", "content": message.content}
        if message.tool_calls:
            wire["tool_calls"] = [
                {
                    "id": c.call_id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.arguments},
                }
                for c in message.tool_calls
            ]
        return wire
    if not message.images:
        return {"role": "user", "content": message.content}
    parts: list[dict[str, Any]] = [
        {"type": "image_url", "image_url": {"url": url}} for url in message.images
    ]
    return {"role": "user", "content": [*parts, {"type": "text", "text": message.content}]}


def usage_of(raw: Any) -> TokenUsage:
    prompt = getattr(raw, "prompt_tokens_details", None)
    completion = getattr(raw, "completion_tokens_details", None)
    return TokenUsage(
        input_tokens=raw.prompt_tokens or 0,
        output_tokens=raw.completion_tokens or 0,
        cached_tokens=getattr(prompt, "cached_tokens", None) or 0,
        reasoning_tokens=getattr(completion, "reasoning_tokens", None) or 0,
    )


def translate(error: openai.OpenAIError) -> ProviderError:
    """Chỉ giữ mã HTTP và loại lỗi; lời của nhà cung cấp có thể chứa một phần khóa."""
    if isinstance(error, openai.APIStatusError):
        status = error.status_code
        mark = f"{error.code or ''} {error.type or ''}".lower()
        if any(word in mark for word in QUOTA_MARKS):
            return ProviderError(ErrorCode.LLM_QUOTA_EXHAUSTED, status=status)
        if status in (401, 403):
            return ProviderError(ErrorCode.LLM_AUTH_FAILED, status=status)
        if status == 429 or status >= 500:
            return ProviderError(ErrorCode.LLM_UNAVAILABLE, retryable=True, status=status)
        return ProviderError(ErrorCode.LLM_BAD_REQUEST, status=status)
    # mất mạng, quá giờ, hoặc lỗi gửi giữa dòng trả lời
    return ProviderError(ErrorCode.LLM_UNAVAILABLE, retryable=True)


class OpenAICompatibleProvider:
    def __init__(
        self, base_url: str, api_key: SecretStr, model: str, *, http_client: Any | None = None
    ):
        self.model = model
        self._client = openai.AsyncOpenAI(
            base_url=base_url,
            api_key=api_key.get_secret_value(),
            timeout=TIMEOUT_S,
            max_retries=0,  # vòng lặp tự thử lại để đếm được token
            http_client=http_client,
        )

    async def complete(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": request.system},
                *(to_wire(m) for m in request.messages),
            ],
            "max_tokens": request.max_output_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            # Qwen3.x bật suy luận sẵn và tính token suy luận vào hạn mức (§6.5).
            "extra_body": {"enable_thinking": False},
        }
        if request.tools:
            body["tools"] = [{"type": "function", "function": t} for t in request.tools]
        calls: dict[int, dict[str, str]] = {}
        reason = "stop"
        try:
            stream = await self._client.chat.completions.create(**body)
            async with stream:
                async for chunk in stream:
                    if chunk.usage is not None:
                        yield UsageReport(usage_of(chunk.usage))
                    for choice in chunk.choices:
                        reason = choice.finish_reason or reason
                        if choice.delta.content:
                            yield TextDelta(choice.delta.content)
                        for part in choice.delta.tool_calls or []:
                            call = calls.setdefault(part.index, {"id": "", "name": "", "args": ""})
                            call["id"] = part.id or call["id"]
                            if part.function is not None:
                                call["name"] = part.function.name or call["name"]
                                call["args"] += part.function.arguments or ""
        except openai.OpenAIError as error:
            raise translate(error) from None
        for index in sorted(calls):
            call = calls[index]
            yield ToolCallReady(
                ToolCall(call_id=call["id"], name=call["name"], arguments=call["args"])
            )
        yield Finished(reason)
