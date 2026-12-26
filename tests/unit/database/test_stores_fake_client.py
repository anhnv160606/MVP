"""F002 — store Supabase chạy trên fake client (không mạng)."""

import uuid

import pytest

from contracts.approval import BUNDLE_STAGES, BundleItem
from contracts.common import (
    ErrorCode,
    RevisionDiff,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from database.approval_store import ApprovalStore
from database.artifact_store import ArtifactStore
from database.context_store import ContextStore
from database.errors import StoreConflict, VersionConflict
from database.event_store import EventStore
from database.project_store import ProjectStore
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from tests.fakes.fake_supabase import FakeAPIError, FakeSupabase

PLAYBOOK = "c" * 64


@pytest.fixture
def client():
    return FakeSupabase()


@pytest.fixture
def project_id(client):
    return client.table("projects").insert({"name": "p"}).execute().data[0]["id"]


def refs(project_id):
    return SourceRefs(
        project_id=project_id,
        architecture_file_id="f",
        model_revision="m1",
        playbook_revision=PLAYBOOK,
    )


def row(project_id, payload, request_id=None, valid=True):
    return revision_to_row(
        request_id=request_id or uuid.uuid4().hex,
        payload=payload,
        schema_version=1,
        source_refs=refs(project_id),
        validation=ValidationReport(valid=valid, validated_payload_hash=canonical_hash(payload)),
        diff=RevisionDiff(base_version=None),
        created_by="agent",
    )


def test_create_state_creates_stage_states(client, project_id):
    state = ProjectStore(client).create_state(
        project_id, architecture_file_id="f", model_revision="m1"
    )
    assert state.state_revision == 1 and state.phase == "IFC_LOADED"
    states = RevisionStore(client).stage_states(project_id)
    assert {s.status for s in states.values()} == {"not_started"}
    assert set(states) == set(Stage)


def test_save_state_conflict(client, project_id):
    store = ProjectStore(client)
    store.create_state(project_id, architecture_file_id="f", model_revision="m1")
    saved = store.save_state(project_id, 1, {"phase": "QUESTIONNAIRE"})
    assert saved.state_revision == 2 and saved.phase == "QUESTIONNAIRE"
    with pytest.raises(VersionConflict) as info:
        store.save_state(project_id, 1, {"phase": "IFC_LOADED"})
    assert info.value.code == ErrorCode.VERSION_CONFLICT
    assert info.value.details == {"current_revision": 2}
    assert store.get_state(project_id).phase == "QUESTIONNAIRE"


def test_save_state_rejects_unknown_fields_and_missing_project(client, project_id):
    store = ProjectStore(client)
    with pytest.raises(ValueError):
        store.save_state(project_id, 1, {"state_revision": 5})
    with pytest.raises(KeyError):
        store.get_state(project_id)
    with pytest.raises(ValueError):
        store.save_state(project_id, 0, {})


def test_revision_save_is_idempotent_and_conflicts(client, project_id):
    store = RevisionStore(client)
    first = store.save(project_id, Stage.DEVICES, row(project_id, {"a": 1}, "r1"), None)
    again = store.save(project_id, Stage.DEVICES, row(project_id, {"a": 1}, "r1"), None)
    assert again["status"] == "existing" and again["row"]["id"] == first["row"]["id"]
    with pytest.raises(VersionConflict, match="request_id_reused"):
        store.save(project_id, Stage.DEVICES, row(project_id, {"a": 2}, "r1"), 1)
    with pytest.raises(VersionConflict, match="expected_version"):
        store.save(project_id, Stage.DEVICES, row(project_id, {"a": 3}), None)
    state = store.stage_state(project_id, Stage.DEVICES)
    assert state.draft_version == 1 and state.has_pending_draft


def test_finalize_conflict_carries_code_and_stage(client, project_id):
    ProjectStore(client).create_state(project_id, architecture_file_id="f", model_revision="m1")
    item = BundleItem(plan_id=uuid.uuid4(), version=1, payload_hash="a" * 64)
    with pytest.raises(VersionConflict) as info:
        ApprovalStore(client).finalize(
            project_id, dict.fromkeys(BUNDLE_STAGES, item), reviewer="eng", request_id="r"
        )
    assert info.value.details["reason"] == "not_latest_draft"
    assert info.value.details["stage"] == "devices"


def test_set_stage_status_conflict(client, project_id):
    ProjectStore(client).create_state(project_id, architecture_file_id="f", model_revision="m1")
    store = RevisionStore(client)
    running = store.set_stage_status(
        project_id, Stage.DEVICES, "running", expected={"not_started", "in_review"}
    )
    assert running.status == "running"
    with pytest.raises(VersionConflict) as info:
        store.set_stage_status(project_id, Stage.DEVICES, "running", expected="not_started")
    assert info.value.details["status"] == "running"
    with pytest.raises(StoreConflict):
        store.set_stage_status(project_id, Stage.DEVICES, "bogus", expected="running")


def test_agent_turns_filtered_by_stage_and_limited_to_20(client, project_id):
    events = EventStore(client)
    for index in range(25):
        events.append_turn(project_id, Stage.DEVICES, "user", f"d{index}")
    events.append_turn(project_id, Stage.PANELS, "assistant", "panel-only")
    history = events.turns(project_id, Stage.DEVICES)
    assert len(history) == 20
    assert history[0]["content"] == "d5" and history[-1]["content"] == "d24"
    assert events.turns(project_id, Stage.PANELS) == [
        {"role": "assistant", "content": "panel-only"}
    ]
    assert events.turns(project_id, Stage.DEVICES, limit=100)[0]["content"] == "d5"
    with pytest.raises(ValueError):
        events.append_turn(project_id, Stage.DEVICES, "tool", "x")


def test_pipeline_events_append_in_order(client, project_id):
    events = EventStore(client)
    run_id = str(uuid.uuid4())
    events.append(project_id, run_id, 1, "tool_start", {"name": "x"})
    events.append(project_id, run_id, 0, "phase", {"phase": "PLACING_DEVICES"})
    assert [e["type"] for e in events.events(project_id, run_id)] == ["phase", "tool_start"]


def test_artifact_upload_same_sha_is_success(client):
    store = ArtifactStore(client)
    first = store.upload("artifacts", "p/devices/x-v1/sld/a.svg", b"<svg/>", "image/svg+xml")
    again = store.upload("artifacts", "p/devices/x-v1/sld/a.svg", b"<svg/>", "image/svg+xml")
    assert first.status == "uploaded" and again.status == "already_exists"
    assert first.sha256 == again.sha256


def test_artifact_upload_other_sha_conflicts(client):
    store = ArtifactStore(client)
    store.upload("artifacts", "p/a.csv", b"a,b")
    with pytest.raises(VersionConflict):
        store.upload("artifacts", "p/a.csv", b"a,c")
    assert client.storage.from_("artifacts").download("p/a.csv") == b"a,b"


def test_artifact_set_create_and_update(client, project_id):
    store = ArtifactStore(client)
    created = store.set(
        project_id,
        {"stage": "panels", "plan_id": str(uuid.uuid4()), "version": 1, "kind": "sld_preliminary"},
    )
    assert created["row"]["status"] == "pending"
    updated = store.set(
        project_id, {"id": created["row"]["id"], "status": "failed", "error": {"code": "X"}}
    )
    assert updated["row"]["status"] == "failed"
    with pytest.raises(VersionConflict):
        store.set(project_id, {"id": str(uuid.uuid4()), "status": "ready"})
    assert len(store.list(project_id, stage="panels")) == 1


def test_context_register_switches_current(client, project_id):
    store = ContextStore(client)
    store.register(project_id, Stage.PANELS, "c1", {"a": 1}, refs(project_id))
    store.register(project_id, Stage.PANELS, "c2", {"a": 2}, refs(project_id))
    assert store.current(project_id, Stage.PANELS)["context_id"] == "c2"
    again = store.register(project_id, Stage.PANELS, "c1", {"a": 1}, refs(project_id))
    assert again["status"] == "existing"
    assert store.current(project_id, Stage.PANELS)["context_id"] == "c1"
    with pytest.raises(VersionConflict):
        store.register(project_id, Stage.PANELS, "c1", {"a": 9}, refs(project_id))


def test_history_tables_cannot_be_deleted(client, project_id):
    RevisionStore(client).save(project_id, Stage.DEVICES, row(project_id, {"a": 1}), None)
    with pytest.raises(FakeAPIError, match="permission denied"):
        client.table("design_revisions").delete().eq("project_id", project_id).execute()
