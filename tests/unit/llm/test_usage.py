"""F037 — đọc usage token từ phản hồi provider (llm/base.py, llm/openai_provider.py, llm/gemini_provider.py)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from llm.base import openai_usage
from llm.gemini_provider import gemini_usage
from llm.openai_provider import OpenAIProvider


class Usage(SimpleNamespace):
    model_extra: dict


def openrouter_usage() -> Usage:
    return Usage(
        prompt_tokens=1200,
        completion_tokens=80,
        prompt_tokens_details=SimpleNamespace(cached_tokens=1024),
        completion_tokens_details={"reasoning_tokens": 40},
        model_extra={"cost": 0.00042},
    )


def test_openai_usage_reads_cached_reasoning_and_cost():
    assert openai_usage(openrouter_usage()) == {
        "prompt_tokens": 1200,
        "completion_tokens": 80,
        "cached_tokens": 1024,
        "reasoning_tokens": 40,
        "cost_usd": 0.00042,
    }
    assert openai_usage(None) is None
    partial = openai_usage(SimpleNamespace(prompt_tokens=5, completion_tokens=None))
    assert partial["prompt_tokens"] == 5 and partial["cached_tokens"] is None


def test_gemini_usage_maps_fields():
    meta = SimpleNamespace(
        prompt_token_count=900,
        candidates_token_count=30,
        cached_content_token_count=None,
        thoughts_token_count=12,
    )
    assert gemini_usage(meta) == {
        "prompt_tokens": 900,
        "completion_tokens": 30,
        "cached_tokens": None,
        "reasoning_tokens": 12,
        "cost_usd": None,
    }
    assert gemini_usage(None) is None


class FakeCompletions:
    async def create(self, **kwargs):  # noqa: ANN003, ANN201
        call = SimpleNamespace(
            id="c1", function=SimpleNamespace(name="echo_value", arguments='{"text": "a"}')
        )
        message = SimpleNamespace(
            content="", tool_calls=[call], reasoning="suy luận", model_extra={}
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message)],
            usage=openrouter_usage(),
            model="nvidia/nemotron:free",
            model_extra={},
        )


def test_openai_provider_returns_usage_reasoning_and_sent_chars():
    provider = OpenAIProvider(api_key="test", model="m", max_tool_chars=50)
    provider.client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    response = asyncio.run(provider.generate("hi"))
    assert response.usage["prompt_tokens"] == 1200 and response.usage["cost_usd"] == 0.00042
    assert response.reasoning == "suy luận" and response.model == "nvidia/nemotron:free"
    provider.add_tool_results([("c1", {"status": "ok", "data": "x" * 500})])
    sent = provider.sent_tool_chars()["c1"]
    assert sent == len(provider.messages[-1]["content"]) and sent < 500
