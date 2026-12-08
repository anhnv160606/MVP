"""F010 — draft đặt thiết bị trên ``design_revisions`` của Supabase project test (marker cloud).

Dùng RPC ``design_save_revision`` thật: idempotent theo ``request_id``, ``VERSION_CONFLICT`` khi
sai version, ``LOCK_CONFLICT`` khi Agent sửa trường kỹ sư đã khóa, xóa = thiếu thiết bị trong bản mới.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pytest

from contracts.common import ErrorCode, SourceRefs
from database.playbook_store import PlaybookRepository
from database.project_store import ProjectStore, create_file_record
from database.revision_store import RevisionStore
from ifc_engine.reader import BuildingReader
from tools.phase1.placement_drafts import LockConflict, PlacementService, device_id_for

pytestmark = pytest.mark.cloud

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
HALL, PARTITION, CEILING = (
    "3w0zWKm7n8SB1qbfwUzt0G",
    "3cUkl32yn9qRSPvBJVyWXt",
    "3cUkl32yn9qRSPvBJVyWgM",
)


@pytest.fixture
def service(cloud_client, cloud_project):
    project_id = cloud_project["id"]
    sha = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    file_row = create_file_record(
        cloud_client,
        {
            "project_id": project_id,
            "file_kind": "architecture",
            "original_name": FIXTURE.name,
            "object_path": f"{project_id}/architecture/{uuid.uuid4().hex}.ifc",
            "size_bytes": FIXTURE.stat().st_size,
            "sha256": sha,
            "ifc_schema": "IFC4",
        },
    )
    ProjectStore(cloud_client).create_state(
        project_id, architecture_file_id=file_row["id"], model_revision=sha
    )
    snapshot = PlaybookRepository(cloud_client).snapshot(project_id)
    return PlacementService(
        project_id,
        reader=BuildingReader(FIXTURE, sha, snapshot.object_rules),
        snapshot=snapshot,
        revisions=RevisionStore(cloud_client),
        source_refs=SourceRefs(
            project_id=project_id,
            architecture_file_id=file_row["id"],
            model_revision=sha,
            playbook_revision=snapshot.playbook_revision,
        ),
    )


def outlet(y=-0.8):
    return {
        "proposed_id": "o1",
        "device_type": "outlet",
        "space_id": HALL,
        "host_id": PARTITION,
        "position": {"x": 1.6677, "y": y, "z": 0.4},
    }


LIGHT = {
    "proposed_id": "l1",
    "device_type": "light",
    "space_id": HALL,
    "host_id": CEILING,
    "position": {"x": 3.9, "y": -0.1, "z": 2.2},
}


def test_placement_drafts_on_design_revisions(service, cloud_client):
    first = service.placement_save_draft([outlet(), LIGHT], "c1").data
    assert first.version == 1 and first.validation.valid
    assert service.placement_save_draft([outlet(), LIGHT], "c1").data.version == 1  # idempotent

    # Lưu draft thiếu thiết bị cũ = xóa thiết bị đó, có diff.
    second = service.placement_save_draft([outlet()], "c2").data
    removed = [c for c in second.diff.changes if c.change == "removed"]
    assert [c.entity_id for c in removed] == [device_id_for(service.project_id, "l1")]

    # Kỹ sư sửa → khóa trường; Agent sửa trường khóa → LOCK_CONFLICT, không tạo version.
    op = {
        "op": "set",
        "entity_type": "device",
        "entity_id": device_id_for(service.project_id, "o1"),
        "path": "position_m",
        "value": {"x": 1.6677, "y": -0.9, "z": 0.4},
        "reason": "kỹ sư sửa",
    }
    assert service.modify(2, [op], "engineer").version == 3
    with pytest.raises(LockConflict) as error:
        service.placement_save_draft([outlet(-0.5)], "c3")
    assert error.value.code == ErrorCode.LOCK_CONFLICT
    # Sai expected_version → VERSION_CONFLICT từ RPC/so sánh.
    with pytest.raises(Exception) as stale:
        service.modify(2, [op], "engineer")
    assert getattr(stale.value, "code", None) == ErrorCode.VERSION_CONFLICT

    rows = (
        cloud_client.table("design_revisions")
        .select("version,review_status,created_by,schema_version")
        .eq("project_id", service.project_id)
        .order("version")
        .execute()
        .data
    )
    assert [(r["version"], r["created_by"]) for r in rows] == [
        (1, "agent"),
        (2, "agent"),
        (3, "engineer"),
    ]
    assert {r["schema_version"] for r in rows} == {2}
    assert rows[-1]["review_status"] == "pending_review"
