"""F016 — SLD sơ bộ thành artifact trên Supabase project test (marker cloud).

``panel_save_draft`` (RPC ``design_save_revision`` thật) gọi ``PanelSldRenderer``: SVG lên bucket
``artifacts``, dòng ``project_files`` (``sld_svg``) và ``artifacts`` (``sld_preliminary``). Ngữ cảnh
thiết kế dựng giả lập (giá trị chỉ dùng trong test).
"""

from __future__ import annotations

import hashlib
import uuid

import pytest

from contracts.common import SourceRefs, Stage
from contracts.panels import PanelPlanPayload
from database.artifact_store import ArtifactStore
from database.project_store import ProjectStore, create_file_record
from database.revision_store import RevisionStore
from sld.renderer import render_preliminary_sld
from tests.unit.tools.test_panel_drafts import context as unit_context
from tests.unit.tools.test_panel_drafts import payload as unit_payload
from tools.phase2.panel_drafts import PanelDraftService
from tools.phase2.panel_sld import ARTIFACT_BUCKET, PanelSldRenderer, sld_object_path

pytestmark = pytest.mark.cloud


def test_save_draft_renders_sld_artifacts(cloud_client, cloud_project):
    project_id = cloud_project["id"]
    sha = hashlib.sha256(b"sld-fixture").hexdigest()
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
    base = unit_context()
    context = base.model_copy(
        update={
            "source_refs": SourceRefs(
                project_id=project_id,
                architecture_file_id=file_row["id"],
                model_revision=sha,
                playbook_revision=base.source_refs.playbook_revision,
            )
        }
    )
    revisions = RevisionStore(cloud_client)
    renderer = PanelSldRenderer(cloud_client, project_id, revisions)
    service = PanelDraftService(
        project_id, context=context, revisions=revisions, render_sld=renderer
    )

    saved = service.panel_save_draft(unit_payload(context), request_id="sld-1")
    assert saved.data is not None, saved.issues
    out = saved.data
    assert [a.status for a in out.artifacts] == ["ready"] * 4  # cây tủ + P, Q, R

    rows = ArtifactStore(cloud_client).list(project_id, stage="panels", kind="sld_preliminary")
    assert len(rows) == 4 and {r["status"] for r in rows} == {"ready"}
    assert {str(r["plan_id"]) for r in rows} == {out.plan_id} and {r["version"] for r in rows} == {
        1
    }

    stored = revisions.get(project_id, Stage.PANELS, out.version)
    assert stored is not None
    expected = render_preliminary_sld(PanelPlanPayload.model_validate(stored["payload"]))[0]
    tree = cloud_client.storage.from_(ARTIFACT_BUCKET).download(
        sld_object_path(project_id, out.plan_id, out.version, "tree")
    )
    assert tree == expected.svg.encode("utf-8")  # cùng payload → cùng byte

    # chạy lại: cùng artifact, không tạo dòng mới
    again = renderer(out.plan_id, out.version)
    assert [a.artifact_id for a in again] == [a.artifact_id for a in out.artifacts]
    assert len(ArtifactStore(cloud_client).list(project_id, kind="sld_preliminary")) == 4

    # artifact lỗi không làm mất revision
    failed = renderer(out.plan_id, out.version + 5)
    assert [a.status for a in failed] == ["failed"]
    assert revisions.get(project_id, Stage.PANELS, out.version) is not None
