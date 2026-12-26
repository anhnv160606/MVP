"""Dọn code cũ (F032; chuyển sang MCP: docs/mcp-architecture.md): module cũ không còn, route cũ không còn,
baseline kiến trúc rỗng."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from api.app import create_app
from config.settings import Settings
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.stage_api import TESTCLIENT_HOSTS

ROOT = Path(__file__).resolve().parents[3]

REMOVED_MODULES = [
    "agent",
    "llm",
    "contracts.agent_trace",
    "database.agent_trace_store",
    "api.routes.dev_agent",
    "api.routes.dev_devices",
    "memory",
    "electrical_design",
    "database.panel_store",
    "ifc_engine.writer",
    "api.routes.agent",
    "api.routes.review",
    "api.routes.panels",
    "tools.routing",
    "tools.ifc_read",
    "tools.ifc_write",
    "tools.validation",
    "tools.calculation",
    "tools.playbook",
    "tools.ifcmcp_read",
    "tools.calc_preliminary_load",
    "tools.ifc_inspect",
    "tools.sld_generator",
    "tools.panel_calc",
    "tools.panel_contracts",
    "tools.panel_get_load_summary",
    "tools.panel_suggest_location",
    "tools.panel_suggest_topology",
    "tools.panel_validation",
    "tools.panel_write",
]


@pytest.mark.parametrize("name", REMOVED_MODULES)
def test_removed_module_is_gone(name):
    assert importlib.util.find_spec(name) is None


def test_settings_have_no_legacy_fields():
    assert {
        "state_db",
        "playbook_path",
        "enable_ifcmcp",
        "llm_provider",
        "llm_model",
        "openrouter_api_key",
        "max_agent_rounds",
        "dev_tools_enabled",
    }.isdisjoint(Settings.model_fields)


def test_architecture_baseline_is_empty():
    lines = (
        (ROOT / "scripts" / "architecture-baseline.txt").read_text(encoding="utf-8").splitlines()
    )
    assert [line for line in lines if line.strip() and not line.startswith("#")] == []


def test_legacy_routes_are_not_mounted(tmp_path):
    from database.questionnaire_store import QuestionnaireStore
    from workflow.runtime import PlacementBackend

    client = fake_playbook_client()
    settings = Settings(
        _env_file=None, workspace_dir=str(tmp_path / "ws"), allowed_hosts=TESTCLIENT_HOSTS
    )
    app = create_app(
        settings, backend=PlacementBackend(settings, client, QuestionnaireStore(client))
    )
    paths = set(app.openapi()["paths"])
    pid = "/projects/{project_id}"
    assert {
        f"{pid}/agent/run",
        f"{pid}/review",
        f"{pid}/review/approve",
        f"{pid}/panels",
    }.isdisjoint(paths)
    assert f"{pid}/stages/{{stage}}/run" in paths
    unknown = "/projects/00000000-0000-4000-8000-0000000000ff"
    with TestClient(app) as api:
        assert api.post(f"{unknown}/agent/run", json={}).status_code in (404, 405)
        assert api.post(f"{unknown}/review/approve", json={}).status_code in (404, 405)
        with pytest.raises(WebSocketDisconnect):  # /agent/ws đã xóa (§17.2)
            with api.websocket_connect(f"{unknown}/agent/ws"):
                pass


def test_stage_without_engine_says_what_to_do_instead_of_500(tmp_path):
    """M00: stage không có runner → 409 có hướng dẫn, không 500.

    Từ M22 routing có runner (engine), nên test gỡ runner khỏi Orchestrator để giữ đường lỗi này.
    """
    from contracts.common import Stage
    from tests.support.mcp_harness import create_project, make_backend
    from tests.unit.workflow.test_pipeline_transitions import save_revision

    settings, _client, backend = make_backend(tmp_path)
    pid = create_project(settings, backend, name="m00-routing")
    for stage in (Stage.QUESTIONNAIRE, Stage.DEVICES, Stage.PANELS):
        backend.revisions.set_stage_status(pid, stage, "approved", expected="not_started")
    for stage in (Stage.DEVICES, Stage.PANELS):  # routing cần bản nháp của các stage trước (M32)
        save_revision(backend.revisions, pid, stage)
    with TestClient(create_app(settings, backend=backend)) as api:
        runners = api.app.state.orchestrator.runners
        assert Stage.ROUTING in runners  # M22: Workbench chạy engine đi tuyến
        del runners[Stage.ROUTING]
        response = api.post(f"/projects/{pid}/stages/routing/run", json={"message": "Chạy"})
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "INVALID_TRANSITION"
    assert error["details"]["reason"] == "no_runner"
    assert "Đi tuyến" in error["message"] and "M22" in error["message"]


# Prompt stage cũ (agent/prompts/ ở commit trước fdeb9e8) → skill cho host (M00).
OLD_PROMPT_TO_SKILL = {
    "common.py": "electrical-design",
    "phase_devices.py": "design-devices",
    "phase_panels.py": "design-panels",
    "phase_routing.py": "design-routing",
    "phase_sizing.py": "design-sizing",
}


@pytest.mark.parametrize(("prompt", "skill"), sorted(OLD_PROMPT_TO_SKILL.items()))
def test_each_old_stage_prompt_has_a_skill(prompt, skill):
    path = Path(__file__).resolve().parents[3] / "plugin" / "skills" / skill / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n") and f"\nname: {skill}\n" in text.split("---", 2)[1] + "\n"
    # Gói agent/ (chứa prompts/{prompt}) đã bị xóa; host đọc skill thay cho prompt.
    assert importlib.util.find_spec("agent") is None
