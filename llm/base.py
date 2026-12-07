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


class BaseLLM(ABC):
    @abstractmethod
    async def generate(self, message: str | None = None) -> LLMResponse:
        """Generate a response from the LLM given a prompt."""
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
