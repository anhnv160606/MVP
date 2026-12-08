"""F016 — ``PanelSldRenderer`` (tools/phase2/panel_sld.py) trên FakeSupabase: Storage + artifacts."""

from __future__ import annotations

from typing import Any

import pytest

from contracts.common import ErrorCode
from contracts.sld import RenderSldInput
from sld.renderer import UNVERIFIED_NOTE
from tests.fakes.fake_supabase import FakeSupabase
from tests.unit.sld.test_renderer import plan
from tools.phase2.panel_sld import PanelSldRenderer, sld_object_path

PROJECT = "proj-1"
PLAN = "plan-1"


def revision(client: FakeSupabase, issues: list[dict[str, Any]] | None = None) -> None:
    client.insert_row(
        "design_revisions",
        {
            "project_id": PROJECT,
            "stage": "panels",
            "plan_id": PLAN,
            "version": 1,
            "payload": plan().model_dump(mode="json"),
            "validation": {"valid": True, "issues": issues or []},
        },
    )


@pytest.fixture
def client() -> FakeSupabase:
    return FakeSupabase()


def test_render_uploads_one_svg_per_page_and_is_idempotent(client):
    revision(client)
    renderer = PanelSldRenderer(client, PROJECT)
    first = renderer(PLAN, 1)
    assert [r.status for r in first] == ["ready"] * 4
    store = client.storage.buckets["artifacts"]
    for page_id in ("tree", "P", "Q", "R"):
        svg = store[sld_object_path(PROJECT, PLAN, 1, page_id)]
        assert svg.startswith(b"<?xml") and UNVERIFIED_NOTE.encode() not in svg
    files = client.tables["project_files"]
    assert {f["file_kind"] for f in files} == {"sld_svg"}
    assert {f["status"] for f in files} == {"ready"} and {f["bucket"] for f in files} == {
        "artifacts"
    }
    rows = client.tables["artifacts"]
    assert len(rows) == 4 and {r["kind"] for r in rows} == {"sld_preliminary"}
    assert first[0].download_url == f"/projects/{PROJECT}/artifacts/{first[0].artifact_id}/download"

    again = renderer.panel_render_sld(RenderSldInput(stage="panels", plan_id=PLAN, version=1))
    assert again.status == "ok" and again.data is not None
    assert [r.artifact_id for r in again.data.artifacts] == [r.artifact_id for r in first]
    assert len(client.tables["artifacts"]) == 4 and len(client.tables["project_files"]) == 4


def test_unverified_issue_prints_note(client):
    revision(
        client, [{"code": ErrorCode.PLAYBOOK_UNVERIFIED, "severity": "warning", "message": "x"}]
    )
    PanelSldRenderer(client, PROJECT)(PLAN, 1)
    tree = client.storage.buckets["artifacts"][sld_object_path(PROJECT, PLAN, 1, "tree")]
    assert UNVERIFIED_NOTE.encode() in tree


def test_missing_revision_records_failed_artifact(client):
    result = PanelSldRenderer(client, PROJECT).panel_render_sld(
        RenderSldInput(stage="panels", plan_id=PLAN, version=7)
    )
    assert result.status == "error" and result.data is not None
    assert [r.status for r in result.data.artifacts] == ["failed"]
    (row,) = client.tables["artifacts"]
    assert row["status"] == "failed" and row["error"]["type"] == "LookupError"
    assert client.storage.buckets["artifacts"] == {}


def test_sizing_stage_is_not_supported_yet(client):
    result = PanelSldRenderer(client, PROJECT).panel_render_sld(
        RenderSldInput(stage="sizing", plan_id=PLAN, version=1)
    )
    assert result.status == "error" and result.issues[0].code == ErrorCode.INVALID_TOOL_CALL
