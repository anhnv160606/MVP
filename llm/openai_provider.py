from __future__ import annotations

import json
import logging
from typing import Any

import openai
from openai import AsyncOpenAI

from .base import (
    BaseLLM,
    LLMError,
    LLMResponse,
    ToolCall,
    body_message,
    classify_status,
    llm_error_from,
    openai_usage,
)

log = logging.getLogger(__name__)


OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class OpenAIProvider(BaseLLM):
    """Provider cho mọi API tương thích OpenAI (mặc định: OpenRouter).

    Đổi base_url để dùng nhà cung cấp khác (Groq, Ollama, ...).
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        system_prompt: str | None = None,
        base_url: str = OPENROUTER_BASE_URL,
        temperature: float = 0.2,
        max_tool_chars: int = 6000,
        fallback_models: list[str] | None = None,
        max_retries: int = 1,
        default_headers: dict[str, str] | None = None,
        timeout_s: float = 180.0,
        provider_name: str = "openrouter",
    ):
        # max_retries thấp: ở gói free, mỗi lần retry cũng tốn 1 request trong hạn mức ngày.
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            max_retries=max_retries,
            # Mặc định của SDK là 600 s/lần thử: model free bị treo thì UI im lặng rất lâu.
            timeout=timeout_s,
            default_headers=default_headers,  # tùy chọn, ví dụ {"X-Title": "IFC Agent"}
        )
        self.provider_name = provider_name
        self.model = model
        self.temperature = temperature
        self.max_tool_chars = max_tool_chars
        self.fallback_models = fallback_models or []
        self.system_prompt = system_prompt

        self.tools: list[dict[str, Any]] = []
        self.messages: list[dict[str, Any]] = self._base_messages()
        self.pending_calls: dict[str, str] = {}

    def _base_messages(self) -> list[dict[str, Any]]:
        if self.system_prompt:
            return [{"role": "system", "content": self.system_prompt}]
        return []

    def set_tools(self, tools: list[dict]) -> None:
        self.tools = [{"type": "function", "function": tool} for tool in tools]

    async def generate(self, message: str | None = None) -> LLMResponse:

        if message:
            self.messages.append({"role": "user", "content": message})

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self.messages,
            "temperature": self.temperature,
        }
        if self.tools:
            kwargs["tools"] = self.tools
            kwargs["tool_choice"] = "auto"
        if self.fallback_models:
            # Tính năng của OpenRouter: thử lần lượt các model nếu model đầu lỗi.
            kwargs["extra_body"] = {"models": [self.model, *self.fallback_models]}

        try:
            response = await self.client.chat.completions.create(**kwargs)
        except openai.OpenAIError as error:
            raise llm_error_from(error, self.provider_name, self.model) from error

        # OpenRouter đôi khi trả HTTP 200 nhưng body chứa lỗi và không có choices.
        if not getattr(response, "choices", None):
            err = (response.model_extra or {}).get("error")
            raise self._body_error(err, "Model không trả về choices")

        choice = response.choices[0]
        choice_extra = getattr(choice, "model_extra", None) or {}
        finish_reason = getattr(choice, "finish_reason", None)
        if finish_reason == "error" or choice_extra.get("error"):
            raise self._body_error(choice_extra.get("error"), "Model dừng với finish_reason=error")

        assistant = choice.message
        if not assistant.content and not assistant.tool_calls:
            raise LLMError(
                f"Model trả lời rỗng (finish_reason={finish_reason!r}); có thể đã hết"
                " token đầu ra/ngữ cảnh hoặc model free đang quá tải.",
                reason="context_length" if finish_reason == "length" else "empty_response",
                provider=self.provider_name,
                model=getattr(response, "model", None) or self.model,
            )

        calls: list[ToolCall] = []
        serialized_calls: list[dict[str, Any]] = []

        for call in assistant.tool_calls or []:
            raw_args = call.function.arguments or "{}"
            try:
                arguments = json.loads(raw_args)
                if not isinstance(arguments, dict):
                    raise ValueError("arguments is not an object")
            except (json.JSONDecodeError, ValueError):
                log.warning("Tool %s trả arguments không hợp lệ: %r", call.function.name, raw_args)
                arguments = {}
                raw_args = "{}"  # gửi lại history bằng JSON hợp lệ để server không từ chối

            serialized_calls.append(
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.function.name, "arguments": raw_args},
                }
            )
            calls.append(ToolCall(id=call.id, name=call.function.name, arguments=arguments))

        assistant_message: dict[str, Any] = {
            "role": "assistant",
            "content": assistant.content or "",
        }
        if serialized_calls:
            assistant_message["tool_calls"] = serialized_calls
            # Model reasoning (qua OpenRouter) có thể cần nhận lại phần suy luận
            # của lượt trước khi bạn trả kết quả tool.
            reasoning_details = getattr(assistant, "reasoning_details", None)
            if reasoning_details:
                assistant_message["reasoning_details"] = reasoning_details

        # QUAN TRỌNG: phải lưu message của assistant vào history,
        # nếu không message "tool" phía sau sẽ không có tool_calls đi trước.
        self.messages.append(assistant_message)

        self.pending_calls = {c.id: c.name for c in calls}

        extra = getattr(assistant, "model_extra", None) or {}
        reasoning = getattr(assistant, "reasoning", None) or extra.get("reasoning") or ""
        return LLMResponse(
            text=assistant.content or "",
            tool_calls=calls,
            usage=openai_usage(getattr(response, "usage", None)),
            reasoning=reasoning if isinstance(reasoning, str) else "",
            model=getattr(response, "model", None) or self.model,
        )

    def _body_error(self, err: Any, fallback: str) -> LLMError:
        """Lỗi nằm trong body HTTP 200 (OpenRouter): ``{"code": 429, "message": ..., "metadata"}``."""
        if not err:
            return LLMError(
                fallback, reason="empty_response", provider=self.provider_name, model=self.model
            )
        message = body_message(err) or f"{fallback}: {err}"
        code = err.get("code") if isinstance(err, dict) else None
        status = code if isinstance(code, int) else None
        return LLMError(
            message[:1500],
            reason=classify_status(status, message),
            provider=self.provider_name,
            model=self.model,
            status=status,
        )

    def _clip(self, text: str) -> str:
        if len(text) <= self.max_tool_chars:
            return text
        dropped = len(text) - self.max_tool_chars
        return (
            text[: self.max_tool_chars]
            + f"\n...[đã cắt {dropped} ký tự; hãy gọi lại với phạm vi hẹp hơn]"
        )

    def add_tool_results(self, results: list[tuple[str, dict]]) -> None:
        expected = set(self.pending_calls)
        received = {call_id for call_id, _ in results}

        if expected != received:
            raise ValueError(
                f"Tool results mismatch: missing={expected - received}, "
                f"unexpected={received - expected}"
            )

        self._sent_tool_chars = {}
        for call_id, result in results:
            content = self._clip(json.dumps(result, ensure_ascii=False, default=str))
            self._sent_tool_chars[call_id] = len(content)
            self.messages.append(
                {
                    "role": "tool",
                    "name": self.pending_calls[call_id],
                    "tool_call_id": call_id,
                    "content": content,
                }
            )

        self.pending_calls.clear()

    def load_history(self, message) -> None:
        self.pending_calls = {}
        self.messages = [*self._base_messages(), *message]

    async def close(self) -> None:
        await self.client.close()
