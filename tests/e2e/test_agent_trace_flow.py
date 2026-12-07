"""F037 — e2e qua API: dev đặt chính sách tool (PUT /dev/agent/policies/devices) → chạy stage devices
(LLM giả lập) → tool bị tắt không có trong schema, gọi vượt max_calls nhận TOOL_CALL_LIMIT → trace
đọc lại qua GET /dev/agent/runs và /dev/agent/runs/{id}. Store: fake Supabase (không mạng).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase1_flow import HALL, proposals
from tests.fakes.scripted_llm import call, factory, say
from tests.support.devices_script import upsert_call
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.stage_api import run_stage
from tools.phase0.questionnaire_submit import requirement_id

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "Ifc4_SampleHouse.ifc"


@pytest.fixture
def app(tmp_path):
    client = fake_playbook_client()
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=6)
    llm_factory = factory(
        [
            call("devices_get_room_brief", {"space_id": HALL}, "v1"),
            call("devices_get_room_brief", {"space_id": HALL}, "v2"),
            upsert_call(proposals(), "trace-1"),
            say("Đã lưu bản nháp."),
        ]
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    with TestClient(create_app(settings, backend=backend)) as api:
        yield api, llm_factory


def test_policy_then_traced_devices_run(app):
    api, llm_factory = app
    with FIXTURE.open("rb") as stream:
        created = api.post(
            "/projects",
            data={"name": "e2e-trace"},
            files={"file": (FIXTURE.name, stream, "application/octet-stream")},
        )
    project_id = created.json()["project_id"]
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
    assert proposals()[0]["requirement_id"] == requirement_id(HALL, "TẢI-002")

    # Dev thu hẹp toolset: tắt ifc_get_placement_context, devices_get_room_brief tối đa 1 lần.
    put = api.put(
        "/dev/agent/policies/devices",
        json={
            "tools": [
                {"tool_name": "ifc_get_placement_context", "enabled": False},
                {"tool_name": "devices_get_room_brief", "max_calls": 1},
            ],
            "budget": {"max_rounds": 5},
        },
    )
    assert put.status_code == 200, put.text
    rejected = api.put(
        "/dev/agent/policies/devices", json={"tools": [{"tool_name": "placement_apply"}]}
    )
    assert rejected.status_code == 422

    run = run_stage(api, project_id, "devices", "Đặt thiết bị")
    assert {s["stage"]: s for s in run["state"]["stages"]}["devices"]["status"] == "in_review"
    llm = llm_factory.created[0]
    assert "ifc_get_placement_context" not in llm.tool_names
    assert "devices_get_room_brief" in llm.tool_names
    results = dict(llm.tool_results)
    assert results["v1"]["status"] == "ok"
    assert results["v2"]["issues"][0]["code"] == "TOOL_CALL_LIMIT"

    (summary,) = api.get("/dev/agent/runs", params={"project_id": project_id}).json()["items"]
    assert summary["run_id"] == run["run_id"]
    assert (summary["status"], summary["rounds"], summary["tool_calls"]) == ("done", 4, 3)
    assert summary["tool_errors"] == 1
    trace = api.get(f"/dev/agent/runs/{summary['id']}").json()
    assert trace["policy"]["budget"]["max_rounds"] == 5
    assert "ifc_get_placement_context" not in {tool["name"] for tool in trace["tools"]}
    tools = [s for s in trace["steps"] if s["kind"] == "tool"]
    assert [(s["name"], s["error_codes"]) for s in tools] == [
        ("devices_get_room_brief", []),
        ("devices_get_room_brief", ["TOOL_CALL_LIMIT"]),
        ("placement_upsert_room", []),
    ]
    assert tools[2]["content"]["arguments"]["request_id"] == "trace-1"
    assert tools[0]["result_chars"] > 0
