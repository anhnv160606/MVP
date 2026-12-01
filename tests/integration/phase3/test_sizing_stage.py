"""F027 — draft stage ``sizing`` trên Supabase project test (marker cloud).

RPC ``design_save_revision`` thật (stage ``panels`` làm nguồn cho SLD, rồi ``sizing``); SVG SLD hoàn chỉnh
lên bucket ``artifacts`` (``project_files.file_kind='sld_svg'``, ``artifacts.kind='sld_final'``). Workspace
sizing giả lập ``sizing_fixture`` (giá trị chỉ dùng trong test). Kiểm: lưu + idempotent, SLD tất định,
kỹ sư chọn tay cáp → tự khóa + kiểm tra lại, khóa/version.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest

from contracts.common import (
    RevisionDiff,
    RevisionRef,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from database.artifact_store import ArtifactStore
from database.errors import VersionConflict
from database.project_store import ProjectStore, create_file_record
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from sld.renderer import render_final_sld
from tests.unit.engines.test_sizing_validation import valid_ws
from tools.phase1.placement_drafts import LockConflict
from tools.phase2.panel_sld import ARTIFACT_BUCKET, PanelSldRenderer, sld_object_path
from tools.phase3.sizing_drafts import SizingDraftService

pytestmark = pytest.mark.cloud


@pytest.fixture
def service(cloud_client, cloud_project):
    project_id = cloud_project["id"]
    sha = hashlib.sha256(b"sizing-fixture").hexdigest()
    file_row = create_file_record(
        cloud_client,
        {
            "project_id": project_id,
            "file_kind": "architecture",
            "original_name": "model.ifc",
            "object_path": f"{project_id}/architecture/{uuid.uuid4().hex}.ifc",
            "size_bytes": 1,
            "sha256": sha,
            "ifc_schema": "IFC4",
        },
    )
    ProjectStore(cloud_client).create_state(
        project_id, architecture_file_id=file_row["id"], model_revision=sha
    )
    ws = valid_ws()
    revisions = RevisionStore(cloud_client)
    refs = SourceRefs(
        project_id=project_id,
        architecture_file_id=file_row["id"],
        model_revision=sha,
        playbook_revision=ws.playbook.playbook_revision,
    )
    panels_row = revisions.save(
        project_id,
        Stage.PANELS,
        revision_to_row(
            request_id="it-sizing-panels",
            payload=ws.panels,
            schema_version=1,
            source_refs=refs,
            validation=ValidationReport(
                valid=True, validated_payload_hash=canonical_hash(ws.panels)
            ),
            diff=RevisionDiff(base_version=None, changes=[]),
            created_by="agent",
        ),
        None,
    )["row"]
    panels_ref = RevisionRef(
        stage="panels",
        plan_id=str(panels_row["plan_id"]),
        version=int(panels_row["version"]),
        payload_hash=panels_row["payload_hash"],
    )
    routing_ref = RevisionRef(
        stage="routing", plan_id=str(uuid.uuid4()), version=1, payload_hash="2" * 64
    )
    return SizingDraftService(
        project_id,
        workspace=ws,
        revisions=revisions,
        source_refs=refs.model_copy(update={"upstream": [panels_ref, routing_ref]}),
        panels_ref=panels_ref,
        routing_ref=routing_ref,
        render_sld=PanelSldRenderer(cloud_client, project_id, revisions, stage="sizing"),
    )


def test_run_save_final_sld_and_engineer_catalog_edit(service, cloud_client):
    project_id = service.project_id
    run = service.sizing_run()
    assert run.status == "ok", run.issues
    row = service.latest()
    assert row is not None and row["stage"] == "sizing" and row["version"] == 1
    assert row["created_by"] == "system" and row["schema_version"] == 1
    assert row["source_refs"]["routing_graph_revision"] == "b" * 64
    plan_id = str(row["plan_id"])

    # AC1: SLD hoàn chỉnh lên Storage, artifact sld_final, cùng byte với renderer
    arts = ArtifactStore(cloud_client).list(project_id, stage="sizing", kind="sld_final")
    assert len(arts) == 2 and {r["status"] for r in arts} == {"ready"}
    payload = service.payload_of(row)
    assert payload is not None
    # catalog test "Cần xác minh" → validation có PLAYBOOK_UNVERIFIED → SLD in chú thích
    expected = render_final_sld(service.ws.panels, payload, unverified=True)[1]
    svg = cloud_client.storage.from_(ARTIFACT_BUCKET).download(
        sld_object_path(project_id, plan_id, 1, "P1", "sizing")
    )
    assert svg == expected.svg.encode("utf-8")
    assert "Ik max" in expected.svg and "ΔU cộng dồn (%)" in expected.svg

    # chạy lại cùng đầu vào → không thêm version, không thêm artifact
    assert service.sizing_run().status == "ok"
    assert service.latest()["version"] == 1  # type: ignore[index]
    assert len(ArtifactStore(cloud_client).list(project_id, stage="sizing")) == 2

    # AC2: kỹ sư chọn tay cáp → khóa trường, kiểm tra lại, revision + SLD mới
    op = {
        "op": "set",
        "entity_type": "line",
        "entity_id": "C3",
        "path": "cable.catalog_id",
        "value": "CU-PVC-1C-6",
        "reason": "Kỹ sư chọn cáp 6 mm²",
    }
    output, _notes = service.modify(1, [op], "engineer")
    assert output.version == 2 and output.validation.valid, output.validation.issues
    current = service.payload_of(service.latest())
    c3 = next(x for x in current.lines if x.owner_id == "C3")  # type: ignore[union-attr]
    assert c3.cable.catalog_id == "CU-PVC-1C-6" and c3.meta.locked_fields == ["cable.catalog_id"]
    v2 = [
        r
        for r in ArtifactStore(cloud_client).list(project_id, stage="sizing", kind="sld_final")
        if r["version"] == 2
    ]
    assert len(v2) == 2

    # Edge: Agent không ghi đè trường kỹ sư khóa; sai version → VERSION_CONFLICT
    with pytest.raises(LockConflict):
        service.modify(2, [{**op, "value": "CU-PVC-1C-2_5"}], "agent")
    with pytest.raises(VersionConflict):
        service.modify(1, [op], "engineer")
