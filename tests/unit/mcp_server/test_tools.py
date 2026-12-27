"""M01 — tool MCP chỉ đọc qua client MCP trong tiến trình (docs/mcp-architecture.md §5, §6).

Fake Supabase + playbook giả + ``Ifc4_SampleHouse.ifc``; không mạng.
"""

from __future__ import annotations

import json
import uuid

import pytest

from contracts.common import ErrorCode
from tests.support.mcp_harness import (
    HOST_TOOLS,
    READ_ONLY_TOOLS,
    create_project,
    in_process,
    make_backend,
)
from tools.registry import is_forbidden_agent_tool
from workflow.host_tools import HostTools, host_registry

UNKNOWN = "00000000-0000-4000-8000-0000000000ff"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    settings, client, backend = make_backend(tmp_path_factory.mktemp("mcp"))
    project_id = create_project(settings, backend)
    return settings, client, backend, project_id


def call(world, name, arguments):
    settings, _client, backend, _pid = world

    async def scenario(client):
        return await client.call_tool(name, arguments)

    return in_process(settings, backend, scenario)


def list_tools(world):
    settings, _client, backend, _pid = world

    async def scenario(client):
        return (await client.list_tools()).tools

    return in_process(settings, backend, scenario)


def test_lists_exact_host_toolset_with_explicit_project_id(world):
    tools = {tool.name: tool for tool in list_tools(world)}
    assert set(tools) == HOST_TOOLS
    for name, tool in tools.items():
        schema = tool.input_schema
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        if name in {"project_list", "workbench_open", "issue_guide"}:
            assert "project_id" not in schema.get("required", [])
        else:
            assert "project_id" in schema["required"]
            assert schema["properties"]["project_id"]["type"] == "string"


def test_annotations_mark_m01_tools_read_only_and_session_tools_as_writes(world):
    for tool in list_tools(world):
        assert tool.annotations is not None
        assert tool.annotations.open_world_hint is False
        # M03 thêm placement_get_draft, ifc_get_placement_context (đọc), placement_modify_draft (ghi).
        if tool.name in READ_ONLY_TOOLS:
            assert tool.annotations.read_only_hint is True
        else:  # M02, M03: tool ghi, không phá hủy (draft không bị xóa)
            assert tool.name in HOST_TOOLS - READ_ONLY_TOOLS
            assert tool.annotations.read_only_hint is False
            assert tool.annotations.destructive_hint is False


def test_input_schema_is_the_registry_schema(world):
    """Schema MCP lấy nguyên từ ToolRegistry, không sinh lại từ hàm vỏ."""
    settings, _client, backend, _pid = world
    registry = host_registry(HostTools(backend, settings))
    expected = {schema["name"]: schema for schema in registry.schemas()}
    for tool in list_tools(world):
        assert tool.input_schema == expected[tool.name]["parameters"]
        assert tool.description == expected[tool.name]["description"]


def test_no_privileged_tool_is_exposed(world):
    names = [tool.name for tool in list_tools(world)]
    assert not [name for name in names if is_forbidden_agent_tool(name)]
    for name in names:
        assert not name.endswith(("_approve", "_apply")) and not name.startswith("export_")
        assert name != "stage_reopen"


def test_project_list_returns_tool_result_and_short_text(world):
    *_, project_id = world
    result = call(world, "project_list", {})
    assert result.is_error is False
    data = result.structured_content
    assert data["status"] == "ok"
    assert [p["project_id"] for p in data["data"]] == [project_id]
    assert data["data"][0]["phase"] == "IFC_LOADED"
    line = result.content[0].text
    assert "\n" not in line and line.startswith("project_list: ok")
    assert json.loads(result.content[1].text) == data


def test_pipeline_get_status_reads_every_stage(world):
    *_, project_id = world
    result = call(world, "pipeline_get_status", {"project_id": project_id})
    data = result.structured_content
    assert result.is_error is False and data["status"] == "ok"
    assert [s["stage"] for s in data["data"]["stages"]] == [
        "questionnaire",
        "devices",
        "panels",
        "routing",
        "sizing",
        "export",
    ]
    assert {s["status"] for s in data["data"]["stages"]} == {"not_started"}
    assert data["data"]["pending_proposals"] == 0


@pytest.mark.parametrize(
    "name", ["pipeline_get_status", "ifc_get_building_summary", "ifc_get_spaces", "workbench_open"]
)
@pytest.mark.parametrize("project_id", [UNKNOWN, "not-a-uuid", str(uuid.uuid4())])
def test_unknown_project_is_a_coded_error_not_a_stack_trace(world, name, project_id):
    result = call(world, name, {"project_id": project_id})
    assert result.is_error is True
    data = result.structured_content
    assert data["status"] == "error"
    issue = data["issues"][0]
    assert issue["code"] == ErrorCode.INVALID_TOOL_CALL
    assert (issue["entity_type"], issue["entity_id"]) == ("project", project_id)
    text = " ".join(block.text for block in result.content)
    assert "Traceback" not in text and "KeyError" not in text
    assert result.content[0].text.startswith(f"{name}: lỗi INVALID_TOOL_CALL")


def test_missing_or_extra_arguments_are_invalid_tool_calls(world):
    missing = call(world, "pipeline_get_status", {})
    assert missing.structured_content["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL
    *_, project_id = world
    extra = call(world, "pipeline_get_status", {"project_id": project_id, "stage": "devices"})
    assert extra.is_error is True
    assert extra.structured_content["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


def test_unknown_tool_name_is_refused_with_code(world):
    result = call(world, "stage_" + "approve", {"project_id": UNKNOWN})
    assert result.is_error is True
    assert result.structured_content["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


def test_ifc_tools_read_the_project_model(world):
    *_, project_id = world
    summary = call(world, "ifc_get_building_summary", {"project_id": project_id})
    assert summary.is_error is False
    storeys = summary.structured_content["data"]["storeys"]
    assert [s["name"] for s in storeys] == ["Ground Floor", "Roof"]
    spaces = call(world, "ifc_get_spaces", {"project_id": project_id})
    rows = spaces.structured_content["data"]
    assert len(rows) == 4 and spaces.content[0].text == "ifc_get_spaces: ok, 4 mục"
    roof = storeys[1]["storey_id"]
    one = call(world, "ifc_get_spaces", {"project_id": project_id, "storey_id": roof})
    assert {r["storey_id"] for r in one.structured_content["data"]} == {roof}


def test_workbench_open_returns_local_url_without_token(world):
    settings, _client, _backend, project_id = world
    plain = call(world, "workbench_open", {}).structured_content["data"]
    assert plain["url"] == settings.workbench_url == "http://127.0.0.1:8000"
    named = call(world, "workbench_open", {"project_id": project_id}).structured_content["data"]
    assert (named["project_id"], named["project_name"]) == (project_id, "mcp-m01")
    assert "token" not in json.dumps(named).lower()
