"""M01 — tool MCP chỉ đọc trên Supabase project test (marker cloud, AGENTS.md §4.1).

Project tạo bằng Workbench ``POST /projects`` (tên ``pytest-<run_id>-...``), đọc lại qua client MCP
trong tiến trình; dọn trong fixture.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from config.settings import Settings
from contracts.common import ErrorCode
from database.questionnaire_store import QuestionnaireStore
from tests.support.cloud_cleanup import delete_projects
from tests.support.mcp_harness import HOST_TOOLS, SAMPLE_IFC, in_process
from tests.support.stage_api import TESTCLIENT_HOSTS
from workflow.runtime import PlacementBackend

pytestmark = pytest.mark.cloud

UNKNOWN = "00000000-0000-4000-8000-0000000000ff"


@pytest.fixture
def world(cloud_config, cloud_client, cloud_run_id, tmp_path):
    settings = Settings(
        _env_file=None,
        supabase_url=cloud_config.url,
        supabase_key=cloud_config.key,
        workspace_dir=str(tmp_path / "workspace"),
        allowed_hosts=TESTCLIENT_HOSTS,
    )
    backend = PlacementBackend(settings, cloud_client, QuestionnaireStore(cloud_client))
    created: list[str] = []
    with TestClient(create_app(settings, backend=backend)) as api, SAMPLE_IFC.open("rb") as f:
        response = api.post(
            "/projects",
            data={"name": f"pytest-{cloud_run_id}-mcp-m01"},
            files={"file": (SAMPLE_IFC.name, f, "application/octet-stream")},
        )
    assert response.status_code == 201, response.text
    created.append(response.json()["project_id"])
    try:
        yield settings, backend, created[0]
    finally:
        delete_projects(cloud_config, cloud_client, created)


def test_read_only_tools_on_test_project(world):
    settings, backend, project_id = world

    async def scenario(client):  # noqa: ANN001, ANN202
        tools = {tool.name for tool in (await client.list_tools()).tools}
        listed = await client.call_tool("project_list", {})
        status = await client.call_tool("pipeline_get_status", {"project_id": project_id})
        spaces = await client.call_tool("ifc_get_spaces", {"project_id": project_id})
        missing = await client.call_tool("pipeline_get_status", {"project_id": UNKNOWN})
        return tools, listed, status, spaces, missing

    tools, listed, status, spaces, missing = in_process(settings, backend, scenario)
    assert tools == HOST_TOOLS
    assert project_id in {p["project_id"] for p in listed.structured_content["data"]}
    assert status.is_error is False
    stages = status.structured_content["data"]["stages"]
    assert [s["stage"] for s in stages][0] == "questionnaire"
    assert spaces.is_error is False and len(spaces.structured_content["data"]) == 4
    assert missing.is_error is True
    assert missing.structured_content["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


def test_object_rules_come_from_the_real_playbook_table(world):
    _settings, backend, _project_id = world
    rules = backend.playbook.object_rules()
    assert rules and len({rule.rule_id for rule in rules}) == len(rules)
