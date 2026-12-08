"""LLM giả lập theo kịch bản tool call cố định (RELIABILITY §7). Không gọi mạng."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from llm.base import BaseLLM, LLMResponse, ToolCall

Step = LLMResponse | Callable[["ScriptedLLM"], LLMResponse]


def call(name: str, arguments: dict[str, Any], call_id: str | None = None) -> LLMResponse:
    return LLMResponse(
        tool_calls=[ToolCall(id=call_id or f"call-{name}", name=name, arguments=arguments)]
    )


def say(text: str) -> LLMResponse:
    return LLMResponse(text=text)


class ScriptedLLM(BaseLLM):
    """Trả lần lượt các bước trong ``script``; một bước có thể là hàm nhận chính LLM này."""

    def __init__(self, script: list[Step], system_prompt: str | None = None):
        self.script = list(script)
        self.system_prompt = system_prompt
        self.tools: list[dict[str, Any]] = []
        self.history: list[dict[str, str]] = []
        self.messages: list[str | None] = []
        self.tool_results: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    async def generate(self, message: str | None = None) -> LLMResponse:
        self.messages.append(message)
        if not self.script:
            return say("Kịch bản đã hết.")
        step = self.script.pop(0)
        return step(self) if callable(step) else step

    def add_tool_results(self, tool_results: list[tuple[str, dict]]) -> None:
        self.tool_results.extend(tool_results)

    def set_tools(self, tools: list[dict]) -> None:
        self.tools = list(tools)

    async def close(self) -> None:
        self.closed = True

    def load_history(self, messages: list[dict[str, str]]) -> None:
        self.history = list(messages)

    @property
    def tool_names(self) -> set[str]:
        return {tool["name"] for tool in self.tools}


def factory(*scripts: list[Step]) -> Callable[..., ScriptedLLM]:
    """``llm_factory`` cho backend: mỗi lần tạo LLM dùng kịch bản kế tiếp."""
    pending = list(scripts)
    created: list[ScriptedLLM] = []

    def create(system_prompt: str | None = None, settings: Any = None) -> ScriptedLLM:
        llm = ScriptedLLM(pending.pop(0) if pending else [], system_prompt=system_prompt)
        created.append(llm)
        return llm

    create.created = created  # type: ignore[attr-defined]
    return create
