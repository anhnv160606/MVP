"""M46 — chat trong Workbench qua API thật, LLM giả (docs/agent-flow.md §8)."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent_core.providers.base import ChatRequest
from agent_core.providers.scripted import ScriptedProvider, Step
from api.app import create_app
from tests.support.agent import World, devices_world, set_form
from tests.support.mcp_harness import create_project, full_playbook_backend


def client(world: World, provider: Any = None) -> TestClient:
    return TestClient(create_app(world.settings, backend=world.backend, agent_provider=provider))


def until(check: Callable[[], Any], timeout_s: float = 60) -> Any:
    deadline = time.monotonic() + timeout_s
    while not (found := check()):
        assert time.monotonic() < deadline, "quá giờ"
        time.sleep(0.05)
    return found


def finished(api: TestClient, url: str) -> dict[str, Any]:
    def idle() -> dict[str, Any] | None:
        body = api.get(url).json()
        return body if body["conversation"] and body["conversation"]["status"] == "idle" else None

    return until(idle)


def context_of(request: ChatRequest) -> dict[str, Any]:
    note = next(m for m in request.messages if m.content.startswith("[Dữ liệu hệ thống"))
    return dict(json.loads(note.content.split("\n", 1)[1]))


@pytest.fixture
def world(tmp_path) -> World:
    return devices_world(tmp_path)


def test_without_a_key_chat_explains_and_the_rest_still_works(world):
    with client(world) as api:
        url = f"/projects/{world.project_id}/agent"
        assert api.get(url).json() == {
            "configured": False,
            "model": None,
            "conversation": None,
            "turn_elapsed_s": None,
            "question": None,
            "items": [],
        }
        refused = api.post(f"{url}/messages", json={"text": "chào"})
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "LLM_NOT_CONFIGURED"
        assert api.get(f"/projects/{world.project_id}").status_code == 200
        assert api.get("/projects/khong-co/agent").status_code == 404


def test_agent_sees_what_the_engineer_just_moved(world):
    provider = ScriptedProvider([Step(text="Chào bạn."), Step(text="Tôi thấy bạn vừa đổi tên.")])
    url = f"/projects/{world.project_id}/agent"
    with client(world, provider) as api:
        assert api.post(f"{url}/messages", json={"text": "chào"}).status_code == 202
        finished(api, url)
        assert "ky_su_vua_doi" not in context_of(provider.requests[0])

        draft = world.draft()
        device = draft["payload"]["devices"][0]
        edited = api.post(
            f"/projects/{world.project_id}/stages/devices/draft/operations",
            json={
                "expected_version": draft["version"],
                "operations": [set_form(device["device_id"], {"name": "Ổ của kỹ sư"})],
            },
        )
        assert edited.status_code == 200, edited.text
        api.post(f"{url}/messages", json={"text": "tôi vừa làm gì?"})
        body = finished(api, url)
    seen = json.dumps(context_of(provider.requests[1])["ky_su_vua_doi"], ensure_ascii=False)
    assert "Ổ của kỹ sư" in seen
    assert [(i["role"], i["text"]) for i in body["items"]] == [
        ("engineer", "chào"),
        ("assistant", "Chào bạn."),
        ("engineer", "tôi vừa làm gì?"),
        ("assistant", "Tôi thấy bạn vừa đổi tên."),
    ]


def test_progress_and_text_reach_the_page_and_stop_works(world):
    class Slow(ScriptedProvider):
        async def complete(self, request: ChatRequest):  # noqa: ANN202
            async for event in super().complete(request):
                yield event
            if len(self.requests) == 2:
                await asyncio.sleep(60)  # model treo: chỉ nút Dừng mới kết thúc được

    provider = Slow([Step(calls=[("pipeline_get_status", {})]), Step(text="đang viết dở")])
    url = f"/projects/{world.project_id}/agent"
    with (
        client(world, provider) as api,
        api.websocket_connect(f"/projects/{world.project_id}/events") as socket,
    ):
        api.post(f"{url}/messages", json={"text": "xem giúp"})
        busy = api.post(f"{url}/messages", json={"text": "nữa"})
        assert (busy.status_code, busy.json()["error"]["code"]) == (409, "AGENT_BUSY")
        seen: list[dict[str, Any]] = []
        while not seen or seen[-1]["type"] != "turn_ended":
            event = socket.receive_json()
            if event["type"] != "agent":
                continue
            seen.append(event["payload"])
            if event["payload"]["type"] == "text_delta":
                assert api.post(f"{url}/stop").json() == {"stopping": True}
        body = finished(api, url)
    kinds = [e["type"] for e in seen]
    assert kinds.index("tool_start") < kinds.index("tool_result") < kinds.index("text_delta")
    assert body["conversation"]["last_outcome"]["status"] == "cancelled"
    tool = next(i for i in body["items"] if i["role"] == "tool")
    assert set(tool) == {"seq", "at", "role", "name", "ok", "text"}  # không trả kết quả thô
    assert "nữa" not in [i["text"] for i in body["items"]]


def test_button_events_are_server_text_and_never_engineer_words(world):
    # M47: lượt do nút bấm mở mà chưa rà thì bị nhắc một lần; lời nhắc không hiện trong chat
    provider = ScriptedProvider([Step(text="Tôi xem giai đoạn tủ điện.")] * 2)
    url = f"/projects/{world.project_id}/agent"
    with client(world, provider) as api:
        assert api.post(f"{url}/events", json={"kind": "duyệt đi"}).status_code == 400
        assert api.post(f"{url}/events", json={"kind": "agreed", "text": "x"}).status_code == 400
        assert api.post(f"{url}/events", json={"kind": "agreed"}).json()["started"]
        body = finished(api, url)
        shown = body["items"][0]
        assert (shown["role"], shown["text"]) == ("event", "Bạn đã bấm Đồng ý, đi tiếp")
        assert not any("Nhắc của hệ thống" in i["text"] for i in body["items"])
        limit = body["conversation"]["token_limit"]
        raised = api.post(f"{url}/limit", json={"token_limit": limit + 1})
        assert raised.json()["token_limit"] == limit + 1


def test_ticks_are_saved_as_draft_and_only_the_button_submits(tmp_path):
    settings, _client, backend = full_playbook_backend(tmp_path)
    project_id = create_project(settings, backend)
    seen: list[Any] = []

    def read(request: ChatRequest) -> bool:
        seen.append(json.loads(next(m.content for m in request.messages if m.role == "tool")))
        return True

    provider = ScriptedProvider(
        [
            Step(calls=[("questionnaire_get_template", {"include_answered": True})]),
            Step(text="Còn vài câu.", expect=read),
        ]
    )
    app = create_app(settings, backend=backend, agent_provider=provider)
    base = f"/projects/{project_id}/questionnaire"
    with TestClient(app) as api:
        template = api.get(f"{base}/template").json()["data"]
        question = next(
            q for q in template["questions"] if q["scope"] == "building" and q["choices"]
        )
        value = question["choices"][0]["value"]
        multi = question["answer_type"] == "multi_choice"
        answer = {
            "question_id": question["question_id"],
            "scope_id": None,
            "value": [value] if multi else value,
        }
        wrong = {"question_id": "khong.co", "scope_id": None, "value": 1}
        saved = api.post(
            f"{base}/draft",
            json={"model_revision": template["model_revision"], "answers": [answer, wrong]},
        ).json()
        assert (saved["version"], saved["saved"], len(saved["issues"])) == (1, 1, 1)
        stale = api.post(f"{base}/draft", json={"model_revision": "cu", "answers": [answer]})
        assert stale.status_code == 409
        draft = api.get(
            f"{base}/draft", params={"model_revision": template["model_revision"]}
        ).json()
        assert draft["current"] and draft["data"]["answers"][0]["source"] == "engineer"
        assert backend.questionnaires.current_revision(project_id) == 0  # lưu nháp không phải nộp

        url = f"/projects/{project_id}/agent"
        api.post(f"{url}/messages", json={"text": "còn thiếu gì?"})
        finished(api, url)
        assert backend.questionnaires.current_revision(project_id) == 0
    assert question["question_id"] in json.dumps(seen[0], ensure_ascii=False)
