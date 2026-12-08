"""F002 — store runtime trên Supabase project test (marker cloud, chạy với --run-cloud)."""

from __future__ import annotations

import hashlib
import uuid

import pytest

from contracts.common import ErrorCode, Stage
from database.artifact_store import ArtifactStore
from database.errors import VersionConflict
from database.event_store import EventStore
from database.project_store import ProjectStore, create_file_record
from database.revision_store import RevisionStore

pytestmark = pytest.mark.cloud


@pytest.fixture
def state_project(cloud_client, cloud_project):
    pid = cloud_project["id"]
    file_row = create_file_record(
        cloud_client,
        {
            "project_id": pid,
            "file_kind": "architecture",
            "original_name": "a.ifc",
            "object_path": f"{pid}/architecture/{uuid.uuid4().hex}.ifc",
            "size_bytes": 1,
            "sha256": hashlib.sha256(b"a").hexdigest(),
            "ifc_schema": "IFC4",
        },
    )
    ProjectStore(cloud_client).create_state(
        pid, architecture_file_id=file_row["id"], model_revision="m1"
    )
    return pid


def test_save_state_conflict_cloud(cloud_client, state_project):
    store = ProjectStore(cloud_client)
    assert store.get_state(state_project).state_revision == 1
    saved = store.save_state(state_project, 1, {"phase": "QUESTIONNAIRE"})
    assert saved.state_revision == 2
    with pytest.raises(VersionConflict) as info:
        store.save_state(state_project, 1, {"phase": "IFC_LOADED"})
    assert info.value.code == ErrorCode.VERSION_CONFLICT
    assert store.get_state(state_project).phase == "QUESTIONNAIRE"


def test_set_stage_status_conflict_cloud(cloud_client, state_project):
    store = RevisionStore(cloud_client)
    assert store.stage_state(state_project, Stage.DEVICES).status == "not_started"
    store.set_stage_status(state_project, Stage.DEVICES, "running", expected="not_started")
    with pytest.raises(VersionConflict):
        store.set_stage_status(state_project, Stage.DEVICES, "running", expected="not_started")
    assert store.stage_state(state_project, Stage.DEVICES).status == "running"


def test_agent_turns_filtered_by_stage_cloud(cloud_client, cloud_project):
    pid = cloud_project["id"]
    events = EventStore(cloud_client)
    rows = [
        {"project_id": pid, "stage": "devices", "role": "user", "content": f"d{i}"}
        for i in range(22)
    ]
    cloud_client.table("agent_turns").insert(rows).execute()
    events.append_turn(pid, Stage.PANELS, "assistant", "p")
    history = events.turns(pid, Stage.DEVICES)
    assert len(history) == 20 and history[0]["content"] == "d2" and history[-1]["content"] == "d21"
    assert events.turns(pid, Stage.PANELS) == [{"role": "assistant", "content": "p"}]


def test_artifact_upload_deterministic_cloud(cloud_client, cloud_project):
    store = ArtifactStore(cloud_client)
    path = f"{cloud_project['id']}/devices/plan-v1/sld/test.svg"
    first = store.upload("artifacts", path, b"<svg>1</svg>", "image/svg+xml")
    again = store.upload("artifacts", path, b"<svg>1</svg>", "image/svg+xml")
    assert (first.status, again.status) == ("uploaded", "already_exists")
    with pytest.raises(VersionConflict):
        store.upload("artifacts", path, b"<svg>2</svg>", "image/svg+xml")
