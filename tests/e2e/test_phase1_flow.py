"""F011 — e2e Phase 0 → Phase 1 qua API: tạo project + upload IFC mẫu → bảng hỏi → Agent (LLM
giả lập) lưu draft → kỹ sư sửa (khóa trường) → duyệt → ``layer_devices`` + working model.

Store: fake Supabase (``tests/fakes/fake_supabase.py``) với playbook giả, để ``uv run pytest
tests/e2e`` chạy không cần mạng; cùng luồng trên Supabase project test có ở
``tests/integration/agent/test_phase1_flow_fake_llm.py`` (marker cloud).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import ifcopenshell
import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.fakes.scripted_llm import call, factory, say
from tests.support.playbook_fixture import fake_playbook_client
from tools.phase0.questionnaire_submit import requirement_id
from tools.phase1.placement_drafts import device_id_for

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "Ifc4_SampleHouse.ifc"
HALL = "3w0zWKm7n8SB1qbfwUzt0G"
PARTITION, CEILING = "3cUkl32yn9qRSPvBJVyWXt", "3cUkl32yn9qRSPvBJVyWgM"


def proposals():
    return [
        {
            "proposed_id": "outlet-hall-1",
            "device_type": "outlet",
            "space_id": HALL,
            "host_id": PARTITION,
            "position": {"x": 1.6677, "y": -0.8, "z": 0.4},
            "requirement_id": requirement_id(HALL, "TẢI-002"),
        },
        {
            "proposed_id": "light-hall-1",
            "device_type": "light",
            "space_id": HALL,
            "host_id": CEILING,
            "position": {"x": 3.9, "y": -0.1, "z": 2.2},
        },
    ]


@pytest.fixture
def app(tmp_path):
    client = fake_playbook_client()
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=6)
    llm_factory = factory(
        [
            call("placement_validate", {"proposals": proposals()}),
            call("placement_save_draft", {"proposals": proposals(), "request_id": "e2e-1"}),
            say("Đã lưu bản nháp."),
        ]
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    with TestClient(create_app(settings, backend=backend)) as api:
        yield api, client, llm_factory


def stages(state):
    return {item["stage"]: item for item in state["stages"]}


def test_phase1_flow(app, tmp_path):
    api, client, llm_factory = app
    with FIXTURE.open("rb") as stream:
        created = api.post(
            "/projects",
            data={"name": "e2e"},
            files={"file": (FIXTURE.name, stream, "application/octet-stream")},
        )
    assert created.status_code == 201, created.text
    project_id = created.json()["project_id"]
    assert created.json()["upload"]["space_count"] == 4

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

    run = api.post(f"/projects/{project_id}/agent/run", json={"message": "Đặt thiết bị"})
    assert run.status_code == 200, run.text
    assert stages(run.json()["state"])["devices"]["status"] == "in_review"
    llm = llm_factory.created[0]
    assert {
        "placement_save_draft",
        "placement_validate",
        "playbook_get_mounting_rule",
    } <= llm.tool_names
    validated, saved = (result for _name, result in llm.tool_results)
    assert validated["data"]["valid"] is True
    assert saved["status"] == "ok" and saved["data"]["version"] == 1

    review = api.get(f"/projects/{project_id}/review").json()["plan"]
    plan_id = review["plan_id"]
    assert {d["proposed_id"] for d in review["payload"]["devices"]} == {
        "outlet-hall-1",
        "light-hall-1",
    }
    assert review["source_refs"]["questionnaire_revision"] == 1

    outlet = device_id_for(project_id, "outlet-hall-1")
    edited = api.post(
        f"/projects/{project_id}/review/operations",
        json={
            "plan_id": plan_id,
            "expected_version": 1,
            "operations": [
                {
                    "op": "set",
                    "entity_type": "device",
                    "entity_id": outlet,
                    "path": "position_m",
                    "value": {"x": 1.6677, "y": -0.9, "z": 0.4},
                    "reason": "Dời xa cửa đi",
                }
            ],
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 2 and edited.json()["validation"]["valid"]

    reviewer = str(uuid.uuid4())
    stale = api.post(
        f"/projects/{project_id}/review/approve",
        json={"plan_id": plan_id, "version": 1, "reviewer_id": reviewer},
    )
    assert stale.status_code == 409
    approved = api.post(
        f"/projects/{project_id}/review/approve",
        json={"plan_id": plan_id, "version": 2, "reviewer_id": reviewer},
    )
    assert approved.status_code == 200, approved.text
    assert stages(approved.json())["devices"]["status"] == "approved"
    assert approved.json()["phase"] == "DEVICES_APPROVED"

    kinds = {r["file_kind"]: r for r in client.tables["project_files"]}
    assert {"architecture", "layer_devices", "working_model"} <= set(kinds)
    assert [(a["kind"], a["status"]) for a in client.tables["artifacts"]] == [
        ("ifc_layer", "ready")
    ]

    download = api.get(f"/projects/{project_id}/ifc")
    assert download.status_code == 200
    path = tmp_path / "working.ifc"
    path.write_bytes(download.content)
    model = ifcopenshell.open(str(path))
    outlets = model.by_type("IfcOutlet")
    assert len(outlets) == 1 and len(model.by_type("IfcLightFixture")) == 1
    location = outlets[0].ObjectPlacement.RelativePlacement.Location.Coordinates
    assert location[1] == pytest.approx(-900.0)  # vị trí kỹ sư sửa (mm)
    assert [r.RelatingStructure.GlobalId for r in outlets[0].ReferencedInStructures] == [HALL]
