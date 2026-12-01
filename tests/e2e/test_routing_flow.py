"""F023 — e2e stage ``routing`` qua API: Phase 0–2 trên IFC mẫu → Agent (LLM giả lập) đi tuyến mạch
nhánh, ``routing_validate`` bắt route đứt, lưu draft → kỹ sư đặt ``via_points`` (tính lại đường) →
duyệt (chỉ ghi DB, không sinh layer IFC; sizing tự chạy nhưng bị chặn vì playbook test thiếu dữ liệu).

Store: fake Supabase với playbook giả (giá trị chỉ dùng trong test), chạy không cần mạng.
"""

from __future__ import annotations

import copy
import uuid

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase2_flow import (
    approve_devices,
    device_proposals,
    panel_script,
    result_of,
    stages,
)
from tests.fakes.scripted_llm import ScriptedLLM, call, factory, say
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.routing_playbook import add_routing_playbook


def routing_payload(llm: ScriptedLLM) -> dict:
    circuits = result_of(llm, "routing_route_circuits")["data"]
    return {"risers": [], "routes": circuits["routes"], "containments": circuits["containments"]}


def broken(llm: ScriptedLLM) -> dict:
    payload = copy.deepcopy(routing_payload(llm))
    route = max(payload["routes"], key=lambda r: len(r["segments"]))
    route["segments"][1]["start"]["x"] += 0.05  # hở 5 cm giữa đoạn 0 và 1
    return payload


def routing_script():
    return [
        call("routing_route_circuits", {}),
        lambda llm: call("routing_validate", {"payload": broken(llm)}),
        lambda llm: call("routing_validate", {"payload": routing_payload(llm)}),
        lambda llm: call(
            "routing_save_draft", {"payload": routing_payload(llm), "request_id": "e2e-routing-1"}
        ),
        say("Đã lưu bản nháp đi tuyến."),
    ]


@pytest.fixture
def app(tmp_path):
    client = fake_playbook_client()
    add_panel_playbook(client)
    add_routing_playbook(client)
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=10)
    context_ids: list[str] = []
    llm_factory = factory(
        [
            call("placement_save_draft", {"proposals": device_proposals(), "request_id": "d-1"}),
            say("Đã lưu bố trí thiết bị."),
        ],
        panel_script(context_ids),
        routing_script(),
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    with TestClient(create_app(settings, backend=backend)) as api:
        yield api, client, llm_factory


def approve(api, project_id: str, stage: str, plan_id: str, version: int):
    return api.post(
        f"/projects/{project_id}/review/approve",
        params={"stage": stage},
        json={"plan_id": plan_id, "version": version, "reviewer_id": str(uuid.uuid4())},
    )


def test_routing_flow(app):
    api, client, llm_factory = app
    project_id = approve_devices(api)
    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert run.status_code == 200, run.text
    panels = api.get(f"/projects/{project_id}/review", params={"stage": "panels"}).json()["plan"]
    approved = approve(api, project_id, "panels", panels["plan_id"], 1)
    assert approved.status_code == 200, approved.text
    assert approved.json()["phase"] == "PANELS_APPROVED"
    files_before = len(client.tables["project_files"])

    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Đi tuyến", "stage": "routing"}
    )
    assert run.status_code == 200, run.text
    state = run.json()["state"]
    assert stages(state)["routing"]["status"] == "in_review"
    assert state["phase"] == "REVIEW_ROUTING"
    llm = llm_factory.created[-1]
    assert "routing_save_draft" in llm.tool_names
    assert not any(n.endswith(("_approve", "_apply")) for n in llm.tool_names)
    routed = result_of(llm, "routing_route_circuits")
    assert routed["status"] == "ok", routed["issues"]
    wired = [c for c in panels["payload"]["circuits"] if c["kind"] != "spare" and c["device_ids"]]
    assert len(routed["data"]["routes"]) == len(wired) == 2  # mạch dự phòng không đi tuyến

    # AC1: route không liên tục bị bắt lỗi (ROUTE_INVALID data.check=discontinuous).
    results = [r for name, r in llm.tool_results if name == "call-routing_validate"]
    assert len(results) == 2
    bad, good = (r["data"] for r in results)
    assert bad["valid"] is False
    assert ("ROUTE_INVALID", "discontinuous") in {
        (i["code"], i["data"].get("check")) for i in bad["issues"]
    }
    assert good["valid"] is True, good["issues"]
    # feeder từ điểm đấu nối nguồn: ngoài đồ thị → chỉ cảnh báo
    assert {i["code"] for i in good["issues"]} <= {"NO_ROUTE"}
    assert all(i["severity"] == "warning" for i in good["issues"])

    saved = result_of(llm, "routing_save_draft")
    assert saved["status"] == "ok" and saved["data"]["version"] == 1
    review = api.get(f"/projects/{project_id}/review", params={"stage": "routing"}).json()["plan"]
    assert review["validation"]["valid"]
    assert (
        review["source_refs"]["routing_graph_revision"]
        == review["payload"]["routing_graph_revision"]
    )
    assert [r["stage"] for r in review["source_refs"]["upstream"]] == ["devices", "panels"]
    plan_id = review["plan_id"]

    # AC2: sửa via_points → backend tính lại đường qua điểm đó.
    routes = review["payload"]["routes"]
    target = max(routes, key=lambda r: len(r["stops"]))
    others = [r for r in routes if r["route_id"] != target["route_id"]] or routes
    own = {(s["end"]["x"], s["end"]["y"], s["end"]["z"]) for s in target["segments"]}
    via = next(
        s["end"]
        for r in others
        for s in r["segments"]
        if s["zone"] == "ceiling" and (s["end"]["x"], s["end"]["y"], s["end"]["z"]) not in own
    )
    edited = api.post(
        f"/projects/{project_id}/review/operations",
        params={"stage": "routing"},
        json={
            "plan_id": plan_id,
            "expected_version": 1,
            "operations": [
                {
                    "op": "set",
                    "entity_type": "route",
                    "entity_id": target["route_id"],
                    "path": "via_points",
                    "value": [via],
                    "reason": "Đi theo hành lang",
                }
            ],
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 2 and edited.json()["validation"]["valid"]
    assert {(c["entity_type"], c["entity_id"]) for c in edited.json()["diff"]["changes"]} >= {
        ("route", target["route_id"])
    }
    review = api.get(f"/projects/{project_id}/review", params={"stage": "routing"}).json()["plan"]
    after = next(r for r in review["payload"]["routes"] if r["route_id"] == target["route_id"])
    assert after["via_points"] == [via]
    assert after["meta"]["locked_fields"] == ["via_points"]
    assert after["meta"]["origin"] == "engineer"
    assert after["segments"] != target["segments"]
    assert any(
        (s["end"]["x"], s["end"]["y"], s["end"]["z"]) == (via["x"], via["y"], via["z"])
        for s in after["segments"]
    ) or any(
        all(
            min(s["start"][k], s["end"][k]) - 1e-3
            <= via[k]
            <= max(s["start"][k], s["end"][k]) + 1e-3
            for k in "xyz"
        )
        for s in after["segments"]
    )

    # Edge: duyệt bản cũ → 409; duyệt bản hiện tại chỉ ghi DB (không thêm project_files).
    stale = approve(api, project_id, "routing", plan_id, 1)
    assert stale.status_code == 409
    done = approve(api, project_id, "routing", plan_id, 2)
    assert done.status_code == 200, done.text
    assert stages(done.json())["routing"]["status"] == "approved"
    assert done.json()["phase"] == "ROUTING_APPROVED"
    # sizing tự chạy sau duyệt (F027) nhưng playbook test này không có dữ liệu sizing → engine bị
    # chặn (PLAYBOOK_MISSING_DATA), duyệt routing vẫn thành công, sizing giữ not_started.
    assert stages(done.json())["sizing"]["status"] == "not_started"
    assert done.json()["last_error"] == {"code": "PLAYBOOK_MISSING_DATA", "stage": "sizing"}
    assert len(client.tables["project_files"]) == files_before
    assert not [r for r in client.tables["artifacts"] if r["stage"] == "routing"]
