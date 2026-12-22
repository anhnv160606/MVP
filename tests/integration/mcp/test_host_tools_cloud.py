"""M01 — tool MCP chỉ đọc trên Supabase project test (marker cloud, AGENTS.md §4.1).

Project tạo bằng Workbench ``POST /projects`` (tên ``pytest-<run_id>-sample``, fixture session
``sample_cloud_project``), đọc lại qua client MCP trong tiến trình; dọn ở cuối lượt chạy.
"""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from database.questionnaire_store import QuestionnaireStore
from tests.support.mcp_harness import HOST_TOOLS, in_process
from tests.support.shared_projects import cloud_settings
from workflow.runtime import PlacementBackend

pytestmark = pytest.mark.cloud

UNKNOWN = "00000000-0000-4000-8000-0000000000ff"


@pytest.fixture
def world(cloud_config, cloud_client, sample_cloud_project, tmp_path):
    """Project nhà mẫu dùng chung (upload một lần mỗi lượt, ``sample_cloud_project``); hai test ở
    đây chỉ đọc. Workspace riêng mỗi test: MCP đọc IFC từ Storage với cache lạnh."""
    assert sample_cloud_project.status_code == 201, sample_cloud_project.text
    settings = cloud_settings(cloud_config, tmp_path / "workspace")
    backend = PlacementBackend(settings, cloud_client, QuestionnaireStore(cloud_client))
    return settings, backend, sample_cloud_project.project_id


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
