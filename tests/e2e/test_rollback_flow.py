"""F018 — e2e rollback qua API: duyệt devices + panels → reopen devices (panels STALE) → kỹ sư dời
thiết bị → duyệt lại → Orchestrator tự đối soát panels (``engines/reconcile/merge.py``) → duyệt panels
đối soát → khôi phục devices version 1 (version mới, không xóa lịch sử).

Store: fake Supabase; LLM giả lập theo kịch bản (dùng lại helper của ``test_phase2_flow``).
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase2_flow import approve_devices, device_proposals, panel_script, stages
from tests.fakes.scripted_llm import call, factory, say
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client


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


def reopen(api, project_id, stage, **body):
    return api.post(f"/projects/{project_id}/review/reopen", params={"stage": stage}, json=body)


def test_rollback_flow(app):
    api, client, llm_factory = app
    project_id = approve_devices(api)
    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert run.status_code == 200, run.text
    panels_v1 = review(api, project_id, "panels")
    assert approve(api, project_id, "panels", panels_v1).status_code == 200
    llms_before = len(llm_factory.created)

    # AC1: reopen devices → devices in_review, panels (đã duyệt) STALE.
    opened = reopen(api, project_id, "devices", reason="dời đèn")
    assert opened.status_code == 200, opened.text
    status = stages(opened.json())
    assert status["devices"]["status"] == "in_review"
    assert status["panels"]["status"] == "stale"
    assert status["panels"]["stale_reason"] == {"changed_stage": "devices", "reason": "dời đèn"}

    devices = review(api, project_id, "devices")
    assert devices["version"] == 2
    light = next(d for d in devices["payload"]["devices"] if d["device_type"] == "light")
    edited = api.post(
        f"/projects/{project_id}/review/operations",
        json={
            "plan_id": devices["plan_id"],
            "expected_version": 2,
            "operations": [
                {
                    "op": "set",
                    "entity_type": "device",
                    "entity_id": light["device_id"],
                    "path": "position_m",
                    "value": {"x": 3.5, "y": -0.1, "z": 2.2},
                    "reason": "Dời đèn ra giữa sảnh",
                }
            ],
        },
    )
    assert edited.status_code == 200, edited.text
    devices = review(api, project_id, "devices")
    assert devices["version"] == 3 and devices["validation"]["valid"], devices["validation"]

    # Duyệt devices → Orchestrator tự đối soát panels (không gọi LLM: không có thiết bị mới).
    reapproved = approve(api, project_id, "devices", devices)
    assert reapproved.status_code == 200, reapproved.text
    assert stages(reapproved.json())["panels"]["status"] == "in_review"
    assert len(llm_factory.created) == llms_before

    # AC2: thực thể không đổi đầu vào giữ nguyên (mạch: chỉ vị trí thiết bị đổi).
    reconciled = review(api, project_id, "panels")
    assert reconciled["version"] == 2
    revision = next(
        r for r in client.tables["design_revisions"] if r["stage"] == "panels" and r["version"] == 2
    )
    assert revision["created_by"] == "system"
    assert reconciled["payload"]["circuits"] == panels_v1["payload"]["circuits"]
    assert reconciled["payload"]["context_id"] != panels_v1["payload"]["context_id"]
    assert reconciled["validation"]["valid"], reconciled["validation"]
    assert approve(api, project_id, "panels", reconciled).status_code == 200

    # AC4: khôi phục devices version 1 → version mới với restored_from, không xóa version nào.
    restored = reopen(api, project_id, "devices", from_version=1, reason="quay lại bản 1")
    assert restored.status_code == 200, restored.text
    assert stages(restored.json())["panels"]["status"] == "stale"
    rows = sorted(
        (r for r in client.tables["design_revisions"] if r["stage"] == "devices"),
        key=lambda r: r["version"],
    )
    assert [r["version"] for r in rows] == [1, 2, 3, 4]
    assert rows[-1]["restored_from"]["version"] == 1
    assert rows[-1]["payload"] == rows[0]["payload"]
    assert rows[-1]["review_status"] == "pending_review"

    # Edge: khôi phục version không tồn tại → VERSION_CONFLICT, không tạo version mới.
    missing = reopen(api, project_id, "devices", from_version=99)
    assert missing.status_code == 409, missing.text
    assert len([r for r in client.tables["design_revisions"] if r["stage"] == "devices"]) == 4
