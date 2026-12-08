"""Replay một lượt Agent đã ghi (F040): dựng lại chuỗi phản hồi LLM từ ``agent_steps`` (kind="llm").

Dùng để chạy lại đúng các tool call của một lượt đã ghi trên dữ liệu khác (project mới, playbook/IFC
khác) mà không gọi LLM thật, rồi so kết quả/token. ``ReplayLLM`` trả lần lượt từng phản hồi đã ghi;
hết bản ghi thì trả text rỗng (Agent dừng).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from llm.base import BaseLLM, LLMResponse, ToolCall


def responses_from_trace(steps: Iterable[Mapping[str, Any]]) -> list[LLMResponse]:
    """Phản hồi LLM theo thứ tự ``seq`` từ các bước trace (dict như ``GET /dev/agent/runs/{id}``)."""
    responses = []
    for step in sorted(steps, key=lambda s: int(s["seq"])):
        if step.get("kind") != "llm":
            continue
        content = step.get("content") or {}
        calls = [
            ToolCall(id=str(c["id"]), name=str(c["name"]), arguments=dict(c.get("arguments") or {}))
            for c in content.get("tool_calls") or []
        ]
        responses.append(LLMResponse(text=content.get("text") or "", tool_calls=calls))
    return responses


class ReplayLLM(BaseLLM):
    """LLM giả lập phát lại các phản hồi đã ghi; không gọi mạng."""

    def __init__(self, responses: list[LLMResponse], system_prompt: str | None = None):
        self.responses = list(responses)
        self.system_prompt = system_prompt
        self.tools: list[dict[str, Any]] = []
        self.tool_results: list[tuple[str, dict[str, Any]]] = []

    async def generate(self, message: str | None = None) -> LLMResponse:
        return self.responses.pop(0) if self.responses else LLMResponse(text="")

    def add_tool_results(self, tool_results: list[tuple[str, dict]]) -> None:
        self.tool_results.extend(tool_results)

    def set_tools(self, tools: list[dict]) -> None:
        self.tools = list(tools)

    async def close(self) -> None:
        return None

    def load_history(self, messages: list[dict[str, str]]) -> None:
        return None
