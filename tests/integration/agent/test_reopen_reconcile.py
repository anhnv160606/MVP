"""F018 — Orchestrator + ``PanelsRunner.reconcile`` (``agent/runtime_panels.py``) trên IFC mẫu, fake
Supabase, LLM giả lập: khóa mâu thuẫn sinh ``LOCK_CONFLICT`` chặn duyệt; thiết bị mới được Agent gán
mạch bằng toolset đối soát (không có ``panel_save_draft``).
"""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase2_flow import (
    CEILING,
    HALL,
    approve_devices,
    device_proposals,
    panel_script,
    stages,
)
from tests.fakes.scripted_llm import ScriptedLLM, call, factory, say
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client
from tools.phase0.questionnaire_submit import requirement_id


def assign_new_device(llm: ScriptedLLM):
    """Agent đối soát: đọc id thiết bị chưa gán từ lời nhắn, chuyển vào mạch ổ cắm."""
    device_id = re.search(r"chưa gán mạch: ([0-9a-f-]{36})", llm.messages[0] or "").group(1)
    circuits = llm.tool_results[-1][1]["data"]["items"]
    target = next(c for c in circuits if c["kind"] == "lighting")
    version = llm.tool_results[-1][1]["data"]["version"]
    return call(
        "panel_modify_draft",
        {
            "expected_version": version,
            "operations": [
                {
                    "op": "move_to",
                    "entity_type": "device",
                    "entity_id": device_id,
                    "path": "circuit_id",
                    "value": target["circuit_id"],
                    "reason": "Đèn mới cùng sảnh",
                }
            ],
        },
    )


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
        panel_script([]),
        [
            call("panel_get_draft", {"section": "circuits"}),
            assign_new_device,
            say("Đã gán thiết bị mới."),
        ],
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    application = create_app(settings, backend=backend)
    with TestClient(application) as api:
        yield api, client, llm_factory


def review(api, project_id, stage):
    return api.get(f"/projects/{project_id}/review", params={"stage": stage}).json()["plan"]


def approve(api, project_id, stage, plan):
    return api.post(
        f"/projects/{project_id}/review/approve",
        params={"stage": stage},
        json={
            "plan_id": plan["plan_id"],
            "version": plan["version"],
            "reviewer_id": str(uuid.uuid4()),
        },
    )


def operate(api, project_id, stage, plan, *operations):
    response = api.post(
        f"/projects/{project_id}/review/operations",
        params={"stage": stage},
        json={
            "plan_id": plan["plan_id"],
            "expected_version": plan["version"],
            "operations": list(operations),
        },
    )
    assert response.status_code == 200, response.text
    return review(api, project_id, stage)


def panels_approved(api) -> tuple[str, dict]:
    project_id = approve_devices(api)
    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert run.status_code == 200, run.text
    return project_id, review(api, project_id, "panels")


def reopen_devices(api, project_id):
    opened = api.post(
        f"/projects/{project_id}/review/reopen", params={"stage": "devices"}, json={"reason": "x"}
    )
    assert opened.status_code == 200, opened.text
    assert stages(opened.json())["panels"]["status"] == "stale"
    return review(api, project_id, "devices")


def test_locked_circuit_with_removed_device_is_lock_conflict(app):
    api, client, llm_factory = app
    project_id, panels = panels_approved(api)
    lighting = next(c for c in panels["payload"]["circuits"] if c["kind"] == "lighting")
    socket = next(c for c in panels["payload"]["circuits"] if c["kind"] == "socket")
    panels = operate(
        api,
        project_id,
        "panels",
        panels,
        {
            "op": "lock",
            "entity_type": "circuit",
            "entity_id": lighting["circuit_id"],
            "path": "device_ids",
            "reason": "Giữ mạch chiếu sáng",
        },
    )
    assert approve(api, project_id, "panels", panels).status_code == 200
    approved_payload = panels["payload"]

    devices = reopen_devices(api, project_id)
    light = next(d for d in devices["payload"]["devices"] if d["device_type"] == "light")
    devices = operate(
        api,
        project_id,
        "devices",
        devices,
        {
            "op": "remove",
            "entity_type": "device",
            "entity_id": light["device_id"],
            "reason": "Bỏ đèn",
        },
    )
    llms = len(llm_factory.created)
    reapproved = approve(api, project_id, "devices", devices)
    assert reapproved.status_code == 200, reapproved.text
    assert stages(reapproved.json())["panels"]["status"] == "in_review"
    assert len(llm_factory.created) == llms  # không có thiết bị mới → không gọi Agent

    draft = review(api, project_id, "panels")
    issues = [i for i in draft["validation"]["issues"] if i["code"] == "LOCK_CONFLICT"]
    assert issues and issues[0]["entity_id"] == lighting["circuit_id"]
    assert issues[0]["severity"] == "error" and not draft["validation"]["valid"]
    circuits = {c["circuit_id"]: c for c in draft["payload"]["circuits"]}
    assert circuits[lighting["circuit_id"]]["device_ids"] == lighting["device_ids"]
    # Mạch ổ cắm không đổi đầu vào → giữ nguyên.
    before = next(
        c for c in approved_payload["circuits"] if c["circuit_id"] == socket["circuit_id"]
    )
    assert circuits[socket["circuit_id"]] == before

    blocked = approve(api, project_id, "panels", draft)
    assert blocked.status_code in (409, 422), blocked.text
    assert stages(api.get(f"/projects/{project_id}").json())["panels"]["status"] == "in_review"


def test_new_device_assigned_by_agent_with_reconcile_toolset(app):
    api, client, llm_factory = app
    project_id, panels = panels_approved(api)
    assert approve(api, project_id, "panels", panels).status_code == 200

    devices = reopen_devices(api, project_id)
    devices = operate(
        api,
        project_id,
        "devices",
        devices,
        {
            "op": "add",
            "entity_type": "device",
            "value": {
                "proposed_id": "light-hall-2",
                "device_type": "light",
                "space_id": HALL,
                "host_id": CEILING,
                "position": {"x": 3.0, "y": -0.1, "z": 2.2},
                "requirement_id": requirement_id(HALL, "TẢI-001"),
                "terminal_class_id": "ĐIỂM-001",
            },
            "reason": "Thêm đèn",
        },
    )
    assert devices["validation"]["valid"], [
        (i["code"], i["message"]) for i in devices["validation"]["issues"]
    ]
    reapproved = approve(api, project_id, "devices", devices)
    assert reapproved.status_code == 200, reapproved.text
    assert stages(reapproved.json())["panels"]["status"] == "in_review"

    llm = llm_factory.created[-1]
    assert "panel_modify_draft" in llm.tool_names
    assert "panel_save_draft" not in llm.tool_names and "panel_apply" not in llm.tool_names
    modified = dict(llm.tool_results)["call-panel_modify_draft"]
    assert modified["status"] == "ok", modified

    draft = review(api, project_id, "panels")
    assert draft["version"] == 3  # 1 approved → 2 đối soát (system) → 3 Agent gán thiết bị
    assert draft["payload"]["unassigned_device_ids"] == []
    lighting = next(c for c in draft["payload"]["circuits"] if c["kind"] == "lighting")
    assert len(lighting["device_ids"]) == 2
    assert draft["validation"]["valid"], draft["validation"]
    assert approve(api, project_id, "panels", draft).status_code == 200
