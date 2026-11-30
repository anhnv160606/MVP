"""F004 — toolset theo stage không chứa tool đặc quyền (§7.2)."""

import fnmatch

import pytest

from agent.pipeline import (
    AGENT_FORBIDDEN_PATTERNS,
    RECONCILE_TOOLSETS,
    STAGE_ORDER,
    TOOLSETS,
    assert_toolset_safe,
    toolset_for,
)
from contracts.common import Stage


def test_stage_is_reexported_from_contracts():
    from agent import pipeline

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


def test_devices_toolset_keeps_phase1_tools_until_f010():
    from agent.runtime import PlacementBackend
    from config.settings import Settings

    backend = PlacementBackend(Settings(_env_file=None), None, None)
    registry = backend.registry(
        {
            "project_id": "schema-only",
            "ifc_path": "tests/fixtures/Ifc4_SampleHouse.ifc",
            "source_file_id": "s",
            "plan": None,
        },
        {"questionnaire_revision": 1},
    )
    exposed = {schema["name"] for schema in registry.subset(TOOLSETS[Stage.DEVICES]).schemas()}
    assert exposed == set(registry.tools)  # không mất tool Phase 1 nào
    assert "draft_save_placements" in exposed
