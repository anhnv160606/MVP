"""M44 — phần rời của lõi agent: provider kiểu OpenAI, trích lời, rút gọn lịch sử, prompt."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from agent_core.budget import TokenBudget
from agent_core.context import (
    FULL_TURNS,
    MAX_IMAGES,
    NUDGE,
    OLD_TOOLS_TITLE,
    OLD_TURNS,
    REVIEW_TEXT,
    SURVEY_SECTION,
    compact,
    own_words,
    skill_text,
    system_prompt,
)
from agent_core.providers.base import ChatRequest, Finished, ProviderError, TextDelta
from agent_core.providers.openai_compatible import OpenAICompatibleProvider
from agent_core.tools import (
    MAX_RESULT_CHARS,
    brief_routes,
    pack,
    quote_is_real,
    slim,
    tells_to_go_on,
)
from agent_core.trace import Scrubber
from config.settings import Settings
from contracts.agent import ChatMessage, ToolCall
from contracts.common import ErrorCode
from tests.support.agent import said

KEY = "sk-khoa-gia-0123456789"


def chunk(delta, *, finish=None, usage=None):
    return {
        "id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m",
        "choices": [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": finish}],
        "usage": usage,
    }  # fmt: skip


def answer(handler, request=None):
    """Đọc hết một lần gọi qua HTTP giả."""
    provider = OpenAICompatibleProvider(
        "https://llm.example/v1", SecretStr(KEY), "qwen-thu",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )  # fmt: skip

    async def read():
        found = request or ChatRequest(system="S", messages=[said("Chào")])
        return [event async for event in provider.complete(found)]

    return asyncio.run(read())


def test_openai_stream_is_translated():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        call = {"index": 0, "id": "c1", "function": {"name": "design_changes", "arguments": '{"li'}}
        rest = {"index": 0, "function": {"arguments": 'mit": 2}'}}
        usage = {"prompt_tokens": 90, "completion_tokens": 12, "total_tokens": 102,
                 "prompt_tokens_details": {"cached_tokens": 40}}  # fmt: skip
        rows = [
            chunk({"role": "assistant", "content": "Để tôi "}),
            chunk({"content": "xem."}),
            chunk({"tool_calls": [call]}),
            chunk({"tool_calls": [rest]}, finish="tool_calls"),
            chunk(None, usage=usage),
        ]
        body = "".join(f"data: {json.dumps(r)}\n\n" for r in rows) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    history = [
        ChatMessage(role="user", content="Nhìn mặt bằng", images=["data:image/png;base64,AAAA"]),
        ChatMessage(role="assistant", tool_calls=[ToolCall(call_id="a", name="t", arguments="{}")]),
        ChatMessage(role="tool", content="{}", tool_call_id="a", tool_name="t"),
    ]
    tools = [{"name": "t", "description": "d", "parameters": {"type": "object"}}]
    events = answer(handler, ChatRequest(system="S", messages=history, tools=tools))
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Để tôi xem."
    call = next(e.call for e in events if hasattr(e, "call"))
    assert (call.call_id, call.name, call.arguments) == ("c1", "design_changes", '{"limit": 2}')
    usage = next(e.usage for e in events if hasattr(e, "usage"))
    assert (usage.input_tokens, usage.output_tokens, usage.cached_tokens) == (90, 12, 40)
    assert events[-1] == Finished("tool_calls")
    assert seen["enable_thinking"] is False and seen["stream_options"] == {"include_usage": True}
    system, picture, asked, result = seen["messages"]
    assert system == {"role": "system", "content": "S"}
    assert [p["type"] for p in picture["content"]] == ["image_url", "text"]
    assert asked["tool_calls"][0]["function"] == {"name": "t", "arguments": "{}"}
    assert result == {"role": "tool", "tool_call_id": "a", "content": "{}"}
    assert seen["tools"] == [{"type": "function", "function": tools[0]}]


@pytest.mark.parametrize(
    ("status", "body", "code", "retryable"),
    [
        (401, {"code": "invalid_api_key"}, ErrorCode.LLM_AUTH_FAILED, False),
        (403, {"code": "AllocationQuota.FreeTierOnly"}, ErrorCode.LLM_QUOTA_EXHAUSTED, False),
        (400, {"code": "Arrearage"}, ErrorCode.LLM_QUOTA_EXHAUSTED, False),
        (429, {"code": "insufficient_quota"}, ErrorCode.LLM_RATE_LIMITED, True),
        (429, {"code": "Throttling.AllocationQuota"}, ErrorCode.LLM_RATE_LIMITED, True),
        (429, {"code": "rate_limit"}, ErrorCode.LLM_RATE_LIMITED, True),
        (400, {"code": "bad"}, ErrorCode.LLM_BAD_REQUEST, False),
        (503, {}, ErrorCode.LLM_UNAVAILABLE, True),
    ],
)
def test_provider_errors_are_coded_and_hide_the_text(status, body, code, retryable):
    error = {"error": {"message": f"Incorrect API key provided: {KEY}", **body}}
    with pytest.raises(ProviderError) as caught:
        answer(lambda _request: httpx.Response(status, json=error))
    assert (caught.value.code, caught.value.retryable) == (code, retryable)
    assert KEY not in str(caught.value) and caught.value.__cause__ is None


def test_lost_connection_can_be_retried():
    def handler(request):
        raise httpx.ConnectError("mất mạng", request=request)

    with pytest.raises(ProviderError) as caught:
        answer(handler)
    assert caught.value.code == ErrorCode.LLM_UNAVAILABLE and caught.value.retryable


def test_the_wait_the_provider_asks_for_is_kept():
    error = {"error": {"message": "x", "code": "limit_requests"}}
    with pytest.raises(ProviderError) as caught:
        answer(lambda _r: httpx.Response(429, json=error, headers={"retry-after": "7"}))
    assert caught.value.retry_after_s == 7


class Stream(httpx.AsyncByteStream):
    """Dòng trả lời bị đứt: phát ``rows`` rồi ném lỗi, hoặc kết thúc êm mà không có [DONE]."""

    def __init__(self, rows, error=None):
        self.rows, self.error = rows, error

    async def __aiter__(self):
        for row in self.rows:
            yield f"data: {json.dumps(row)}\n\n".encode()
        if self.error is not None:
            raise self.error


@pytest.mark.parametrize(
    ("delta", "error"),
    [
        ({"content": "Phòng khách có"}, httpx.ReadTimeout("chậm")),
        ({"content": "Phòng khách có"}, httpx.RemoteProtocolError("đứt")),
        ({"content": "Phòng khách có"}, None),
        ({"tool_calls": [{"index": 0, "id": "c", "function": {"name": "stage_start"}}]}, None),
    ],
)
def test_stream_that_breaks_off_is_an_error_not_an_answer(delta, error):
    headers = {"content-type": "text/event-stream"}
    with pytest.raises(ProviderError) as caught:
        answer(
            lambda _r: httpx.Response(200, headers=headers, stream=Stream([chunk(delta)], error))
        )
    assert caught.value.code == ErrorCode.LLM_UNAVAILABLE and caught.value.retryable


def test_quote_must_be_what_the_engineer_said():
    message = "Dời ổ cắm bếp sang trái 30 cm giúp tôi"
    assert quote_is_real("dời ổ cắm bếp sang trái 30 cm", message)
    assert quote_is_real("“Dời ổ cắm bếp, sang trái”", message)
    assert quote_is_real("ừ", "Ừ")  # câu ngắn: trọn tin nhắn
    assert not quote_is_real("dời ổ", message)
    assert not quote_is_real("dời ổ cắm phòng ngủ sang trái", message)
    assert not quote_is_real("cắm bếp sang trá", message)  # cắt giữa từ
    assert not quote_is_real("ừ", "Khoan đã")
    assert not quote_is_real("...", message) and not quote_is_real("ừ", "")


@pytest.mark.parametrize(
    ("message", "real"),
    [
        ("Đừng dời ổ cắm bếp sang trái nhé", False),
        ("Khoan hãy dời ổ cắm bếp sang trái", False),
        ("Tôi không muốn dời ổ cắm bếp sang trái", False),
        ("Không, dời ổ cắm bếp sang trái", True),  # sửa lời agent, không phải ngăn
        ("Chỗ này chưa ổn. Dời ổ cắm bếp sang trái", True),
        ("Đừng dời ổ cắm bếp sang trái. À thôi, dời ổ cắm bếp sang trái", True),
    ],
)
def test_quote_cannot_drop_the_word_that_forbids(message, real):
    assert quote_is_real("dời ổ cắm bếp sang trái", message) is real


@pytest.mark.parametrize(
    ("message", "go"),
    [
        ("Đồng ý, đi tiếp", True),
        ("ok", True),
        ("Không sửa gì nữa, đi tiếp đi", True),
        ("Khoan đi tiếp đã", False),
        ("Chưa vội sang tủ điện", False),
        ("Tôi không đồng ý với chỗ này", False),
    ],
)
def test_words_that_hold_back_are_not_a_go_ahead(message, go):
    assert tells_to_go_on(message) is go


def test_slim_keeps_zero_and_false():
    kept = slim(
        {"a": None, "b": 0, "c": False, "d": [], "project_name": "Nhà ông X", "e": {"f": None}}
    )
    assert kept == {"b": 0, "c": False}


def turn(n):
    call = ToolCall(call_id=f"c{n}", name="placement_get_draft", arguments="{}")
    return [
        said(f"câu {n}"),
        ChatMessage(role="assistant", tool_calls=[call]),
        ChatMessage(role="tool", content=f"{n}" + "x" * 3000, tool_call_id=f"c{n}",
                    tool_name="placement_get_draft", ok=True, summary=f"bản nháp v{n}"),
        ChatMessage(role="assistant", content=f"trả lời {n}"),
    ]  # fmt: skip


def test_old_turns_shrink_to_one_line_per_tool():
    history = [m for n in range(8) for m in turn(n)]
    shown = compact(history)
    text = "\n".join(m.content for m in shown)
    assert "câu 0" in text and "trả lời 0" in text and "placement_get_draft: bản nháp v0" in text
    assert text.count("x" * 3000) == FULL_TURNS
    for message in shown[: -4 * FULL_TURNS]:
        assert message.role != "tool" and not message.tool_calls
    assert sum(len(m.content) for m in shown) < sum(len(m.content) for m in history) / 2
    # bản ghi tool không bao giờ nằm trong lời trợ lý: model sẽ học theo và tự viết ra kết quả
    assert not [m for m in shown if m.role == "assistant" and "bản nháp v" in m.content]
    assert [m.role for m in shown[:3]] == ["user", "user", "assistant"]
    assert shown[1].origin == "event" and shown[1].content.startswith(OLD_TOOLS_TITLE)


def test_tool_records_faked_by_the_model_are_not_sent_back():
    fake = "(Đã gọi room_view: INVALID_TOOL_CALL: sai)"
    history = [
        said("câu 1"), ChatMessage(role="assistant", content=f"Không xem được.\n{fake}"),
        said("câu 2"), ChatMessage(role="assistant", content=fake),
        said("câu 3"),
    ]  # fmt: skip
    for sent in (history, [*history, *(m for n in range(3) for m in turn(n))]):
        shown = compact(sent)
        assert "Đã gọi" not in "".join(m.content for m in shown)
        assert "Không xem được." in [m.content for m in shown]
    kept = "Tôi đã gọi thợ.\n(Đã gọi điện cho kỹ sư)"
    assert own_words(kept) == kept


def test_every_tool_call_has_a_result_after_an_interruption():
    broken = turn(1)[:2]
    shown = compact([*broken, said("tiếp tục đi")])
    assert [m.role for m in shown] == ["user", "assistant", "tool", "user"]
    assert "Đọc lại tình trạng" in shown[2].content and shown[2].tool_call_id == "c1"


def test_only_the_latest_images_are_sent():
    pictures = [
        ChatMessage(role="user", content=str(n), images=["data:image/png;base64,AA"])
        for n in range(MAX_IMAGES)
    ]
    more = [pictures[0], ChatMessage(role="assistant", content="ừ"), *pictures]
    nudge = [m.model_copy(update={"origin": "event", "content": NUDGE}) for m in more]
    assert [len(m.images) for m in compact(nudge)] == [0, 0] + [1] * MAX_IMAGES


def test_prompt_uses_the_shared_skills():
    survey, sizing = system_prompt("questionnaire"), system_prompt("sizing")
    assert f"## {SURVEY_SECTION}" in survey and f"## {SURVEY_SECTION}" not in sizing
    assert skill_text("design-sizing") in sizing and skill_text("design-sizing") not in survey
    assert "## Sửa bản nháp" in sizing and not sizing.startswith("---")


def test_scrubber_hides_known_keys_and_pictures():
    clean = Scrubber(["khoa-tu-host"]).value(
        {"a": ["khoa-tu-host", "sk-abcdefgh"], "b": "data:image/png;base64," + "A" * 500, "c": 3}
    )
    assert clean["a"] == ["***", "***"] and clean["c"] == 3
    assert clean["b"].startswith("[ảnh sha256:") and "AAAA" not in clean["b"]


def test_settings_need_all_three_values():
    assert not Settings(_env_file=None).llm_configured
    full = Settings(
        _env_file=None, llm_base_url="https://llm.example/v1", llm_api_key=KEY, llm_model="m"
    )
    assert full.llm_configured and full.agent_max_session_tokens == 500_000
    assert full.agent_max_turn_tokens == 120_000
    assert KEY not in repr(full)


def test_long_result_is_cut_by_rows_and_says_where_to_go_on():
    rows = [{"id": n, "text": "x" * 500} for n in range(60)]
    page = {"offset": 5, "limit": 60, "total": 100, "next_offset": 65}
    output = pack({"status": "ok", "data": {"items": rows, "version": 3}, "page": page})
    body = json.loads(output.content)
    kept = len(body["data"]["items"])
    assert len(output.content) <= MAX_RESULT_CHARS and 10 < kept < 60
    assert body["data"]["items"] == rows[:kept] and body["page"]["next_offset"] == 5 + kept
    assert "60" in body["cut"]["lists"]["data.items"] and output.summary == "bản nháp v3"


def test_cut_keeps_errors_before_warnings():
    issues = [{"severity": "warning", "message": "w" * 300}] * 60
    issues.append({"severity": "error", "message": "lỗi quan trọng"})
    output = pack({"status": "ok", "data": {"validation": {"issues": issues}}})
    assert json.loads(output.content)["data"]["validation"]["issues"][0]["severity"] == "error"


def test_one_huge_text_is_still_valid_json():
    output = pack({"status": "ok", "data": {"text": 'a"' * 20_000}})
    assert "partial" in json.loads(output.content)


def test_what_the_engineer_asked_long_ago_is_remembered():
    count = FULL_TURNS + OLD_TURNS + 5
    shown = compact([m for n in range(count) for m in turn(n)])
    assert shown[0].origin == "event" and "- câu 0\n" in shown[0].content
    assert "trả lời 0" not in "".join(m.content for m in shown)


def test_reminder_does_not_count_as_a_turn():
    history = [m for n in range(FULL_TURNS) for m in turn(n)]
    history.insert(-1, ChatMessage(role="user", origin="event", content=REVIEW_TEXT))
    assert compact(history)[0].content == "câu 0"
    assert sum("x" * 3000 in m.content for m in compact(history)) == FULL_TURNS


# --- M52: gửi ít hơn ------------------------------------------------------------------------------


def test_many_warnings_of_one_kind_are_counted_but_errors_are_all_shown():
    def issue(severity, code, n):
        return {"severity": severity, "code": code, "message": str(n)}

    issues = [issue("warning", "A", n) for n in range(9)] + [issue("info", "I", 0)]
    issues += [issue("error", "E", n) for n in range(7)]
    shown = slim({"issues": issues})["issues"]
    assert [i["code"] for i in shown[:7]] == ["E"] * 7
    assert [i.get("code") for i in shown[7:]] == ["A"] * 3 + [None]
    assert shown[-1]["more_of_same_code"] == {"A": 6}


def test_only_what_the_engine_placed_loses_its_meta():
    rows = [
        {"id": 1, "meta": {"origin": "rule", "locked_fields": []}},
        {"id": 2, "meta": {"origin": "rule", "locked_fields": ["name"]}},
    ]
    assert slim(rows) == [{"id": 1}, rows[1]]


def test_routes_are_lengths_by_zone_until_asked_by_id():
    def point(x):
        return {"x": x, "y": 0.0, "z": 2.5}

    segments = [
        {"zone": "ceiling", "length_m": 1.0, "start": point(0.0), "end": point(1.0)},
        {"zone": "ceiling", "length_m": 2.0, "start": point(1.0), "end": point(3.0)},
    ]
    data = {"items": [{"route_id": "r", "segments": segments}, {"riser_id": "t"}]}
    brief = brief_routes(data, detailed=False)["items"]
    assert brief == [{"route_id": "r", "length_by_zone_m": {"ceiling": 3.0}}, {"riser_id": "t"}]
    path = brief_routes(data, detailed=True)["items"][0]["path_m"]
    assert path == [[0.0, 0.0, 2.5], [1.0, 0.0, 2.5], [3.0, 0.0, 2.5]]


def test_the_same_reading_is_sent_once():
    def read(name, text):
        call = ToolCall(call_id=name, name="placement_get_draft", arguments="{}")
        result = ChatMessage(role="tool", tool_call_id=name, tool_name=call.name, content=text)
        return [ChatMessage(role="assistant", tool_calls=[call]), result]

    start = ChatMessage(role="user", content="xem", origin="engineer")
    shown = compact([start, *read("a", "x" * 3000), *read("b", "x" * 3000), *read("c", "y" * 3000)])
    texts = [m.content for m in shown if m.role == "tool"]
    assert texts[0].startswith("[Đã rút gọn]") and texts[1:] == ["x" * 3000, "y" * 3000]


def test_one_turn_cannot_spend_the_whole_conversation():
    request = ChatRequest(system="x" * 2500, messages=[], max_output_tokens=100)
    budget = TokenBudget(100_000, turn_limit=1_000)
    assert budget.turn_allows(request)  # lần đầu của lượt luôn được gọi
    budget.add(request, None, 0)
    assert not budget.turn_allows(request) and budget.allows(request)


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ('sizing_get_draft(section="lines")', ""),
        ("Để tôi xem.\n`room_view(space_id='a (b)')`", "Để tôi xem."),
        ("```python\nroom_view(\n  space_id='a'\n)\n```", ""),
        ('Xem nhé.\n<tool_call>\n{"name": "room_view", "arguments": {}}\n</tool_call>', "Xem nhé."),
        ("Tôi đã dùng room_view(space_id) để xem ảnh.", None),
        ("Ổ cắm (6 cái) ổn.\n- Phòng khách (tầng 1)", None),
    ],
)
def test_calls_written_as_text_are_not_words(text, left):
    assert own_words(text) == (text if left is None else left)
