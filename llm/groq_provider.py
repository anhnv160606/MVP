import json

import groq
from groq import AsyncGroq

from .base import BaseLLM, LLMError, LLMResponse, ToolCall, llm_error_from, openai_usage


class GroqProvider(BaseLLM):
    def __init__(
        self,
        api_key: str,
        model: str,
        system_prompt: str | None = None,
        timeout_s: float = 180.0,
        max_retries: int = 1,
    ):
        self.client = AsyncGroq(api_key=api_key, timeout=timeout_s, max_retries=max_retries)
        self.model = model
        self.tools = []
        self.messages = [{"role": "system", "content": system_prompt}] if system_prompt else []
        self.pending_calls = {}
        self.system_prompt = system_prompt

    def set_tools(self, tools: list[dict]) -> None:
        self.tools = [{"type": "function", "function": tool} for tool in tools]

    async def generate(self, message: str | None = None) -> LLMResponse:

        if message:
            self.messages.append({"role": "user", "content": message})

        kwargs = {
            "model": self.model,
            "messages": self.messages,
            "temperature": 0.2,
        }

        if self.tools:
            kwargs["tools"] = self.tools
            kwargs["tool_choice"] = "auto"

        try:
            response = await self.client.chat.completions.create(**kwargs)
        except groq.GroqError as error:
            raise llm_error_from(error, "groq", self.model) from error

        if not getattr(response, "choices", None):
            raise LLMError(
                "Model không trả về choices",
                reason="empty_response",
                provider="groq",
                model=self.model,
            )
        assistant = response.choices[0].message
        if not assistant.content and not assistant.tool_calls:
            raise LLMError(
                f"Model trả lời rỗng (finish_reason={getattr(response.choices[0], 'finish_reason', None)!r}).",
                reason="empty_response",
                provider="groq",
                model=self.model,
            )

        calls = []
        serialized_calls = []

        for call in assistant.tool_calls or []:
            serialized_calls.append(
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments,
                    },
                }
            )

            try:
                arguments = json.loads(call.function.arguments)
                if not isinstance(arguments, dict):
                    arguments = {}
            except json.JSONDecodeError:
                arguments = {}

            calls.append(
                ToolCall(
                    id=call.id,
                    name=call.function.name,
                    arguments=arguments,
                )
            )

        assistant_message = {
            "role": "assistant",
            "content": assistant.content,
        }

        if serialized_calls:
            assistant_message["tool_calls"] = serialized_calls
        self.messages.append(assistant_message)

        self.pending_calls = {call.id: call.name for call in calls}

        return LLMResponse(
            text=assistant.content or "",
            tool_calls=calls,
            usage=openai_usage(getattr(response, "usage", None)),
            reasoning=getattr(assistant, "reasoning", None) or "",
            model=getattr(response, "model", None) or self.model,
        )

    def add_tool_results(self, results: list[tuple[str, dict]]) -> None:

        expected = set(self.pending_calls)
        received = {call_id for call_id, _ in results}

        if expected != received:
            missing_tools = expected - received
            raise ValueError(
                f"Tool results mismatch: missing={missing_tools}, unexpected={received - expected}"
            )

        self._sent_tool_chars = {}
        for call_id, result in results:
            content = json.dumps(result, ensure_ascii=False, default=str)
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

    async def close(self) -> None:
        await self.client.close()

    def load_history(self, message):
        self.pending_calls = {}

        base = [{"role": "system", "content": self.system_prompt}] if self.system_prompt else []
        self.messages = [*base, *message]
