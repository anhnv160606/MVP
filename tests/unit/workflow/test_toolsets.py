"""F004 — toolset theo stage không chứa tool đặc quyền (§7.2)."""

import fnmatch

import pytest

from contracts.common import Stage
from workflow.pipeline import (
    AGENT_FORBIDDEN_PATTERNS,
    RECONCILE_TOOLSETS,
    STAGE_ORDER,
    TOOLSETS,
    assert_toolset_safe,
    toolset_for,
)


def test_stage_is_reexported_from_contracts():
    from workflow import pipeline

    assert pipeline.Stage is Stage
    assert STAGE_ORDER == tuple(Stage)


@pytest.mark.parametrize("stage", list(Stage))
def test_toolsets_exclude_privileged_tools(stage):
    for names in (TOOLSETS[stage], RECONCILE_TOOLSETS.get(stage, frozenset())):
        for name in names:
            assert not any(fnmatch.fnmatch(name, p) for p in AGENT_FORBIDDEN_PATTERNS), name
    assert toolset_for(stage) == TOOLSETS[stage]


def test_assert_toolset_safe_rejects_approve():
    for bad in ("placement_approve", "sizing_apply", "export_build", "stage_reopen"):
        with pytest.raises(ValueError, match="đặc quyền"):
            assert_toolset_safe({"panel_validate", bad})
    assert_toolset_safe({"panel_validate", "pipeline_get_status"})


def test_every_agent_stage_has_common_tools():
    for stage in (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING):
        assert {"pipeline_get_status", "pipeline_propose_change"} <= TOOLSETS[stage]
    assert TOOLSETS[Stage.QUESTIONNAIRE] == frozenset() == TOOLSETS[Stage.EXPORT]


def test_reconcile_panels_cannot_save_new_draft():
    reconcile = toolset_for(Stage.PANELS, reconcile=True)
    assert "panel_save_draft" not in reconcile and "panel_modify_draft" in reconcile


def test_devices_toolset_uses_placement_names():
    """F010: TOOLSETS[devices] dùng tên placement_* (bỏ tên cũ) và khớp tool runtime đăng ký."""
    from pathlib import Path

    from config.settings import Settings
    from database.playbook_store import PlaybookRepository
    from database.questionnaire_store import QuestionnaireStore
    from tests.support.playbook_fixture import fake_playbook_client
    from tools.registry import is_forbidden_agent_tool
    from workflow.pipeline import COMMON_TOOLS
    from workflow.runtime import PlacementBackend

    legacy = {
        "engine_validate_placements",
        "draft_save_placements",
        "draft_get_placements",
        "ifc_modify_device",
        "ifc_remove_device",
    }
    assert not legacy & TOOLSETS[Stage.DEVICES]
    client = fake_playbook_client()
    revision = PlaybookRepository(client).snapshot("schema-only").playbook_revision
    backend = PlacementBackend(Settings(_env_file=None), client, QuestionnaireStore(client))
    fixture = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
    registry = backend.registry(
        {
            "project_id": "schema-only",
            "architecture_path": str(fixture),
            "architecture_file_id": "f",
            "model_revision": "m",
            "playbook_revision": revision,
            "questionnaire_revision": None,
        }
    )
    exposed = {schema["name"] for schema in registry.subset(TOOLSETS[Stage.DEVICES]).schemas()}
    # F019: tool chung (pipeline_*) đã hiện thực → mọi tên trong toolset đều được đăng ký.
    # draft_get_form (M25) chỉ có ở HostTools, không ở registry runtime.
    host_only = {"draft_get_form"}
    assert exposed == TOOLSETS[Stage.DEVICES] - host_only
    assert COMMON_TOOLS - host_only <= exposed
    # M12: engine đặt toàn bộ; M25: host AI đọc và sửa mọi thiết bị của draft.
    assert {"placement_get_draft", "placement_modify_draft"} <= exposed
    assert not {"devices_get_room_brief", "placement_upsert_room"} & set(registry.tools)
    assert (
        not {"placement_save_draft", "placement_validate", "playbook_get_mounting_rule"} & exposed
    )
    assert not any(is_forbidden_agent_tool(name) for name in registry.tools)
