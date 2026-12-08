from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class LLMResponse(BaseModel):
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    # Usage provider trả về (khóa: prompt_tokens, completion_tokens, cached_tokens,
    # reasoning_tokens, cost_usd); None khi provider không báo. Agent đổi sang contract TokenUsage.
    usage: dict[str, int | float | None] | None = None
    reasoning: str = ""  # phần suy luận model trả về (nếu có), chỉ để trace
    model: str | None = None  # model thực sự trả lời (OpenRouter có thể fallback)


def usage_number(value: Any) -> int | float | None:
    """Số usage từ SDK (int/float), bỏ giá trị không phải số."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value


def openai_usage(usage: Any) -> dict[str, int | float | None] | None:
    """Usage dạng OpenAI/OpenRouter/Groq: prompt/completion + chi tiết cached/reasoning + cost."""
    if usage is None:
        return None

    def get(obj: Any, name: str) -> Any:
        if obj is None:
            return None
        if isinstance(obj, dict):
            return obj.get(name)
        value = getattr(obj, name, None)
        if value is None:
            extra = getattr(obj, "model_extra", None) or {}
            value = extra.get(name)
        return value

    prompt_details = get(usage, "prompt_tokens_details")
    completion_details = get(usage, "completion_tokens_details")
    return {
        "prompt_tokens": usage_number(get(usage, "prompt_tokens")),
        "completion_tokens": usage_number(get(usage, "completion_tokens")),
        "cached_tokens": usage_number(get(prompt_details, "cached_tokens")),
        "reasoning_tokens": usage_number(get(completion_details, "reasoning_tokens")),
        "cost_usd": usage_number(get(usage, "cost")),
    }


LLM_ERROR_CODE = "LLM_FAILED"  # = ErrorCode.LLM_FAILED (llm/ không import contracts/)


class LLMError(RuntimeError):
    """Lỗi phía model/nhà cung cấp, mang thông điệp gốc để hiển thị cho kỹ sư.

    ``reason``: ``timeout`` | ``connection`` | ``rate_limit`` | ``quota`` | ``auth`` |
    ``context_length`` | ``bad_request`` | ``provider`` | ``empty_response``."""

    code = LLM_ERROR_CODE

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        provider: str,
        model: str | None = None,
        status: int | None = None,
    ):
        self.reason, self.provider, self.model, self.status = reason, provider, model, status
        self.detail = message
        where = f"{provider}/{model}" if model else provider
        http = f" HTTP {status}" if status else ""
        super().__init__(f"[{reason}{http}] {where}: {message}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "reason": self.reason,
            "provider": self.provider,
            "model": self.model,
            "status": self.status,
            "detail": self.detail,
        }


def body_message(body: Any) -> str | None:
    """Thông điệp lỗi trong body JSON của OpenAI/OpenRouter/Groq (kèm lỗi gốc của nhà cung cấp)."""
    if not isinstance(body, dict):
        return body if isinstance(body, str) and body else None
    error = body.get("error", body)
    if not isinstance(error, dict):
        return str(error)
    message = str(error.get("message") or "")
    metadata = error.get("metadata")
    if isinstance(metadata, dict):
        raw = metadata.get("raw")
        name = metadata.get("provider_name")
        if raw:
            message += f" | {name or 'provider'}: {str(raw)[:500]}"
    return message or None


def classify_status(status: int | None, message: str) -> str:
    text = message.lower()
    if status in (401, 403):
        return "auth"
    if status == 402 or any(
        k in text for k in ("quota", "credit", "per-day", "per day", "billing")
    ):
        return "quota"
    if status == 429 or "rate limit" in text or "rate-limit" in text:
        return "rate_limit"
    if status in (408, 504) or "timeout" in text or "timed out" in text:
        return "timeout"
    if "context" in text and ("length" in text or "window" in text or "too long" in text):
        return "context_length"
    if status is not None and 400 <= status < 500:
        return "bad_request"
    return "provider"


def llm_error_from(error: BaseException, provider: str, model: str | None) -> LLMError:
    """Đổi exception của SDK (openai/groq/google-genai/httpx) thành ``LLMError`` có thông điệp gốc."""
    if isinstance(error, LLMError):
        return error
    name = type(error).__name__
    if "Timeout" in name:
        return LLMError(
            f"Model không trả lời trong thời gian chờ ({name}).",
            reason="timeout",
            provider=provider,
            model=model,
        )
    if "Connection" in name or "Connect" in name:
        return LLMError(
            f"Không kết nối được tới nhà cung cấp: {error}",
            reason="connection",
            provider=provider,
            model=model,
        )
    status = getattr(error, "status_code", None)
    if not isinstance(status, int):
        code = getattr(error, "code", None)  # google.genai.errors.APIError.code là HTTP status
        status = code if isinstance(code, int) else None
    message = (
        body_message(getattr(error, "body", None))
        or body_message(getattr(error, "details", None))
        or getattr(error, "message", None)
        or str(error)
        or name
    )
    return LLMError(
        str(message)[:1500],
        reason=classify_status(status, str(message)),
        provider=provider,
        model=model,
        status=status,
    )


class BaseLLM(ABC):
    @abstractmethod
    async def generate(self, message: str | None = None) -> LLMResponse:
        """Generate a response from the LLM given a prompt.

        Lỗi phía model/nhà cung cấp PHẢI được ném dưới dạng ``LLMError`` (có thông điệp gốc)."""
        pass

    @abstractmethod
    def add_tool_results(self, tool_results: list[tuple[str, dict]]) -> None:
        """Add the results of tool calls to the LLM response."""
        ...

    @abstractmethod
    def set_tools(self, tools: list[dict]) -> None:
        """Set the tools available to the LLM."""
        ...

    @abstractmethod
    async def close(self) -> None:
        """Close the LLM and release any resources."""
        ...

    @abstractmethod
    def load_history(self, messages: list[dict[str, str]]) -> None: ...

    def sent_tool_chars(self) -> dict[str, int]:
        """Số ký tự kết quả tool (theo call id) thực sự gửi LLM ở lần ``add_tool_results`` gần nhất
        (sau khi cắt). Provider không cắt có thể không ghi đè."""
        return dict(getattr(self, "_sent_tool_chars", {}))
