"""F017 — e2e Phase 2 qua API: Phase 0–1 trên IFC mẫu → chạy Agent stage ``panels`` (LLM giả lập)
→ draft + SLD sơ bộ → kỹ sư sửa → duyệt → ``panel_apply`` sinh ``layer_panels`` + working model.

Store: fake Supabase (``tests/fakes/fake_supabase.py``) với playbook giả (giá trị chỉ dùng trong
test) để ``uv run pytest tests/e2e`` chạy không cần mạng. Cùng luồng apply trên Supabase project
test: ``tests/integration/phase2/test_panel_apply.py`` (marker cloud).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element
import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from contracts.common import Stage
from database.questionnaire_store import QuestionnaireStore
from tests.fakes.scripted_llm import ScriptedLLM, call, factory, say
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client
from tools.phase0.questionnaire_submit import requirement_id

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "Ifc4_SampleHouse.ifc"
HALL = "3w0zWKm7n8SB1qbfwUzt0G"
PARTITION, CEILING = "3cUkl32yn9qRSPvBJVyWXt", "3cUkl32yn9qRSPvBJVyWgM"


def device_proposals():
    return [
        {
            "proposed_id": "outlet-hall-1",
            "device_type": "outlet",
            "space_id": HALL,
            "host_id": PARTITION,
            "position": {"x": 1.6677, "y": -0.8, "z": 0.4},
            "requirement_id": requirement_id(HALL, "TẢI-002"),
            "terminal_class_id": "ĐIỂM-003",
        },
        {
            "proposed_id": "light-hall-1",
            "device_type": "light",
            "space_id": HALL,
            "host_id": CEILING,
            "position": {"x": 3.9, "y": -0.1, "z": 2.2},
            "requirement_id": requirement_id(HALL, "TẢI-001"),
            "terminal_class_id": "ĐIỂM-001",
        },
    ]


def last(llm: ScriptedLLM) -> dict:
    return llm.tool_results[-1][1]


def result_of(llm: ScriptedLLM, name: str) -> dict:
    return dict(llm.tool_results)[f"call-{name}"]


def propose(llm: ScriptedLLM):
    option = last(llm)["data"]["option"]
    return call(
        "panel_propose_circuits",
        {"panels": option["panels"], "storey_to_panel": option["storey_to_panel"]},
    )


def locate(llm: ScriptedLLM):
    panel = result_of(llm, "panel_suggest_topology")["data"]["option"]["panels"][0]
    centres = result_of(llm, "panel_get_load_summary")["data"]["load_centers"]
    centre = next(c["point_m"] for c in centres if c["scope_id"] == panel["storey_id"])
    return call(
        "panel_suggest_location",
        {
            "panel_id": panel["panel_id"],
            "panel_role": panel["role"],
            "storey_id": panel["storey_id"],
            "load_center_m": centre,
            "envelope_m": panel["envelope_m"],
            "mounting": "surface",
        },
    )


def currents(llm: ScriptedLLM):
    option = result_of(llm, "panel_suggest_topology")["data"]["option"]
    return call(
        "panel_calc_currents",
        {
            "circuits": last(llm)["data"]["circuits"],
            "feeders": option["feeders"],
            "panels": option["panels"],
        },
    )


def plan(llm: ScriptedLLM, context_id: str) -> dict:
    option = result_of(llm, "panel_suggest_topology")["data"]["option"]
    location = result_of(llm, "panel_suggest_location")["data"]["candidates"][0]["location"]
    panels = [{**option["panels"][0], "location": location}]
    return {
        "context_id": context_id,
        "topology_mode": option["mode"],
        "supply_profile_id": "N-1P-TT",
        "panels": panels,
        "feeders": result_of(llm, "panel_calc_currents")["data"]["feeders"],
        "circuits": result_of(llm, "panel_calc_currents")["data"]["circuits"],
        "rcd_groups": [],
        "phase_loads": [],
    }


def panel_script(context_id: list[str]):
    def remember(llm: ScriptedLLM):
        # context_id đã ghim nằm trong prompt hệ thống (không phải chỉ dẫn).
        marker = '"context_id": "'
        start = llm.system_prompt.index(marker) + len(marker)
        context_id.append(llm.system_prompt[start : llm.system_prompt.index('"', start)])
        return call("panel_get_load_summary", {})

    def validate(llm: ScriptedLLM):
        return call("panel_validate", {"payload": plan(llm, context_id[-1])})

    def save(llm: ScriptedLLM):
        payload = plan(llm, context_id[-1])
        return call("panel_save_draft", {"payload": payload, "request_id": "e2e-panels-1"})

    return [
        remember,
        call("panel_suggest_topology", {"mode": "centralized"}),
        propose,
        currents,
        locate,
        validate,
        save,
        say("Đã lưu bản nháp phân tủ."),
    ]


@pytest.fixture
def app(tmp_path):
    client = fake_playbook_client()
    add_panel_playbook(client)
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=10)
    context_ids: list[str] = []
    llm_factory = factory(
        [
            call("placement_save_draft", {"proposals": device_proposals(), "request_id": "d-1"}),
            say("Đã lưu bố trí thiết bị."),
        ],
        # Lượt panels thứ nhất: Agent không lưu draft.
        [call("panel_get_load_summary", {}), say("Chưa đủ thông tin để lưu.")],
        panel_script(context_ids),
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    application = create_app(settings, backend=backend)
    with TestClient(application) as api:
        api.application = application
        yield api, client, llm_factory


def stages(state):
    return {item["stage"]: item for item in state["stages"]}


def approve_devices(api) -> str:
    with FIXTURE.open("rb") as stream:
        created = api.post(
            "/projects",
            data={"name": "e2e-phase2"},
            files={"file": (FIXTURE.name, stream, "application/octet-stream")},
        )
    assert created.status_code == 201, created.text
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
                {"question_id": "load.TẢI-001", "scope_id": HALL, "value": {"count": 1, "p_w": 12}},
            ],
        },
    )
    assert submitted.status_code == 200, submitted.text
    run = api.post(f"/projects/{project_id}/agent/run", json={"message": "Đặt thiết bị"})
    assert run.status_code == 200, run.text
    plan_ = api.get(f"/projects/{project_id}/review").json()["plan"]
    assert plan_["validation"]["valid"], plan_["validation"]
    approved = api.post(
        f"/projects/{project_id}/review/approve",
        json={"plan_id": plan_["plan_id"], "version": 1, "reviewer_id": str(uuid.uuid4())},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["phase"] == "DEVICES_APPROVED"
    return project_id


def test_phase2_flow(app, tmp_path):
    api, client, llm_factory = app
    project_id = approve_devices(api)

    # AC1: Agent không lưu draft → stage panels không sang in_review / REVIEW_PANELS.
    idle = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert idle.status_code == 200, idle.text
    state = idle.json()["state"]
    assert stages(state)["panels"]["status"] == "not_started"
    assert state["phase"] != "REVIEW_PANELS"
    assert state["last_error"] == {"code": "NO_DRAFT_SAVED", "stage": "panels"}

    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert run.status_code == 200, run.text
    state = run.json()["state"]
    assert stages(state)["panels"]["status"] == "in_review"
    assert state["phase"] == "REVIEW_PANELS"
    llm = llm_factory.created[-1]
    assert "panel_save_draft" in llm.tool_names and "panel_apply" not in llm.tool_names
    validated = result_of(llm, "panel_validate")
    assert validated["data"]["valid"] is True, validated["data"]["issues"]
    saved = result_of(llm, "panel_save_draft")
    assert saved["status"] == "ok" and saved["data"]["version"] == 1
    assert saved["data"]["artifacts"]  # SLD sơ bộ: trang cây tủ + trang của tủ
    assert {(a["kind"], a["status"]) for a in saved["data"]["artifacts"]} == {
        ("sld_preliminary", "ready")
    }
    # Context ghim trong design_contexts, tham chiếu revision devices đã duyệt.
    (context,) = [r for r in client.tables["design_contexts"] if r["stage"] == "panels"]
    assert context["is_current"] and context["source_refs"]["upstream"][0]["stage"] == "devices"

    review = api.get(f"/projects/{project_id}/review", params={"stage": "panels"}).json()["plan"]
    plan_id = review["plan_id"]
    panel = review["payload"]["panels"][0]
    assert panel["role"] == "main" and panel["location"] is not None
    edited = api.post(
        f"/projects/{project_id}/review/operations",
        params={"stage": "panels"},
        json={
            "plan_id": plan_id,
            "expected_version": 1,
            "operations": [
                {
                    "op": "set",
                    "entity_type": "panel",
                    "entity_id": panel["panel_id"],
                    "path": "name",
                    "value": "TĐ-TỔNG",
                    "reason": "Đặt tên theo hồ sơ",
                }
            ],
        },
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 2 and edited.json()["validation"]["valid"]

    reviewer = str(uuid.uuid4())
    stale = api.post(
        f"/projects/{project_id}/review/approve",
        params={"stage": "panels"},
        json={"plan_id": plan_id, "version": 1, "reviewer_id": reviewer},
    )
    assert stale.status_code == 409
    approved = api.post(
        f"/projects/{project_id}/review/approve",
        params={"stage": "panels"},
        json={"plan_id": plan_id, "version": 2, "reviewer_id": reviewer},
    )
    assert approved.status_code == 200, approved.text
    assert stages(approved.json())["panels"]["status"] == "approved"
    assert approved.json()["phase"] == "PANELS_APPROVED"

    kinds = [r["file_kind"] for r in client.tables["project_files"]]
    assert kinds.count("layer_panels") == 1 and kinds.count("working_model") == 2
    assert ("panels", "ifc_layer", "ready") in {
        (a["stage"], a["kind"], a["status"]) for a in client.tables["artifacts"]
    }

    # AC2: working model có IfcElectricDistributionBoard đúng tầng, giữ thiết bị Phase 1.
    download = api.get(f"/projects/{project_id}/ifc")
    assert download.status_code == 200
    path = tmp_path / "working.ifc"
    path.write_bytes(download.content)
    model = ifcopenshell.open(str(path))
    (board,) = model.by_type("IfcElectricDistributionBoard")
    assert board.Name == "TĐ-TỔNG" and board.PredefinedType == "SWITCHBOARD"
    assert [r.RelatingStructure.GlobalId for r in board.ContainedInStructure] == [
        panel["storey_id"]
    ]
    assert ifcopenshell.util.element.get_pset(board, "Pset_MVP_Design")["Status"] == "preliminary"
    assert not model.by_type("IfcProtectiveDevice")
    assert len(model.by_type("IfcOutlet")) == 1 and len(model.by_type("IfcLightFixture")) == 1

    # Edge: chạy lại panel_apply (sau crash) → cùng file_id, không thêm dòng project_files.
    application = api.application
    revision = application.state.backend.revisions.get(project_id, Stage.PANELS, 2)
    again = application.state.orchestrator.appliers[Stage.PANELS].apply(
        project_id, Stage.PANELS, revision, reviewer
    )
    (layer,) = [r for r in client.tables["project_files"] if r["file_kind"] == "layer_panels"]
    assert [f["file_id"] for f in again] == [layer["id"]]
    assert [r["file_kind"] for r in client.tables["project_files"]].count("layer_panels") == 1
