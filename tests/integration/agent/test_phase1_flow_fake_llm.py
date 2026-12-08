"""F002 — luồng Phase 1 (upload → questionnaire → đặt thiết bị → duyệt) trên Supabase project
test, IFC mẫu ``tests/fixtures/Ifc4_SampleHouse.ifc`` và LLM giả lập (marker cloud)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.fakes.scripted_llm import factory, say
from tests.support.cloud_cleanup import delete_projects
from tests.support.devices_script import upsert_call
from tests.support.stage_api import approve, draft, run_stage

pytestmark = pytest.mark.cloud

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
ROOM = "3w0zWKm7n8SB1qbfwUzt0G"  # Entrance hall
WALL = "3cUkl32yn9qRSPvBJVyWXt"
CEILING = "3cUkl32yn9qRSPvBJVyWgM"
# F010: tool placement_* + PlacementProposal (§10.3); ổ cắm trên tường ngăn, cao độ 0,4 m theo
# quy_tac_cao_do_lap_dat (CDL-OUTLET), không trùng cửa đi.
PROPOSAL = {
    "proposed_id": "outlet-hall-1",
    "device_type": "outlet",
    "space_id": ROOM,
    "host_id": WALL,
    "position": {"x": 1.6677, "y": -0.8, "z": 0.4},
    "orientation": {"yaw_deg": 0},
}


@pytest.fixture
def phase1_app(cloud_config, cloud_client, tmp_path):
    settings = Settings(
        _env_file=None,
        supabase_url=cloud_config.url,
        supabase_key=cloud_config.key,
        workspace_dir=str(tmp_path / "workspace"),
        llm_model="scripted",
        max_agent_rounds=6,
    )
    llm_factory = factory(
        [
            upsert_call([PROPOSAL], "flow-1"),
            say("Đã lưu bản nháp."),
        ],
        [say("Không lưu gì trong lượt này.")],
    )
    backend = PlacementBackend(
        settings, cloud_client, QuestionnaireStore(cloud_client), llm_factory=llm_factory
    )
    app = create_app(settings, backend=backend)
    created: list[str] = []
    with TestClient(app) as client:
        yield client, created, llm_factory
    delete_projects(cloud_config, cloud_client, created)


def upload(client, created, run_id):
    with FIXTURE.open("rb") as stream:
        response = client.post(
            "/projects",
            data={"name": f"pytest-{run_id}-phase1"},
            files={"file": ("Ifc4_SampleHouse.ifc", stream, "application/octet-stream")},
        )
    assert response.status_code == 201, response.text
    state = response.json()
    created.append(state["project_id"])
    return state


def submit_questionnaire(client, project_id):
    template = client.get(f"/projects/{project_id}/questionnaire/template")
    assert template.status_code == 200, template.text
    body = template.json()["data"]
    response = client.post(
        f"/projects/{project_id}/questionnaire/submit",
        json={
            "model_revision": body["model_revision"],
            "expected_revision": None,
            "answers": [{"question_id": "supply.phases", "value": "1"}],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def stages(state):
    return {item["stage"]: item for item in state["stages"]}


def test_phase1_flow_upload_questionnaire_place_approve(phase1_app, cloud_run_id, cloud_client):
    client, created, llm_factory = phase1_app
    state = upload(client, created, cloud_run_id)
    project_id = state["project_id"]
    assert state["phase"] == "IFC_LOADED" and state["state_revision"] == 1
    assert {s["status"] for s in state["stages"]} == {"not_started"}

    # Chưa nộp bảng hỏi → questionnaire chưa approved → 409 INVALID_TRANSITION (§3.4).
    blocked = client.post(
        f"/projects/{project_id}/stages/devices/run", json={"message": "Đặt thiết bị"}
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "INVALID_TRANSITION"

    submit_questionnaire(client, project_id)
    after_run = run_stage(client, project_id, "devices", "Đặt thiết bị")["state"]
    assert after_run["phase"] == "REVIEW_DEVICES"
    assert stages(after_run)["devices"]["status"] == "in_review"
    assert stages(after_run)["devices"]["draft_version"] == 1
    assert stages(after_run)["questionnaire"]["status"] == "approved"
    llm = llm_factory.created[0]
    assert "placement_upsert_room" in llm.tool_names  # F040
    saved = llm.tool_results[0][1]
    assert saved["status"] == "ok" and saved["data"]["version"] == 1
    assert saved["data"]["validation"]["valid"] is True

    # Lịch sử hội thoại lưu trong agent_turns theo stage devices.
    turns = (
        cloud_client.table("agent_turns")
        .select("stage,role")
        .eq("project_id", project_id)
        .order("id")
        .execute()
        .data
    )
    assert turns == [
        {"stage": "devices", "role": "user"},
        {"stage": "devices", "role": "assistant"},
    ]

    # F037: trace lượt Agent (agent_runs + agent_steps) đọc lại qua API dev.
    runs = client.get("/dev/agent/runs", params={"project_id": project_id}).json()["items"]
    assert [(r["stage"], r["status"], r["rounds"], r["tool_calls"]) for r in runs] == [
        ("devices", "done", 2, 1)
    ]
    trace = client.get(f"/dev/agent/runs/{runs[0]['id']}").json()
    assert trace["user_message"] == "Đặt thiết bị" and trace["system_prompt"]
    assert "placement_upsert_room" in trace["static_chars"]["tools"]
    assert [(s["kind"], s["name"]) for s in trace["steps"]] == [
        ("llm", None),
        ("tool", "placement_upsert_room"),
        ("llm", None),
    ]
    assert trace["steps"][1]["content"]["arguments"]["request_id"] == "flow-1"

    plan = draft(client, project_id, "devices")
    assert plan["payload"]["devices"][0]["proposed_id"] == "outlet-hall-1"
    assert plan["review_status"] == "pending_review"

    stale = approve(client, project_id, "devices", plan["plan_id"], 2)
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"

    approved = approve(client, project_id, "devices", plan["plan_id"], 1)
    assert approved.status_code == 200, approved.text
    final = approved.json()
    assert final["phase"] == "DEVICES_APPROVED"
    assert stages(final)["devices"] == {
        "stage": "devices",
        "status": "approved",
        "draft_version": 1,
        "approved_version": 1,
        "stale_reason": None,
    }
    revision = (
        cloud_client.table("design_revisions")
        .select("review_status,applied_at,source_refs")
        .eq("project_id", project_id)
        .execute()
        .data
    )
    assert revision[0]["review_status"] == "approved" and revision[0]["applied_at"]
    # F007: revision ghim snapshot playbook thật (có trong bucket playbook-snapshots).
    from database.playbook_store import PlaybookRepository

    pinned = revision[0]["source_refs"]["playbook_revision"]
    assert PlaybookRepository(cloud_client).load(pinned).playbook_revision == pinned
    artifacts = (
        cloud_client.table("artifacts").select("kind,status").eq("project_id", project_id).execute()
    )
    assert artifacts.data == [{"kind": "ifc_layer", "status": "ready"}]
    files = (
        cloud_client.table("project_files")
        .select("file_kind,status")
        .eq("project_id", project_id)
        .in_("file_kind", ["layer_devices", "working_model"])
        .order("file_kind")
        .execute()
    )
    assert files.data == [
        {"file_kind": "layer_devices", "status": "ready"},
        {"file_kind": "working_model", "status": "ready"},
    ]

    # Đã duyệt → chạy lại devices bị từ chối (phải reopen trước).
    again = client.post(f"/projects/{project_id}/stages/devices/run", json={"message": "Chạy lại"})
    assert again.status_code == 409


def test_run_without_saved_draft_keeps_stage(phase1_app, cloud_run_id):
    client, created, llm_factory = phase1_app
    llm_factory.created.clear()
    project_id = upload(client, created, cloud_run_id)["project_id"]
    submit_questionnaire(client, project_id)
    # Lượt 1 lưu draft (kịch bản 1); lượt 2 LLM chỉ trả lời, không lưu (kịch bản 2).
    first = run_stage(client, project_id, "devices", "x")
    assert stages(first["state"])["devices"]["draft_version"] == 1
    state = run_stage(client, project_id, "devices", "y")["state"]
    assert stages(state)["devices"]["status"] == "in_review"  # draft từ lượt 1 vẫn còn
    assert state["last_error"] == {"code": "NO_DRAFT_SAVED", "stage": "devices"}
