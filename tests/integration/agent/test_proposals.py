"""F019 — Agent đề xuất thay đổi qua API trên IFC mẫu, fake Supabase, LLM giả lập.

Agent stage ``panels`` gọi ``pipeline_propose_change`` (tool chung) → ``change_proposals``
``pending``; kỹ sư ``POST /projects/{id}/proposals/{pid}/accept|reject``; chấp nhận mở lại stage
đích và gắn ``suggested_actions`` làm feedback cho lượt chạy kế tiếp của stage đó.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase2_flow import approve_devices, device_proposals, stages
from tests.fakes.scripted_llm import ScriptedLLM, call, factory, say
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client

ACTION = "Dời đèn sảnh về giữa phòng để rút ngắn mạch"
ISSUE = {
    "code": "PANEL_LOCATION_INVALID",
    "severity": "error",
    "message": "Không có vị trí tủ hợp lệ gần tâm tải",
    "entity_type": "panel",
    "entity_id": "T1",
}


def propose(reason: str, action: str, call_id: str):
    return call(
        "pipeline_propose_change",
        {
            "target_stage": "devices",
            "reason": reason,
            "evidence": [ISSUE],
            "suggested_actions": [action],
        },
        call_id,
    )


def moved_devices():
    devices = device_proposals()
    devices[1]["position"] = {**devices[1]["position"], "x": 3.8}
    return devices


def check_feedback(llm: ScriptedLLM):
    # Feedback nằm trong prompt hệ thống (dữ liệu, không phải chỉ dẫn).
    assert ACTION in (llm.system_prompt or "")
    return call("placement_save_draft", {"proposals": moved_devices(), "request_id": "d-2"})


@pytest.fixture
def app(tmp_path):
    client = fake_playbook_client()
    add_panel_playbook(client)
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=10)
    llm_factory = factory(
        [
            call("placement_save_draft", {"proposals": device_proposals(), "request_id": "d-1"}),
            say("Đã lưu bố trí thiết bị."),
        ],
        [
            call("pipeline_get_status", {}),
            propose("Tủ T1 không có vị trí hợp lệ gần tâm tải", ACTION, "p-1"),
            propose("Đề xuất thứ hai để kỹ sư từ chối", "Bỏ ổ cắm sảnh", "p-2"),
            say("Đã gửi đề xuất cho kỹ sư."),
        ],
        [check_feedback, say("Đã dời đèn theo đề xuất.")],
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    with TestClient(create_app(settings, backend=backend)) as api:
        yield api, client, llm_factory


def proposals(api, project_id, **params):
    response = api.get(f"/projects/{project_id}/proposals", params=params)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def decide(api, project_id, proposal_id, action):
    return api.post(f"/projects/{project_id}/proposals/{proposal_id}/{action}")


def test_agent_proposal_accept_reopens_and_feeds_next_run(app):
    api, client, llm_factory = app
    project_id = approve_devices(api)

    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert run.status_code == 200, run.text
    llm = llm_factory.created[-1]
    assert {"pipeline_get_status", "pipeline_propose_change"} <= llm.tool_names
    results = dict(llm.tool_results)
    assert results["call-pipeline_get_status"]["data"]["pending_proposals"] == 0
    first = results["p-1"]["data"]["proposal_id"]
    second = results["p-2"]["data"]["proposal_id"]
    # Đề xuất không đổi state: devices vẫn approved.
    assert stages(run.json()["state"])["devices"]["status"] == "approved"

    pending = proposals(api, project_id, status="pending")
    assert [p["id"] for p in pending] == [first, second]
    assert pending[0]["created_by"] == "agent"
    assert (pending[0]["source_stage"], pending[0]["target_stage"]) == ("panels", "devices")

    # Từ chối p-2; proposal đã quyết định không đổi lại được (409).
    rejected = decide(api, project_id, second, "reject")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["proposal"]["status"] == "rejected"
    for action in ("accept", "reject"):
        again = decide(api, project_id, second, action)
        assert again.status_code == 409, again.text
        assert again.json()["error"]["code"] == "INVALID_TRANSITION"

    accepted = decide(api, project_id, first, "accept")
    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    assert body["proposal"]["status"] == "accepted" and body["proposal"]["decided_at"]
    assert stages(body["state"])["devices"]["status"] == "in_review"
    assert decide(api, project_id, first, "accept").status_code == 409
    assert decide(api, project_id, first, "reject").status_code == 409
    assert proposals(api, project_id, status="pending") == []

    # Lượt chạy devices kế tiếp nhận suggested_actions làm feedback rồi đánh dấu đã dùng.
    rerun = api.post(f"/projects/{project_id}/agent/run", json={"message": "Sửa theo đề xuất"})
    assert rerun.status_code == 200, rerun.text
    assert stages(rerun.json()["state"])["devices"]["status"] == "in_review"
    row = next(p for p in proposals(api, project_id) if p["id"] == first)
    assert row["consumed_run_id"] == rerun.json()["run_id"] and row["consumed_at"]


def test_unknown_or_malformed_proposal_id(app):
    api, client, llm_factory = app
    project_id = approve_devices(api)
    assert decide(api, project_id, str(uuid.uuid4()), "accept").status_code == 404
    # §16.1 (F030): input sai (path không phải UUID) → 400 INVALID_INPUT.
    assert decide(api, project_id, "not-a-uuid", "reject").status_code == 400
    assert api.get(f"/projects/{uuid.uuid4()}/proposals").status_code == 404
