"""F004 — ToolRegistry luôn trả ToolResult với mã lỗi chuẩn (§8.1, §8.5)."""

import logging

import pytest

from config.logging import ContextFilter, log_context
from contracts.common import ErrorCode, ToolResult
from database.errors import VersionConflict
from tools.registry import ToolRegistry, is_forbidden_agent_tool

SECRET_TRACE_MARKER = "very-internal-detail-xyz"


def make_registry():
    registry = ToolRegistry()

    def echo_space(space_id: str, limit: int = 10) -> dict:
        """Trả lại space_id và limit; tool thử nghiệm để kiểm tra schema và kết quả."""
        return {"space_id": space_id, "limit": limit}

    def explode() -> dict:
        """Luôn ném RuntimeError để kiểm tra đường lỗi TOOL_FAILED của registry."""
        raise RuntimeError(SECRET_TRACE_MARKER)

    def reject(value: int) -> dict:
        """Ném ValueError nghiệp vụ; registry phải chuyển thành INVALID_TOOL_CALL."""
        raise ValueError(f"giá trị {value} không hợp lệ")

    def conflict() -> dict:
        """Ném VersionConflict của store; registry giữ nguyên mã VERSION_CONFLICT."""
        raise VersionConflict("version cũ")

    def native() -> ToolResult[dict]:
        """Tool mới trả ToolResult partial kèm missing data cho Agent đọc."""
        return ToolResult[dict](status="partial", data={"n": 1}, assumptions=["giả định"])

    def secret_internal(x: int) -> int:
        """Tool hệ thống, orchestrator gọi trực tiếp; không bao giờ lộ cho Agent."""
        return x * 2

    for function in (echo_space, explode, reject, conflict, native):
        registry.add(function)
    registry.add(secret_internal, kind="system")
    return registry


def test_execute_wraps_legacy_dict_as_ok_result():
    result = make_registry().execute("echo_space", {"space_id": "abc"})
    assert result == ToolResult(status="ok", data={"space_id": "abc", "limit": 10}).model_dump(
        mode="json"
    )


def test_execute_passes_native_tool_result():
    result = make_registry().execute("native", {})
    assert result["status"] == "partial" and result["assumptions"] == ["giả định"]


def test_execute_invalid_arguments():
    registry = make_registry()
    for arguments in ({"space_id": "abc", "extra": 1}, {}, {"space_id": 5}, "not-a-dict"):
        result = registry.execute("echo_space", arguments)
        assert result["status"] == "error"
        assert result["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL
    unknown = registry.execute("does_not_exist", {})
    assert unknown["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


def test_execute_value_error_is_invalid_tool_call():
    result = make_registry().execute("reject", {"value": 3})
    assert result["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL
    assert "giá trị 3" in result["issues"][0]["message"]


def test_execute_keeps_store_error_code():
    result = make_registry().execute("conflict", {})
    assert result["issues"][0]["code"] == ErrorCode.VERSION_CONFLICT


def test_execute_wraps_exception_as_tool_failed():
    result = make_registry().execute("explode", {})
    assert result["status"] == "error"
    assert [issue["code"] for issue in result["issues"]] == [ErrorCode.TOOL_FAILED]
    assert result["issues"][0]["severity"] == "error"


def test_tool_failed_result_has_no_traceback():
    text = str(make_registry().execute("explode", {}))
    assert SECRET_TRACE_MARKER not in text
    assert "Traceback" not in text and "RuntimeError" not in text


def test_tool_failed_log_has_run_id_and_tool(caplog):
    caplog.handler.addFilter(ContextFilter())
    with caplog.at_level(logging.ERROR, logger="tools.registry"):
        with log_context(run_id="run-123", project_id="p-1", stage="devices"):
            make_registry().execute("explode", {})
    record = next(r for r in caplog.records if r.getMessage() == "tool failed")
    assert record.run_id == "run-123"
    assert record.tool == "explode"
    assert record.error_code == "TOOL_FAILED"
    assert record.exc_info is not None  # stack chỉ nằm trong log


def test_system_tools_hidden_from_agent():
    registry = make_registry()
    assert "secret_internal" not in {schema["name"] for schema in registry.schemas()}
    denied = registry.execute("secret_internal", {"x": 2})
    assert denied["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL
    assert registry.execute_system("secret_internal", {"x": 2})["data"] == 4


def test_subset_limits_schemas_and_execution():
    registry = make_registry()
    child = registry.subset({"echo_space", "secret_internal", "not_registered_yet"})
    assert [schema["name"] for schema in child.schemas()] == ["echo_space"]
    assert child.execute("native", {})["status"] == "error"
    assert child.execute("echo_space", {"space_id": "a"})["status"] == "ok"
    assert [s["name"] for s in registry.schemas(toolset={"native"})] == ["native"]


@pytest.mark.parametrize(
    "name",
    [
        "placement_approve",
        "panel_apply",
        "export_build",
        "stage_reopen",
        "design_apply",
        "ifc_apply_placements_batch",
        "approve_placement_plan",
    ],
)
def test_registry_refuses_privileged_agent_tools(name):
    def privileged() -> dict:
        """Tool đặc quyền thử nghiệm: duyệt/áp dụng/xuất chỉ dành cho hệ thống."""
        return {}

    assert is_forbidden_agent_tool(name)
    with pytest.raises(ValueError, match="Privileged"):
        ToolRegistry().add(privileged, name=name)
    ToolRegistry().add(privileged, name=name, kind="system")  # tool system thì được


@pytest.mark.parametrize("name", ["placement_save_draft", "export_status_x", "panel_validate"])
def test_forbidden_name_matcher(name):
    assert is_forbidden_agent_tool(name) is name.startswith("export_")
