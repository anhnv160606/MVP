"""M01 — ``HostTools`` (workflow/host_tools.py): kiểm tra project, cache IFC, đọc playbook chỉ đọc."""

from __future__ import annotations

from contracts.common import ErrorCode
from database.playbook_store import PlaybookRepository
from tests.support.mcp_harness import create_project, make_backend
from workflow.host_tools import READ_ONLY_TOOLS, HostTools, host_registry


def test_project_without_state_is_a_coded_error(tmp_path):
    settings, client, backend = make_backend(tmp_path)
    row = client.table("projects").insert({"name": "chưa tải IFC"}).execute().data[0]
    tools = HostTools(backend, settings)
    result = tools.pipeline_get_status(str(row["id"]))
    assert result.status == "error"
    assert result.issues[0].code == ErrorCode.INVALID_TOOL_CALL
    assert "chưa có trạng thái" in result.issues[0].message
    listed = tools.project_list().data
    assert [(p.project_id, p.phase) for p in listed] == [(str(row["id"]), None)]


def test_ifc_model_is_cached_per_project_and_revision(tmp_path):
    settings, _client, backend = make_backend(tmp_path)
    project_id = create_project(settings, backend)
    tools = HostTools(backend, settings)
    assert tools.ifc_get_spaces(project_id).status == "ok"
    assert tools.ifc_get_building_summary(project_id).status == "ok"
    assert len(tools._models) == 1


def test_object_rules_read_does_not_pin_or_upload_a_snapshot(tmp_path):
    settings, client, backend = make_backend(tmp_path)
    rules = PlaybookRepository(client).object_rules()
    assert rules and all(rule.rule_id for rule in rules)
    assert client.storage.buckets["playbook-snapshots"] == {}


def test_registry_holds_read_only_m01_tools_and_m02_session_tools(tmp_path):
    settings, _client, backend = make_backend(tmp_path)
    registry = host_registry(HostTools(backend, settings))
    names = {schema["name"] for schema in registry.schemas()}
    assert (
        names
        == READ_ONLY_TOOLS
        | {
            "stage_start",
            "stage_submit",
            "stage_cancel",
            "placement_modify_draft",  # M03: tool ghi của stage devices (tool đọc nằm trong READ_ONLY_TOOLS)
            "routing_modify_draft",  # M06
            "questionnaire_save_draft",  # M04: chỉ lưu nháp bảng hỏi; không có tool nộp
            "panel_modify_draft",  # M05
            "panel_place_main",  # M25: host sửa được mọi phần tử kỹ sư sửa được
            "routing_place_riser",
            "sizing_modify_draft",
            "stage_continue",  # M40
            "design_recompute",
            "proposal_find",  # M42
            "proposal_present",
        }
    )
