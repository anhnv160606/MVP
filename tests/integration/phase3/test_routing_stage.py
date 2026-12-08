"""F023 — draft stage ``routing`` trên ``design_revisions`` của Supabase project test (marker cloud).

RPC ``design_save_revision`` thật (stage ``routing``, ``schema_version=1``); tuyến đi trên ``ctr.ifc`` với
playbook của project test (cảnh dựng như test F022: tủ ở BẾP + ĂN, thiết bị đặt trong ngữ cảnh
test). Kiểm: lưu idempotent, ``routing_validate`` bắt route đứt, sửa ``via_points`` tính lại đường,
khóa trường của kỹ sư và xung đột version.
"""

from __future__ import annotations

import copy
import uuid

import pytest

from contracts.common import ErrorCode, SourceRefs
from database.errors import VersionConflict
from database.project_store import ProjectStore, create_file_record
from database.revision_store import RevisionStore
from tests.integration.phase3.test_route_circuits import scene  # noqa: F401
from tests.integration.phase3.test_route_feeders import CTR, ctr, snapshot  # noqa: F401
from tests.integration.phase3.test_route_feeders import scene as feeder_scene  # noqa: F401
from tools.phase1.placement_drafts import LockConflict
from tools.phase3.routing_drafts import RoutingDraftService
from tools.phase3.routing_tools import RoutingTools

pytestmark = pytest.mark.cloud


@pytest.fixture
def service(cloud_client, cloud_project, ctr, snapshot, scene):  # noqa: F811
    project_id = cloud_project["id"]
    file_row = create_file_record(
        cloud_client,
        {
            "project_id": project_id,
            "file_kind": "architecture",
            "original_name": CTR.name,
            "object_path": f"{project_id}/architecture/{uuid.uuid4().hex}.ifc",
            "size_bytes": CTR.stat().st_size,
            "sha256": ctr.model_revision,
            "ifc_schema": "IFC4",
        },
    )
    ProjectStore(cloud_client).create_state(
        project_id, architecture_file_id=file_row["id"], model_revision=ctr.model_revision
    )
    panels, devices, circuits = scene
    circuits = [c for c in circuits if c.circuit_id != "c-tank"]  # c-tank: NO_ROUTE (F022)
    tools = RoutingTools(ctr, snapshot, devices=devices, panels=panels, circuits=circuits)
    refs = SourceRefs(
        project_id=project_id,
        architecture_file_id=file_row["id"],
        model_revision=ctr.model_revision,
        playbook_revision=snapshot.playbook_revision,
    )
    return RoutingDraftService(
        project_id, tools=tools, revisions=RevisionStore(cloud_client), source_refs=refs
    )


def payload_of(service: RoutingDraftService) -> dict:
    routed = service.tools.routing_route_circuits()
    assert routed.status == "ok", [i.message for i in routed.issues]
    return {
        "risers": [],
        "routes": [r.model_dump(mode="json") for r in routed.data.routes],
        "containments": [c.model_dump(mode="json") for c in routed.data.containments],
    }


def test_save_validate_and_modify_via_points(service):
    payload = payload_of(service)

    # AC1: route không liên tục bị bắt lỗi
    bad = copy.deepcopy(payload)
    longest = max(bad["routes"], key=lambda r: len(r["segments"]))
    longest["segments"][2]["end"]["z"] += 0.2
    report = service.routing_validate(bad).data
    assert not report.valid
    found = [i for i in report.issues if i.data.get("check") == "discontinuous"]
    assert found and found[0].entity_id == longest["route_id"]

    saved = service.routing_save_draft(payload, "it-routing-1").data
    assert saved.version == 1 and saved.validation.valid, saved.validation.issues
    again = service.routing_save_draft(payload, "it-routing-1").data
    assert (again.version, again.payload_hash) == (1, saved.payload_hash)  # idempotent
    row = service.latest()
    assert row["stage"] == "routing" and row["schema_version"] == 1
    assert row["source_refs"]["routing_graph_revision"] == row["payload"]["routing_graph_revision"]

    # AC2: kỹ sư đặt via_points → tính lại đường đi qua điểm đó, trường bị khóa
    routes = row["payload"]["routes"]
    target = next(r for r in routes if r["owner_id"] == "c-far-0")
    own = {tuple(s["end"].values()) for s in target["segments"]}
    via = next(
        s["end"]
        for r in routes
        if r["owner_id"] == "c-light"
        for s in r["segments"]
        if s["zone"] == "ceiling" and tuple(s["end"].values()) not in own
    )
    op = {
        "op": "set",
        "entity_type": "route",
        "entity_id": target["route_id"],
        "path": "via_points",
        "value": [via],
        "reason": "Đi theo hành lang",
    }
    output, _notes = service.modify(1, [op], "engineer")
    assert output.version == 2 and output.validation.valid, output.validation.issues
    current = service.latest()["payload"]
    after = next(r for r in current["routes"] if r["route_id"] == target["route_id"])
    assert after["via_points"] == [via]
    assert after["meta"]["locked_fields"] == ["via_points"]
    assert after["segments"] != target["segments"]
    assert any(tuple(s["end"].values()) == tuple(via.values()) for s in after["segments"]) or any(
        all(
            min(s["start"][k], s["end"][k]) - 1e-3
            <= via[k]
            <= max(s["start"][k], s["end"][k]) + 1e-3
            for k in "xyz"
        )
        for s in after["segments"]
    )
    # ống/máng gom lại vẫn chứa đúng route đi qua (validation hợp lệ ở trên)
    assert ("route", target["route_id"]) in {
        (c.entity_type, c.entity_id) for c in output.diff.changes
    }

    # Edge: Agent không sửa được trường kỹ sư đã khóa; sai expected_version → VERSION_CONFLICT
    with pytest.raises(LockConflict):
        service.modify(2, [{**op, "value": []}], "agent")
    with pytest.raises(VersionConflict):
        service.modify(1, [op], "engineer")
    # Agent lưu lại toàn bộ payload cũ (bỏ via) → LOCK_CONFLICT
    with pytest.raises(LockConflict) as error:
        service.routing_save_draft(payload, "it-routing-2")
    assert error.value.code == ErrorCode.LOCK_CONFLICT
