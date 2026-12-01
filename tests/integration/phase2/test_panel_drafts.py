"""F015 — draft Phase 2 trên ``design_revisions`` của Supabase project test (marker cloud).

RPC ``design_save_revision`` thật (stage ``panels``, ``schema_version=3``), hình học tầng đọc từ
``Ifc4_SampleHouse.ifc``: vị trí tủ lấy từ ``panel_suggest_location`` rồi được ``panel_validate`` kiểm
lại với working model. Ngữ cảnh thiết kế/playbook dựng giả lập (giá trị chỉ dùng trong test).
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pytest

from contracts.common import Dimensions, ErrorCode, Point3, SourceRefs
from contracts.panels import PanelPlanPayload
from database.errors import StoreConflict, VersionConflict
from database.project_store import ProjectStore, create_file_record
from database.revision_store import RevisionStore
from ifc_engine.reader import BuildingReader
from tests.unit.engines.panel_context import circuit, feeder, panel
from tests.unit.tools.test_panel_drafts import context as unit_context
from tools.phase2.panel_drafts import PanelDraftService
from tools.phase2.panel_location import PanelLocationTools, storey_geometry

pytestmark = pytest.mark.cloud

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
ENVELOPE = Dimensions(width_m=0.4, height_m=0.5, depth_m=0.08)


@pytest.fixture
def setup(cloud_client, cloud_project):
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
    reader = BuildingReader(FIXTURE, sha)
    storey = next(s for s in reader.storeys() if reader.spaces(s.storey_id))
    service = PanelDraftService(
        project_id,
        context=context,
        revisions=RevisionStore(cloud_client),
        storey_geometry=lambda storey_id: storey_geometry(reader, storey_id),
    )
    return service, reader, storey


def plan(service: PanelDraftService, reader: BuildingReader, storey) -> dict:
    """Tủ P/Q/R (3 pha) đặt trên tầng có phòng của IFC mẫu, vị trí từ panel_suggest_location."""
    tools = PanelLocationTools(service.context, reader)
    found = tools.panel_suggest_location(
        "P",
        "main",
        storey.storey_id,
        Point3(x=0.0, y=0.0, z=storey.elevation_m),
        ENVELOPE,
        mounting="surface",
        max_candidates=3,
    )
    assert found.data is not None and len(found.data.candidates) == 3, found.issues
    panels = []
    for (panel_id, role), candidate in zip(
        [("P", "main"), ("Q", "storey"), ("R", "storey")], found.data.candidates, strict=True
    ):
        panels.append(
            panel(panel_id, role=role, phases=3, storey=storey.storey_id).model_copy(
                update={"location": candidate.location, "envelope_m": ENVELOPE}
            )
        )
    circuits = [
        circuit(1, "P", device_ids=("dev-001",)),
        circuit(2, "P", group="Chiếu sáng", kind="lighting", device_ids=("dev-002", "dev-005")),
        circuit(1, "Q", device_ids=("dev-003",)),
        circuit(2, "Q", device_ids=("dev-006",)),
        circuit(3, "Q", group="Bơm nước", kind="dedicated", device_ids=("dev-004",)),
        circuit(1, "R", device_ids=("dev-007",)),
        circuit(2, "R", device_ids=("dev-008",)),
    ]
    payload = PanelPlanPayload(
        context_id=service.context.context_id,
        topology_mode="per_storey",
        supply_profile_id=service.context.supply.supply_profile_id,
        panels=panels,
        feeders=[feeder("P", phases=3), feeder("Q", "P", phases=3), feeder("R", "P", phases=3)],
        circuits=[c.model_copy(update={"ib_a": None}) for c in circuits],
        rcd_groups=[],
        phase_loads=[],
    )
    return payload.model_dump(mode="json")


def test_panel_drafts_on_design_revisions(setup, cloud_client):
    service, reader, storey = setup
    data = plan(service, reader, storey)

    # panel_validate: vị trí gợi ý hợp lệ với working model; chưa nhóm RCD → rcd_required
    report = service.panel_validate(data).data
    assert report is not None
    codes = {i.code for i in report.issues}
    assert ErrorCode.PANEL_LOCATION_INVALID.value not in codes
    assert ErrorCode.GEOMETRY_MISSING.value not in codes
    assert {i.data.get("check") for i in report.issues} >= {"rcd_required"}

    first = service.panel_save_draft(data, "s1").data
    assert first is not None and first.version == 1
    again = service.panel_save_draft(data, "s1").data
    assert again is not None and again.version == 1  # idempotent theo request_id

    # Kỹ sư khóa pha c-Q-01 → v2; Agent chuyển dev-006 vào c-Q-01 → v3
    service.modify(
        1,
        [
            {
                "op": "set",
                "entity_type": "circuit",
                "entity_id": "c-Q-01",
                "path": "phases",
                "value": ["L3"],
                "reason": "kỹ sư chọn pha",
            }
        ],
        "engineer",
    )
    moved = service.panel_modify_draft(
        2,
        [
            {
                "op": "move_to",
                "entity_type": "device",
                "entity_id": "dev-006",
                "path": "circuit_id",
                "value": "c-Q-01",
                "reason": "gom ổ cắm",
            }
        ],
    ).data
    assert moved is not None and moved.version == 3
    draft = service.payload_of(service.latest())
    assert draft is not None
    circuits = {c.circuit_id: c for c in draft.circuits}
    assert circuits["c-Q-01"].device_ids == ["dev-003", "dev-006"]
    assert circuits["c-Q-01"].p_installed_w == 2000.0
    assert circuits["c-Q-01"].phases == ["L3"]
    assert circuits["c-R-01"].meta.updated_in_version == 1  # tủ R không bị tính lại
    assert {g.panel_id for g in draft.rcd_groups} == {"Q"}

    # Agent sửa trường khóa → LOCK_CONFLICT, không tạo version
    with pytest.raises(StoreConflict) as locked:
        service.panel_modify_draft(
            3,
            [
                {
                    "op": "set",
                    "entity_type": "circuit",
                    "entity_id": "c-Q-01",
                    "path": "phases",
                    "value": ["L1"],
                    "reason": "agent đổi pha",
                }
            ],
        )
    assert locked.value.code == ErrorCode.LOCK_CONFLICT
    with pytest.raises(VersionConflict):
        service.panel_modify_draft(
            2, [{"op": "remove", "entity_type": "circuit", "entity_id": "c-R-02", "reason": "x"}]
        )

    page = service.panel_get_draft(section="panels").data
    assert page is not None and page.version == 3 and len(page.items) == 3

    rows = (
        cloud_client.table("design_revisions")
        .select("version,review_status,created_by,schema_version,stage")
        .eq("project_id", service.project_id)
        .order("version")
        .execute()
        .data
    )
    assert [(r["version"], r["review_status"], r["created_by"]) for r in rows] == [
        (1, "superseded", "agent"),
        (2, "superseded", "engineer"),
        (3, "pending_review", "agent"),
    ]
    assert {r["schema_version"] for r in rows} == {3} and {r["stage"] for r in rows} == {"panels"}
    state = (
        cloud_client.table("stage_states")
        .select("draft_version")
        .eq("project_id", service.project_id)
        .eq("stage", "panels")
        .execute()
        .data
    )
    assert state == [{"draft_version": 3}]
