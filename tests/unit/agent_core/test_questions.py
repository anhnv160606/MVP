"""M63 — model tự hỏi kỹ sư kèm nút trả lời; bấm nút là gửi đúng chữ trên nút (LLM giả)."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from agent_core.context import ASK_AGAIN, BUTTONS_TEXT, REVIEW_TEXT
from agent_core.providers.base import ProviderError
from agent_core.providers.scripted import ScriptedProvider, Step
from api.app import create_app
from contracts.agent import ChatMessage
from contracts.common import ErrorCode
from tests.support.agent import devices_world, said, set_form

QUESTION = "Bạn muốn tôi làm tiếp tủ điện không?"
GO_ON = "Đồng ý, đi tiếp sang tủ điện"
OPTIONS = [GO_ON, "Tôi muốn sửa thiết bị"]
ASK = ("ask_engineer", {"question": QUESTION, "options": OPTIONS})


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return devices_world(tmp_path_factory.mktemp("questions"))


def asked(heard):
    return [m.ask for m in heard.messages if m.ask is not None]


def test_a_question_ends_the_turn_with_text_and_buttons(world):
    steps = [
        Step(calls=[("placement_get_draft", {"limit": 2})]),
        Step(text="Đã xong.", calls=[ASK]),
    ]
    outcome, heard, provider = world.run(steps, world.turn(said("Thiết bị sao rồi?")))
    assert (outcome.status, provider.finished) == ("done", True)
    assert outcome.text == f"Đã xong.\n\n{QUESTION}"  # câu hỏi có trong phần chữ
    assert [(a.question, a.options) for a in asked(heard)] == [(QUESTION, OPTIONS)]
    said_last, result = heard.messages[-2:]
    assert said_last.content == outcome.text and said_last.tool_calls[0].name == "ask_engineer"
    assert result.ok and result.tool_call_id == said_last.tool_calls[0].call_id
    assert [e["name"] for e in heard.of("tool_start")] == ["placement_get_draft"]


def test_the_question_is_not_said_twice(world):
    outcome, _heard, _ = world.run(
        [Step(text=f"Đã xong. {QUESTION}", calls=[ASK])], world.turn(said("Sao rồi?"))
    )
    assert outcome.text == f"Đã xong. {QUESTION}"


def test_a_plain_answer_has_no_buttons_and_costs_no_extra_call(world):
    outcome, heard, provider = world.run([Step(text="Có 12 đèn.")], world.turn(said("Có mấy đèn?")))
    assert outcome.text == "Có 12 đèn." and provider.finished and asked(heard) == []


def test_a_question_without_buttons_is_asked_for_them_once(world):
    steps = [Step(text=f"Đã xong. {QUESTION}"), Step(text="Đây ạ", calls=[ASK])]
    outcome, heard, provider = world.run(steps, world.turn(said("Sao rồi?")))
    first, second = provider.requests
    assert "ask_engineer" in [t["name"] for t in first.tools]
    assert [t["name"] for t in second.tools] == ["ask_engineer"]
    assert second.messages[-1].content == BUTTONS_TEXT
    assert outcome.text == f"Đã xong. {QUESTION}"
    assert [m.content for m in heard.messages if m.role == "assistant"] == [outcome.text, ""]
    assert asked(heard)[0].options == OPTIONS


@pytest.mark.parametrize(
    "second",
    [
        Step(text="Không."),
        Step(calls=[("ask_engineer", {"question": QUESTION, "options": []})]),
        Step(text="dở", error=ProviderError(ErrorCode.LLM_AUTH_FAILED)),
    ],
)
def test_the_answer_stands_when_no_buttons_come(world, second):
    steps = [Step(text=QUESTION), second]
    outcome, heard, provider = world.run(steps, world.turn(said("Sao rồi?")))
    assert (outcome.status, outcome.text, provider.finished) == ("done", QUESTION, True)
    assert [m.content for m in heard.messages] == [QUESTION] and asked(heard) == []


@pytest.mark.parametrize(
    "arguments",
    [
        "{hỏng",
        {"question": QUESTION},
        {"question": " ", "options": OPTIONS},
        {"question": QUESTION, "options": []},
        {"question": QUESTION, "options": ["Có", "có"]},
        {"question": QUESTION, "options": list("abcde")},
        {"question": QUESTION, "options": ["x" * 81]},
        {"question": QUESTION, "options": [1]},
        {"question": QUESTION, "options": OPTIONS, "value": "duyệt"},
    ],
)
def test_a_bad_question_comes_back_to_the_model(world, arguments):
    steps = [Step(calls=[("ask_engineer", arguments)]), Step(text="Thôi, không hỏi nữa.")]
    outcome, heard, _ = world.run(steps, world.turn(said("Sao rồi?")))
    assert outcome.status == "done" and asked(heard) == []
    [(_name, body)] = heard.results()
    assert body["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


def test_a_question_next_to_other_work_waits(world):
    steps = [Step(calls=[("placement_get_draft", {"limit": 2}), ASK]), Step(text="Xong.")]
    _outcome, heard, _ = world.run(steps, world.turn(said("Sao rồi?")))
    first, second = heard.results()
    assert first[1]["status"] == "ok" and second[1]["status"] == "error" and asked(heard) == []


def test_a_question_asked_before_the_review_must_be_asked_again(world):
    pressed = ChatMessage(role="user", origin="event", content="Kỹ sư đã nộp bảng hỏi.")
    steps = [Step(text="Xong.", calls=[ASK]), Step(text="Tôi chưa rà được.")]
    _outcome, _heard, provider = world.run(steps, world.turn(pressed))
    nudge = provider.requests[1].messages[-1].content
    assert REVIEW_TEXT in nudge and ASK_AGAIN in nudge


# --- qua API: câu hỏi nằm ở kho, nút cũ hết hiệu lực ----------------------------------------------


class Chat:
    def __init__(self, world, steps):
        for name in ("agent_conversations", "agent_messages", "agent_runs", "agent_steps"):
            world.backend.client.tables[name] = []
        self.world, self.provider = world, ScriptedProvider(steps)
        self.url = f"/projects/{world.project_id}/agent"

    def open(self) -> TestClient:
        app = create_app(
            self.world.settings, backend=self.world.backend, agent_provider=self.provider
        )
        return TestClient(app)

    def read(self, api):
        deadline = time.monotonic() + 60
        while (body := api.get(self.url).json())["conversation"]["status"] == "running":
            assert time.monotonic() < deadline, "quá giờ"
            time.sleep(0.02)
        return body

    def say(self, api, text):
        assert api.post(f"{self.url}/messages", json={"text": text}).status_code == 202
        return self.read(api)

    def press(self, api, question, option=0):
        body = {k: question[k] for k in ("conversation_id", "seq")}
        return api.post(f"{self.url}/answers", json={**body, "option": option})


def closed(response):
    return (response.status_code, response.json()["error"]["code"]) == (409, "QUESTION_CLOSED")


def test_pressing_a_button_sends_its_words_as_the_engineer(world):
    chat = Chat(world, [Step(text="Đã xong.", calls=[ASK]), Step(text="Vâng, bạn sửa đi.")])
    with chat.open() as api:
        question = chat.say(api, "Sao rồi?")["question"]
        assert (question["question"], question["options"]) == (QUESTION, OPTIONS)
    with chat.open() as api:  # Workbench khởi động lại: câu hỏi đọc từ kho, không từ RAM
        assert chat.read(api)["question"] == question
        assert closed(chat.press(api, question, 2)) and closed(
            chat.press(api, {**question, "conversation_id": "khac"})
        )
        assert chat.press(api, question, 1).status_code == 202
        body = chat.read(api)
        assert body["question"] is None and closed(chat.press(api, question, 1))
    assert [(i["role"], i["text"]) for i in body["items"]] == [
        ("engineer", "Sao rồi?"),
        ("assistant", f"Đã xong.\n\n{QUESTION}"),
        ("engineer", OPTIONS[1]),
        ("assistant", "Vâng, bạn sửa đi."),
    ]
    stored = [r["content"] for r in world.backend.client.tables["agent_messages"]]
    pressed = next(m for m in stored if m["content"] == OPTIONS[1])
    assert pressed["origin"] == "engineer" and pressed["message_id"]


def test_typing_instead_closes_the_buttons(world):
    chat = Chat(world, [Step(text="Đã xong.", calls=[ASK]), Step(text="Có 12 đèn.")])
    with chat.open() as api:
        question = chat.say(api, "Sao rồi?")["question"]
        assert chat.say(api, "Mấy đèn?")["question"] is None
        assert closed(chat.press(api, question))


def test_buttons_asked_for_later_leave_no_empty_line(world):
    chat = Chat(world, [Step(text=QUESTION), Step(calls=[ASK])])
    with chat.open() as api:
        body = chat.say(api, "Sao rồi?")
    assert [i["text"] for i in body["items"]] == ["Sao rồi?", QUESTION]
    assert body["question"]["options"] == OPTIONS


def test_the_pressed_button_is_the_quote_that_goes_on(tmp_path):
    """Chữ trên nút dùng được làm request_quote của stage_continue, và vẫn không duyệt gì."""
    world = devices_world(tmp_path)
    go = {
        "stage": "devices",
        "expected_version": world.draft()["version"],
        "request_quote": GO_ON,
    }
    chat = Chat(
        world,
        [
            Step(text="Đã xong.", calls=[ASK]),
            Step(calls=[("stage_continue", go)]),
            Step(text="Cần đặt tủ tổng trước."),
            Step(text="Cần đặt tủ tổng trước."),
        ],
    )
    with chat.open() as api:
        chat.press(api, chat.say(api, "Sao rồi?")["question"])
        body = chat.read(api)
    done = next(i for i in body["items"] if i["role"] == "tool")
    assert (done["name"], done["ok"]) == ("stage_continue", True)
    overview = world.host.overview(world.project_id)
    assert overview["current_stage"] == "panels"
    states = world.backend.client.tables["stage_states"]
    assert not any(s.get("approved_version") for s in states if s["stage"] != "questionnaire")


def test_repair_after_a_question_drops_its_buttons():
    """Câu hỏi đưa ra rồi lõi còn nhắc sửa lỗi: nút của câu cũ không được sống lại."""
    from agent_core.conversation import open_question
    from contracts.agent import Conversation, EngineerQuestion, StoredMessage

    ask = EngineerQuestion(question=QUESTION, options=OPTIONS)
    messages = [
        said("ok"),
        ChatMessage(role="assistant", content=QUESTION, ask=ask),
        ChatMessage(role="user", origin="event", content=REVIEW_TEXT),
        ChatMessage(role="assistant", content="Đã rà xong."),
    ]
    rows = [StoredMessage(seq=i, created_at="t", message=m) for i, m in enumerate(messages)]
    idle = Conversation(
        conversation_id="c", project_id="p", status="idle", token_limit=1, created_at="t"
    )
    assert open_question(idle, rows) is None and open_question(None, []) is None
    assert open_question(idle, [*rows[:2], rows[3]]) == rows[1]  # câu báo thêm của code
    assert open_question(idle.model_copy(update={"status": "running"}), rows[:2]) is None


def test_an_edit_does_not_hide_a_question(world):
    """Kỹ sư sửa mặt bằng xong vẫn bấm trả lời được: chỉ tin nhắn mới đóng câu hỏi."""
    chat = Chat(world, [Step(text="Đã xong.", calls=[ASK])])
    with chat.open() as api:
        question = chat.say(api, "Sao rồi?")["question"]
        draft = world.draft()
        device = next(d for d in draft["payload"]["devices"] if not d["meta"]["locked_fields"])
        body = {
            "expected_version": draft["version"],
            "operations": [set_form(device["device_id"], {"name": "Tên mới"})],
        }
        url = f"/projects/{world.project_id}/stages/devices/draft/operations"
        assert api.post(url, json=body).status_code == 200
        assert json.dumps(api.get(chat.url).json()["question"]) == json.dumps(question)
