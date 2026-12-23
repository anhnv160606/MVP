"""F010 — ``PlacementService`` (placement_validate/save/get/modify) trên IFC mẫu, fake Supabase."""

from __future__ import annotations

from pathlib import Path

import pytest

from contracts.common import ErrorCode, SourceRefs, Stage
from contracts.questionnaire import LoadRequirement
from database.errors import StoreConflict, VersionConflict
from database.playbook_store import PlaybookRepository, build_snapshot
from database.revision_store import RevisionStore
from ifc_engine.reader import BuildingReader
from tests.support.playbook_fixture import fake_playbook_client, playbook_tables
from tools.phase1.placement_drafts import LockConflict, PlacementService, device_id_for
from tools.registry import ToolRegistry

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
HALL = "3w0zWKm7n8SB1qbfwUzt0G"
PARTITION = "3cUkl32yn9qRSPvBJVyWXt"
CEILING = "3cUkl32yn9qRSPvBJVyWgM"
MODEL = "m" * 64


@pytest.fixture(scope="module")
def reader():
    return BuildingReader(FIXTURE, MODEL)


def make_service(reader, client=None, snapshot=None, requirements=(), **extra):
    client = client or fake_playbook_client()
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    snapshot = snapshot or PlaybookRepository(client).snapshot(project_id)
    refs = SourceRefs(
        project_id=project_id,
        architecture_file_id="f",
        model_revision=MODEL,
        questionnaire_revision=1,
        playbook_revision=snapshot.playbook_revision,
    )
    return PlacementService(
        project_id,
        reader=reader,
        snapshot=snapshot,
        revisions=RevisionStore(client),
        source_refs=refs,
        requirements=list(requirements),
        **extra,
    )


def outlet(pid="o1", y=-0.8, z=0.4, **extra):
    return {
        "proposed_id": pid,
        "device_type": "outlet",
        "space_id": HALL,
        "host_id": PARTITION,
        "position": {"x": 1.6677, "y": y, "z": z},
        **extra,
    }


def light(pid="l1"):
    return {
        "proposed_id": pid,
        "device_type": "light",
        "space_id": HALL,
        "host_id": CEILING,
        "position": {"x": 3.9, "y": -0.1, "z": 2.2},
    }


def test_validate_uses_mounting_rule_per_device_type(reader):
    service = make_service(reader)
    ok = service.placement_validate([outlet(), light()]).data
    assert ok.valid, ok.issues
    assert "placement.mounting_height" in ok.checked_rules
    wrong = service.placement_validate([outlet(z=1.25)]).data  # cao độ công tắc cho ổ cắm
    assert not wrong.valid
    assert [i.data["check"] for i in wrong.issues if i.code == ErrorCode.PLACEMENT_INVALID] == [
        "mounting_height"
    ]


def test_validate_missing_room_rule_reports_playbook_missing_data(reader):
    tables = playbook_tables()
    tables["quy_tac_cao_do_lap_dat"] = []
    service = make_service(reader, snapshot=build_snapshot(tables))
    report = service.placement_validate([outlet()]).data
    assert not report.valid
    assert ErrorCode.PLAYBOOK_MISSING_DATA in {i.code for i in report.issues}


def test_save_draft_writes_design_revision(reader):
    service = make_service(reader)
    saved = service.placement_save_draft([outlet(), light()], "r1").data
    assert saved.version == 1 and saved.validation.valid
    row = service.latest()
    assert row["schema_version"] == 2 and row["created_by"] == "agent"
    assert row["source_refs"]["playbook_revision"] == service.snapshot.playbook_revision
    devices = {d["proposed_id"]: d for d in row["payload"]["devices"]}
    assert devices["o1"]["device_id"] == device_id_for(service.project_id, "o1")
    assert devices["o1"]["ifc_class"] == "IfcOutlet"
    assert devices["o1"]["mounting_height_m"] == pytest.approx(0.4)
    assert {c.change for c in saved.diff.changes} == {"added"}
    again = service.placement_save_draft([outlet(), light()], "r1").data  # cùng request_id
    assert again.version == 1


def test_save_draft_missing_device_is_removal_with_diff(reader):
    service = make_service(reader)
    service.placement_save_draft([outlet(), light()], "r1")
    second = service.placement_save_draft([outlet(y=-0.7)], "r2").data
    assert second.version == 2
    changes = {(c.entity_id, c.change): c for c in second.diff.changes}
    assert (device_id_for(service.project_id, "l1"), "removed") in changes
    moved = changes[(device_id_for(service.project_id, "o1"), "modified")]
    assert moved.fields == ["position_m"]
    assert [d["proposed_id"] for d in service.latest()["payload"]["devices"]] == ["o1"]


def test_agent_modify_locked_field_conflicts(reader):
    service = make_service(reader)
    service.placement_save_draft([outlet(), light()], "r1")
    device = device_id_for(service.project_id, "o1")
    op = {
        "op": "set",
        "entity_type": "device",
        "entity_id": device,
        "path": "position_m",
        "value": {"x": 1.6677, "y": -0.9, "z": 0.4},
        "reason": "kỹ sư dời ổ cắm",
    }
    edited = service.modify(1, [op], "engineer")
    assert edited.version == 2
    row = next(d for d in service.latest()["payload"]["devices"] if d["device_id"] == device)
    assert row["meta"]["locked_fields"] == ["position_m"] and row["meta"]["origin"] == "engineer"
    # Agent sửa trường khóa qua modify → LOCK_CONFLICT, không ghi.
    with pytest.raises(LockConflict) as error:
        service.modify(2, [{**op, "value": {"x": 1.6677, "y": -0.5, "z": 0.4}}], "agent")
    assert error.value.code == ErrorCode.LOCK_CONFLICT
    # Agent lưu lại toàn bộ phương án với vị trí cũ → LOCK_CONFLICT; xóa thiết bị khóa → LOCK_CONFLICT.
    with pytest.raises(LockConflict):
        service.placement_save_draft([outlet(), light()], "r3")
    with pytest.raises(LockConflict):
        service.placement_save_draft([light()], "r4")
    assert service.latest()["version"] == 2
    # Giữ nguyên giá trị khóa thì lưu được.
    kept = service.placement_save_draft([outlet(y=-0.9), light()], "r5").data
    assert kept.version == 3
    # Qua ToolRegistry: lỗi giữ mã LOCK_CONFLICT.
    registry = ToolRegistry()
    for tool in service.tools():
        registry.add(tool)
    result = registry.execute(
        "placement_modify_draft",
        {"expected_version": 3, "operations": [{**op, "value": {"x": 1.6677, "y": 0.0, "z": 0.4}}]},
    )
    assert result["status"] == "error" and result["issues"][0]["code"] == ErrorCode.LOCK_CONFLICT


def test_engineer_unlock_then_agent_may_edit(reader):
    service = make_service(reader)
    service.placement_save_draft([outlet()], "r1")
    device = device_id_for(service.project_id, "o1")
    base = {"entity_type": "device", "entity_id": device, "reason": "x"}
    service.modify(1, [{**base, "op": "lock", "path": "host_id"}], "engineer")
    with pytest.raises(StoreConflict):
        service.modify(2, [{**base, "op": "unlock", "path": "host_id"}], "agent")
    service.modify(2, [{**base, "op": "unlock", "path": "host_id"}], "engineer")
    assert service.modify(3, [{**base, "op": "remove"}], "agent").version == 4  # M25


def test_agent_and_engineer_locks_on_one_device_stay_apart(reader):
    """M25: kỹ sư khóa tên, AI sửa vị trí; mỗi bên chỉ chặn đúng phần của mình."""
    service = make_service(reader)
    service.placement_save_draft([outlet()], "r1")
    device = device_id_for(service.project_id, "o1")
    base = {"entity_type": "device", "entity_id": device, "reason": "x"}

    def current():
        return service.payload_of(service.latest()).devices[0]

    service.modify(1, [{**base, "op": "set", "path": "name", "value": "Ổ TV"}], "engineer")
    height = current().position_m.model_dump(mode="json")
    for version in (2, 3):  # AI sửa tiếp được chỗ chính mình đã khóa
        height = {**height, "x": height["x"] + 0.01}
        op = {**base, "op": "set", "path": "position_m", "value": height}
        service.modify(version, [op], "agent")
    meta = current().meta
    assert meta.locked_fields == ["name", "position_m"]
    assert meta.agent_locked_fields == ["position_m"] and meta.origin == "engineer"
    for op in (
        {"op": "set", "path": "name", "value": "AI"},
        {"op": "unlock", "path": "name"},
        {"op": "lock", "path": "host_id"},
        {"op": "remove"},
    ):
        with pytest.raises(StoreConflict):
            service.modify(4, [{**base, **op}], "agent")
    service.modify(4, [{**base, "op": "unlock", "path": "position_m"}], "agent")
    assert current().meta.locked_fields == ["name"] and not current().meta.agent_locked_fields


def test_modify_draft_stale_version_conflicts(reader):
    service = make_service(reader)
    service.placement_save_draft([outlet()], "r1")
    with pytest.raises(VersionConflict):
        service.modify(
            5,
            [{"op": "remove", "entity_type": "device", "entity_id": "x", "reason": "x"}],
            "engineer",
        )


def test_get_draft_and_preliminary_load(reader):
    requirement = LoadRequirement(
        requirement_id="REQ-1",
        space_id=HALL,
        load_class_id="TẢI-002",
        count=1,
        p_w=150,
        power_factor=0.9,
        phases=1,
        dedicated_circuit=None,
        hint=None,
    )
    service = make_service(reader, requirements=[requirement])
    service.placement_save_draft([outlet(requirement_id="REQ-1"), light()], "r1")
    draft = service.placement_get_draft(limit=1).data
    assert draft.summary["devices"] == 2 and len(draft.items) == 1
    load = service.calc_preliminary_load("room", HALL)
    # Đèn không có công suất (chưa có yêu cầu) → unknown; hệ số nhu cầu chưa có trong playbook.
    assert load.data.p_installed_w is None
    assert {m.field for m in load.missing_data} == {"p_w", "demand_factor"}
    outlet_row = next(
        i
        for i in draft.items + service.placement_get_draft(offset=1).data.items
        if i["device_type"] == "outlet"
    )
    assert outlet_row["p_w"] == 150 and outlet_row["load_class_id"] == "TẢI-002"
    assert service.latest()["stage"] == Stage.DEVICES
