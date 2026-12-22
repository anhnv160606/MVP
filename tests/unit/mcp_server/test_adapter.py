"""M01 — ``RegistryAdapter``: giữ mã lỗi §8.5, không lộ stack trace, chặn tool đặc quyền."""

from __future__ import annotations

from dataclasses import replace

import pytest

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict, VersionConflict
from mcp_server.adapter import RegistryAdapter, summary_line, tool_annotations
from mcp_server.server import create_server
from tests.support.mcp_harness import run_client
from tools.registry import ToolRegistry


def failing_registry() -> ToolRegistry:
    registry = ToolRegistry()

    def draft_conflict(project_id: str) -> dict:
        """Test tool that always fails with an optimistic concurrency conflict from the store."""
        raise VersionConflict("Lưu revision: VERSION_CONFLICT", {"expected": 1})

    def stale_source(project_id: str) -> dict:
        """Test tool that always fails because a pinned source changed since the draft was made."""
        raise StoreConflict(ErrorCode.STALE_SOURCE, "nguồn đã đổi")

    def crash(project_id: str) -> dict:
        """Test tool that crashes with an unexpected backend exception carrying internal detail."""
        raise RuntimeError("chi tiết nội bộ: password=hunter2")

    def write_tool(project_id: str) -> dict:
        """Test tool that would write a draft; only used to check the write annotations."""
        return {"ok": True}

    for tool in (draft_conflict, stale_source, crash, write_tool):
        registry.add(tool)
    return registry


def call(name: str):
    server = create_server(RegistryAdapter(failing_registry(), read_only={"draft_conflict"}))

    async def scenario(client):
        return await client.call_tool(name, {"project_id": "p"})

    return run_client(server, scenario)


@pytest.mark.parametrize(
    ("name", "code"),
    [("draft_conflict", ErrorCode.VERSION_CONFLICT), ("stale_source", ErrorCode.STALE_SOURCE)],
)
def test_error_codes_are_kept_in_structured_content(name, code):
    result = call(name)
    assert result.is_error is True
    assert result.structured_content["status"] == "error"
    assert result.structured_content["issues"][0]["code"] == code
    assert result.content[0].text.startswith(f"{name}: lỗi {code}")


def test_unexpected_exception_is_tool_failed_without_internal_detail():
    result = call("crash")
    assert result.structured_content["issues"][0]["code"] == ErrorCode.TOOL_FAILED
    text = " ".join(block.text for block in result.content)
    assert "hunter2" not in text and "Traceback" not in text and "RuntimeError" not in text


def test_write_tools_get_write_annotations():
    server = create_server(RegistryAdapter(failing_registry(), read_only={"draft_conflict"}))

    async def scenario(client):
        return {tool.name: tool.annotations for tool in (await client.list_tools()).tools}

    annotations = run_client(server, scenario)
    assert annotations["draft_conflict"].read_only_hint is True
    write = annotations["write_tool"]
    assert (write.read_only_hint, write.destructive_hint, write.open_world_hint) == (
        False,
        False,
        False,
    )
    assert tool_annotations(False) == write


@pytest.mark.parametrize(
    "name", ["devices_approve", "panel_apply", "export_build", "stage_reopen", "ifc_apply_layer"]
)
def test_adapter_refuses_privileged_tool_even_if_registry_holds_one(name):
    registry = failing_registry()
    # ToolRegistry.add() đã từ chối tên đặc quyền; giả lập registry bị sửa tay để kiểm lớp chặn thứ hai.
    registry.tools[name] = replace(
        registry.tools["write_tool"],
        schema={
            **registry.tools["write_tool"].schema,
            "name": name,
        },
    )
    with pytest.raises(ValueError, match="đặc quyền"):
        RegistryAdapter(registry)


def test_registry_refuses_privileged_agent_tool():
    registry = ToolRegistry()

    def stage_reopen(project_id: str, stage: Stage) -> dict:
        """Would reopen an approved stage; must never be exposed to the host AI."""
        return {}

    with pytest.raises(ValueError, match="Privileged"):
        registry.add(stage_reopen)


def test_summary_line_is_one_short_line():
    ok = {"status": "ok", "data": [1, 2, 3], "issues": [{"severity": "warning"}]}
    assert summary_line("ifc_get_spaces", ok) == "ifc_get_spaces: ok, 3 mục, 1 issue"
    error = {
        "status": "error",
        "issues": [{"severity": "error", "code": "INVALID_TOOL_CALL", "message": "sai"}],
    }
    assert summary_line("x", error) == "x: lỗi INVALID_TOOL_CALL — sai"
