"""F030 — API stage chuẩn §16.1 + WebSocket ``/projects/{id}/events`` trên IFC mẫu.

Store: fake Supabase + playbook giả; LLM giả lập theo kịch bản (stage ``devices``). Không cần mạng.
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase1_flow import FIXTURE, HALL, proposals
from tests.fakes.scripted_llm import call, factory, say
from tests.support.devices_script import upsert_call
from tests.support.playbook_fixture import fake_playbook_client
from tools.phase1.placement_drafts import device_id_for


def make_app(tmp_path, **settings_kwargs):
    client = fake_playbook_client()
    settings = Settings(
        _env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=6, **settings_kwargs
    )
    llm_factory = factory(
        [
            call("devices_get_room_brief", {"space_id": HALL}),
            upsert_call(proposals(), "api-1"),
            say("Đã lưu bản nháp."),
        ]
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    return create_app(settings, backend=backend), client, settings


@pytest.fixture
def app(tmp_path):
    application, client, settings = make_app(tmp_path)
    with TestClient(application) as api:
        yield api, client, settings


def create_project(api, headers=None) -> str:
    with FIXTURE.open("rb") as stream:
        created = api.post(
            "/projects",
            data={"name": "api-f030"},
            files={"file": (FIXTURE.name, stream, "application/octet-stream")},
            headers=headers or {},
        )
    assert created.status_code == 201, created.text
    return created.json()["project_id"]


def submit_questionnaire(api, project_id: str) -> None:
    template = api.get(f"/projects/{project_id}/questionnaire/template").json()["data"]
    submitted = api.post(
        f"/projects/{project_id}/questionnaire/submit",
        json={
            "model_revision": template["model_revision"],
            "expected_revision": None,
            "answers": [
                {"question_id": "supply.phases", "value": "1"},
                {"question_id": "supply.earthing_system", "value": "TT"},
                {
                    "question_id": "load.TẢI-002",
                    "scope_id": HALL,
                    "value": {"count": 1, "p_w": 150},
                },
            ],
        },
    )
    assert submitted.status_code == 200, submitted.text


def stage_of(api, project_id: str, stage: str) -> dict:
    state = api.get(f"/projects/{project_id}").json()
    return next(s for s in state["stages"] if s["stage"] == stage)


def collect_until_done(ws) -> list[dict]:
    events = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if event["type"] in {"done", "error"} and not event.get("replayed"):
            return events


def test_stage_run_events_draft_and_approve(app):
    api, client, settings = app
    project_id = create_project(api)
    listed = api.get("/projects").json()["items"]
    assert [p["project_id"] for p in listed] == [project_id]
    submit_questionnaire(api, project_id)

    # Chạy nền: 202 + run_id; tiến trình qua WebSocket với seq tăng dần.
    with api.websocket_connect(f"/projects/{project_id}/events") as ws:
        started = api.post(
            f"/projects/{project_id}/stages/devices/run", json={"message": "Đặt thiết bị"}
        )
        assert started.status_code == 202, started.text
        run_id = started.json()["run_id"]
        live = [e for e in collect_until_done(ws) if not e.get("replayed")]
    assert {e["run_id"] for e in live} == {run_id}
    assert [e["seq"] for e in live] == list(range(len(live)))
    types = [e["type"] for e in live]
    assert types[0] == "stage_status" and types[-1] == "done"
    assert {"tool_start", "tool_result", "message"} <= set(types)
    saved = next(e for e in live if e["type"] == "tool_result")
    assert set(saved["payload"]["result"]) == {"status", "issues"}  # chỉ tóm tắt
    assert stage_of(api, project_id, "devices")["status"] == "in_review"

    # Đọc lại sau reload: từ pipeline_events, cùng seq; after_seq lọc phần đã có.
    stored = [r for r in client.tables["pipeline_events"] if r["run_id"] == run_id]
    assert sorted(r["seq"] for r in stored) == [e["seq"] for e in live]
    with api.websocket_connect(f"/projects/{project_id}/events?run_id={run_id}") as ws:
        replayed = [ws.receive_json() for _ in live]
    assert [(e["seq"], e["type"]) for e in replayed] == [(e["seq"], e["type"]) for e in live]
    assert all(e["replayed"] for e in replayed)
    with api.websocket_connect(f"/projects/{project_id}/events?run_id={run_id}&after_seq=2") as ws:
        ws.send_text("ping")
        tail = []
        while (event := ws.receive_json())["type"] != "pong":
            tail.append(event)
    assert [e["seq"] for e in tail] == [e["seq"] for e in live if e["seq"] > 2]

    # Draft: tóm tắt section + phân trang.
    base = f"/projects/{project_id}/stages/devices"
    draft = api.get(f"{base}/draft").json()
    assert draft["version"] == 1 and draft["stage_status"] == "in_review"
    # 2 thiết bị do LLM giả lưu + 1 ổ cắm A* engine tự đặt khi lưu phòng (F045, §10.10)
    assert draft["sections"]["devices"] == 3 and "devices" not in draft["payload"]
    page = api.get(f"{base}/draft", params={"section": "devices", "offset": 1, "limit": 1}).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    missing = api.get(f"{base}/draft", params={"section": "khong-co"})
    assert missing.status_code == 400 and missing.json()["error"]["code"] == "INVALID_INPUT"

    # Sửa draft (ModifyDraftInput) → version 2; sửa trên bản cũ → 409 VERSION_CONFLICT.
    op = {
        "op": "set",
        "entity_type": "device",
        "entity_id": device_id_for(project_id, "outlet-hall-1"),
        "path": "position_m",
        "value": {"x": 1.6677, "y": -0.9, "z": 0.4},
        "reason": "Dời xa cửa đi",
    }
    edited = api.post(f"{base}/draft/operations", json={"expected_version": 1, "operations": [op]})
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 2
    stale = api.post(f"{base}/draft/operations", json={"expected_version": 1, "operations": [op]})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"

    # Duyệt: bản cũ → 409; bản hiện tại → approved, người duyệt = settings.local_reviewer_id.
    plan_id = draft["plan_id"]
    old = api.post(f"{base}/approve", json={"plan_id": plan_id, "version": 1})
    assert old.status_code == 409
    approved = api.post(f"{base}/approve", json={"plan_id": plan_id, "version": 2})
    assert approved.status_code == 200, approved.text
    assert stage_of(api, project_id, "devices")["status"] == "approved"
    row = next(
        r
        for r in client.tables["design_revisions"]
        if r["stage"] == "devices" and r["version"] == 2
    )
    assert row["reviewed_by"] == str(settings.local_reviewer_id)
    again = api.post(f"{base}/approve", json={"plan_id": plan_id, "version": 2})
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_TRANSITION"

    # Lịch sử revision.
    history = api.get(f"{base}/revisions").json()["items"]
    assert [h["version"] for h in history] == [2, 1]
    assert history[0]["review_status"] == "approved" and history[1]["changes"] >= 0
    assert api.get(f"{base}/revisions/1").json()["payload"]["devices"]
    assert api.get(f"{base}/revisions/99").status_code == 404

    # Artifact: layer IFC tải được qua API.
    items = api.get(f"/projects/{project_id}/artifacts", params={"stage": "devices"}).json()
    layer = next(a for a in items["items"] if a["kind"] == "ifc_layer")
    assert layer["status"] == "ready" and layer["download_url"]
    downloaded = api.get(layer["download_url"])
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"ISO-10303-21")
    retry = api.post(f"/projects/{project_id}/artifacts/{layer['id']}/retry")
    assert retry.status_code == 409  # chỉ SLD lỗi mới render lại

    # Mở lại: devices → in_review.
    reopened = api.post(f"{base}/reopen", json={"reason": "đổi vị trí"})
    assert reopened.status_code == 200, reopened.text
    assert stage_of(api, project_id, "devices")["status"] == "in_review"


def test_stage_route_errors(app):
    api, _client, _settings = app
    unknown = "00000000-0000-4000-8000-0000000000ff"
    run = api.post(f"/projects/{unknown}/stages/devices/run", json={})
    assert run.status_code == 404 and run.json()["error"]["code"] == "NOT_FOUND"
    project_id = create_project(api)
    bad_stage = api.post(f"/projects/{project_id}/stages/khong-co/run", json={})
    assert bad_stage.status_code == 400
    extra = api.post(f"/projects/{project_id}/stages/devices/run", json={"x": 1})
    assert extra.status_code == 400 and extra.json()["error"]["issues"]
    # Chưa nộp bảng hỏi → devices chưa chạy được: transition không hợp lệ.
    blocked = api.post(f"/projects/{project_id}/stages/devices/run", json={})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "INVALID_TRANSITION"
    assert api.get(f"/projects/{project_id}/stages/devices/draft").status_code == 404
    with pytest.raises(Exception):  # noqa: B017 — project không tồn tại: WS bị đóng 1008
        with api.websocket_connect(f"/projects/{unknown}/events") as ws:
            ws.receive_json()


def test_bearer_token_required_when_configured(tmp_path):
    application, _client, _settings = make_app(tmp_path, api_token="s3cret-token")
    with TestClient(application) as api:
        assert api.get("/health").status_code == 200
        denied = api.get("/projects")
        assert denied.status_code == 401 and denied.json()["error"]["code"] == "UNAUTHORIZED"
        assert api.get("/projects", headers={"Authorization": "Bearer sai"}).status_code == 401
        ok = api.get("/projects", headers={"Authorization": "Bearer s3cret-token"})
        assert ok.status_code == 200 and ok.json() == {"items": []}


def test_cancel_and_busy_run(app):
    api, _client, _settings = app
    project_id = create_project(api)
    submit_questionnaire(api, project_id)
    first = api.post(f"/projects/{project_id}/stages/devices/run", json={})
    assert first.status_code == 202
    deadline = time.monotonic() + 60
    while stage_of(api, project_id, "devices")["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert stage_of(api, project_id, "devices")["status"] == "in_review"
    # Không còn lượt chạy: huỷ là transition không hợp lệ.
    cancel = api.post(f"/projects/{project_id}/stages/devices/cancel")
    assert cancel.status_code == 409
