"""Lỗi phía model hiện rõ cho kỹ sư (llm/base.py::LLMError, agent/agent.py::Agent._generate,
agent/orchestrator.py::_error_message)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
import openai
import pytest

from agent.agent import Agent
from agent.orchestrator import _error_code, _error_detail, _error_message
from contracts.common import ErrorCode
from llm.base import LLM_ERROR_CODE, LLMError, LLMResponse, classify_status, llm_error_from
from llm.openai_provider import OpenAIProvider
from tests.fakes.scripted_llm import ScriptedLLM, say
from tools.registry import ToolRegistry

REQUEST = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")


def status_error(status: int, body: dict) -> openai.APIStatusError:
    response = httpx.Response(status, request=REQUEST, json=body)
    cls = openai.RateLimitError if status == 429 else openai.APIStatusError
    return cls("Error code: %d" % status, response=response, body=body)


class Completions:
    def __init__(self, outcome):  # noqa: ANN001
        self.outcome = outcome

    async def create(self, **kwargs):  # noqa: ANN003, ANN201
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def provider_with(outcome) -> OpenAIProvider:  # noqa: ANN001
    provider = OpenAIProvider(api_key="test", model="nvidia/x:free")
    provider.client = SimpleNamespace(chat=SimpleNamespace(completions=Completions(outcome)))
    return provider


def generate_error(outcome) -> LLMError:  # noqa: ANN001
    with pytest.raises(LLMError) as info:
        asyncio.run(provider_with(outcome).generate("hi"))
    return info.value


def test_error_code_is_in_contract():
    assert LLM_ERROR_CODE == ErrorCode.LLM_FAILED.value


@pytest.mark.parametrize(
    ("status", "message", "reason"),
    [
        (401, "No auth credentials found", "auth"),
        (402, "Insufficient credits", "quota"),
        (429, "Rate limit exceeded: free-models-per-day", "quota"),
        (429, "Provider returned error", "rate_limit"),
        (504, "Gateway", "timeout"),
        (400, "maximum context length is 8192 tokens", "context_length"),
        (400, "invalid tool schema", "bad_request"),
        (502, "upstream", "provider"),
    ],
)
def test_classify_status(status, message, reason):  # noqa: ANN001
    assert classify_status(status, message) == reason


def test_openrouter_429_keeps_provider_message():
    body = {
        "error": {
            "code": 429,
            "message": "Provider returned error",
            "metadata": {
                "raw": "nemotron is temporarily rate-limited upstream",
                "provider_name": "Nvidia",
            },
        }
    }
    error = generate_error(status_error(429, body))
    assert error.code == "LLM_FAILED" and error.reason == "rate_limit" and error.status == 429
    assert "temporarily rate-limited upstream" in str(error) and "Nvidia" in str(error)
    assert error.model == "nvidia/x:free"


def test_timeout_becomes_llm_error():
    error = generate_error(openai.APITimeoutError(request=REQUEST))
    assert error.reason == "timeout" and "thời gian chờ" in str(error)


def test_connection_error_becomes_llm_error():
    error = generate_error(openai.APIConnectionError(request=REQUEST))
    assert error.reason == "connection"


def test_error_inside_http_200_body():
    response = SimpleNamespace(
        choices=None,
        model_extra={"error": {"code": 402, "message": "Insufficient credits"}},
    )
    error = generate_error(response)
    assert error.reason == "quota" and error.status == 402 and "Insufficient credits" in str(error)


def test_empty_answer_with_length_finish_reason():
    message = SimpleNamespace(content="", tool_calls=None, model_extra={})
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="length", model_extra={})],
        model="nvidia/x:free",
        model_extra={},
        usage=None,
    )
    error = generate_error(response)
    assert error.reason == "context_length" and "finish_reason='length'" in str(error)


def test_llm_error_from_genai_style_error():
    class APIError(Exception):
        code = 429
        message = "Resource has been exhausted (e.g. check quota)."

    error = llm_error_from(APIError(), "gemini", "gemini-x")
    assert error.reason == "quota" and error.status == 429 and error.provider == "gemini"


class SlowLLM(ScriptedLLM):
    def __init__(self, delay_s: float, outcome):  # noqa: ANN001
        super().__init__([])
        self.delay_s, self.outcome = delay_s, outcome

    async def generate(self, message: str | None = None) -> LLMResponse:
        await asyncio.sleep(self.delay_s)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def run_agent(llm, heartbeat_s: float = 0.01):  # noqa: ANN001, ANN201
    events: list[dict] = []
    agent = Agent(llm, ToolRegistry(), heartbeat_s=heartbeat_s)

    async def go():  # noqa: ANN202
        return await agent.run("chạy", on_event=events.append)

    return asyncio.run(go()), events


def test_agent_emits_heartbeat_while_waiting_for_model():
    text, events = run_agent(SlowLLM(0.05, say("xong")))
    phases = [e["phase"] for e in events if e["type"] == "phase"]
    assert text == "xong"
    assert phases[0] == "llm_call" and "llm_wait" in phases and phases[-1] == "llm_done"


def test_agent_surfaces_llm_error_message():
    failure = LLMError(
        "Rate limit exceeded", reason="rate_limit", provider="openrouter", status=429
    )
    with pytest.raises(LLMError):
        run_agent(SlowLLM(0, failure))
    assert _error_code(failure) == "LLM_FAILED"
    assert "Rate limit exceeded" in _error_message(failure)
    assert _error_detail(failure) == {
        "llm": {"reason": "rate_limit", "provider": "openrouter", "model": None, "status": 429}
    }


def test_agent_wraps_unknown_provider_exception():
    with pytest.raises(LLMError) as info:
        run_agent(SlowLLM(0, KeyError("choices")))
    assert info.value.reason == "provider" and "KeyError" in str(info.value)


def test_generic_error_message_does_not_leak_internals():
    assert _error_message(RuntimeError("postgres password=secret")) == (
        "RuntimeError (xem log backend)"
    )
