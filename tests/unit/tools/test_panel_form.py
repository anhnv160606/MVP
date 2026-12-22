"""M11 — form thêm/sửa/xóa tủ, mạch, nhóm RCD (``tools/phase2/panel_form.py``) trên store giả lập.

Nhà mẫu của ``test_panel_drafts``: tủ tổng P (T1) cấp Q (T2) và R (T3). Giá trị playbook chỉ dùng trong test.
"""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from engines.location.panel_location import StoreyGeometry
from tests.unit.engines.panel_context import T1, T2, T3
from tests.unit.engines.plan_fixture import house
from tests.unit.engines.test_panel_location import geometry
from tests.unit.tools.test_panel_drafts import FakeRevisions, by_id, context, current, payload
from tests.unit.workflow.test_panels_run import make_service, place, run_engine
from tools.phase2.panel_drafts import LockConflict, PanelDraftService
from tools.phase2.panel_form import PanelForms, face_point
from workflow.draft_history import draft_history


def storey_geometry(storey_id: str) -> StoreyGeometry:
    """Cùng mặt bằng hai phòng cho mọi tầng."""
    base = geometry()
    return StoreyGeometry(
        spaces=[s.model_copy(update={"storey_id": storey_id}) for s in base.spaces],
        geometries=base.geometries,
        openings=base.openings,
    )


@pytest.fixture
def service():
    svc = PanelDraftService(
        "proj-1", context=context(), revisions=FakeRevisions(), storey_geometry=storey_geometry
    )
    svc.panel_save_draft(payload(svc.context), request_id="r1")
    return svc


def version(svc) -> int:
    return int(svc.latest()["version"])


def save(svc, op, entity_type, entity_id=None, value=None):
    raw = {"op": op, "entity_type": entity_type, "entity_id": entity_id, "reason": "kỹ sư"}
    if op == "set":
        raw["path"] = "form"
    raw["value"] = value
    ops = PanelForms(svc).operations([raw])
    output, _ = svc.modify(version(svc), ops, "engineer")
    return output


def codes(output, entity_id=None):
    return {i.code for i in output.validation.issues if entity_id in (None, i.entity_id)}


# --- mạch ---------------------------------------------------------------------------------------


def test_circuit_form_lists_only_matching_devices_and_where_they_are(service):
    form = PanelForms(service).form("circuit", "c-Q-01", {})
    fields = {f.key: f for f in form.fields}
    assert form.values["device_ids"] == ["dev-003"] and form.draft_version == 1
    labels = {o.value: o.label for o in fields["device_ids"].options}
    assert "dev-004" not in labels  # nhóm Bơm nước không đi chung mạch ổ cắm
    assert "đang ở TĐ-Q · C2" in labels["dev-006"]
    assert [o.value for o in fields["phases"].options] == ["L1,L2,L3", "L1", "L2", "L3"]
    # đổi nhóm mạch → danh sách theo nhóm mới, thiết bị đang có trong mạch vẫn hiện
    pump = PanelForms(service).form("circuit", "c-Q-01", {"circuit_group": "Bơm nước"})
    values = {o.value for f in pump.fields if f.key == "device_ids" for o in f.options}
    assert values == {"dev-003", "dev-004"}


def test_add_circuit_moves_devices_and_locks_what_the_engineer_chose(service):
    output = save(
        service,
        "add",
        "circuit",
        value={"panel_id": "Q", "circuit_group": "Ổ cắm", "device_ids": ["dev-006"]},
    )
    plan = current(service)
    new = next(c for c in plan.circuits if c.circuit_id not in by_id_of_v1(service))
    assert (new.panel_id, new.number, new.kind) == ("Q", 4, "socket")
    assert new.device_ids == ["dev-006"] and new.p_installed_w == 1000.0 and new.ib_a
    assert new.meta.origin == "engineer"
    assert {"panel_id", "circuit_group", "device_ids", "name"} <= set(new.meta.locked_fields)
    assert "phases" not in new.meta.locked_fields  # để trống → engine cân pha
    assert by_id(plan)["c-Q-02"].device_ids == []
    assert plan.unassigned_device_ids == []
    assert ErrorCode.LOCK_CONFLICT.value not in codes(output)


def by_id_of_v1(svc) -> set[str]:
    return {c["circuit_id"] for c in svc.revisions.rows[0]["payload"]["circuits"]}


def test_edit_circuit_twice_does_not_conflict_with_own_lock(service):
    save(service, "set", "circuit", "c-Q-01", {"name": "Bếp", "phases": "L3"})
    output = save(service, "set", "circuit", "c-Q-01", {"name": "Bếp chính", "phases": "L2"})
    edited = by_id(current(service))["c-Q-01"]
    assert (edited.name, edited.phases) == ("Bếp chính", ["L2"])
    assert edited.meta.locked_fields == ["name", "phases"]
    assert ErrorCode.LOCK_CONFLICT.value not in codes(output)
    # AI vẫn không ghi đè được
    op = {"op": "set", "entity_type": "circuit", "entity_id": "c-Q-01", "path": "name"}
    with pytest.raises(LockConflict):
        service.modify(version(service), [{**op, "value": "x", "reason": "x"}], "agent")


def test_unchecking_a_device_leaves_it_unassigned(service):
    output = save(service, "set", "circuit", "c-P-02", {"device_ids": ["dev-005"]})
    assert current(service).unassigned_device_ids == ["dev-002"]
    assert ErrorCode.DEVICE_UNASSIGNED.value in codes(output, "dev-002")


def test_remove_circuit_reports_unassigned_devices(service):
    save(service, "set", "circuit", "c-R-02", {"name": "Đã khóa"})
    output = save(service, "remove", "circuit", "c-R-02")
    assert "c-R-02" not in by_id(current(service))
    assert current(service).unassigned_device_ids == ["dev-008"]
    assert ErrorCode.DEVICE_UNASSIGNED.value in codes(output, "dev-008")
    assert ErrorCode.LOCK_CONFLICT.value not in codes(output)  # kỹ sư xóa mạch chính mình đã khóa
    assert not output.validation.valid


def test_circuit_moves_to_another_panel_with_next_free_number(service):
    form = PanelForms(service).form("circuit", "c-Q-02", {"panel_id": "R"})
    assert form.values["number"] == 3
    save(service, "set", "circuit", "c-Q-02", {"panel_id": "R"})
    moved = by_id(current(service))["c-Q-02"]
    assert (moved.panel_id, moved.number) == ("R", 3)


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"number": 2}, "Số 2 đã dùng"),
        ({"number": 1.5}, "số nguyên"),
        ({"name": " "}, "không được để trống"),
        ({"device_ids": ["dev-004"]}, "không hợp lệ"),
        ({"circuit_group": "Dự phòng"}, "dự phòng"),
        ({"ib_a": 1}, "không sửa được"),
    ],
)
def test_invalid_circuit_values_are_rejected_without_saving(service, value, message):
    with pytest.raises(ValueError, match=message):
        save(service, "set", "circuit", "c-Q-01", value)
    assert version(service) == 1


# --- tủ -----------------------------------------------------------------------------------------


def test_add_panel_snaps_to_wall_and_creates_its_feeder(service):
    given = {"storey_id": T2, "x_m": 2.0, "y_m": 0.2, "name": "TĐ-Bếp"}
    form = PanelForms(service).form("panel", None, given)
    assert form.values["y_m"] == 0.0  # bắt vào mặt tường phía nam
    output = save(service, "add", "panel", value=given)
    plan = current(service)
    panel = next(p for p in plan.panels if p.name == "TĐ-Bếp")
    assert panel.location is not None and panel.storey_id == T2 and panel.role == "storey"
    assert {"location", "name", "storey_id"} <= set(panel.meta.locked_fields)
    feeder = next(f for f in plan.feeders if f.downstream_panel_id == panel.panel_id)
    assert (feeder.upstream_panel_id, feeder.name) == ("P", "TĐ-P → TĐ-Bếp")
    checks = {i.data.get("check") for i in output.validation.issues}
    assert not checks & {"panel_feed_count", "panel_disconnected"}


def test_changing_only_the_mounting_keeps_the_wall(service):
    """Tủ âm có tâm nằm trong tường: mở lại form không được nhảy sang mặt tường phòng bên."""
    save(service, "set", "panel", "Q", {"x_m": 3.9, "y_m": 1.5})
    before = next(p for p in current(service).panels if p.panel_id == "Q")
    form = PanelForms(service).form("panel", "Q", {})
    assert (form.values["x_m"], form.values["y_m"]) == face_point(before)
    save(service, "set", "panel", "Q", {"mounting": "surface"})
    after = next(p for p in current(service).panels if p.panel_id == "Q")
    assert after.location.mounting == "surface"
    assert (after.location.host_id, after.location.space_id) == (
        before.location.host_id,
        before.location.space_id,
    )
    assert face_point(after) == face_point(before)


def test_panel_form_reports_point_without_wall(service):
    form = PanelForms(service).form("panel", None, {"storey_id": T2, "x_m": 2.0, "y_m": 1.5})
    assert any("tường" in n for n in form.notes)
    with pytest.raises(ValueError):
        save(service, "add", "panel", value={"storey_id": T2, "x_m": 2.0, "y_m": 1.5})


def test_remove_panel_moves_circuits_and_children_to_its_source(service):
    save(service, "set", "panel", "R", {"upstream_panel_id": "Q"})
    save(service, "set", "circuit", "c-Q-01", {"name": "Đã khóa"})
    output = save(service, "remove", "panel", "Q")
    plan = current(service)
    assert {p.panel_id for p in plan.panels} == {"P", "R"}
    moved = [c for c in plan.circuits if c.circuit_id.startswith("c-Q")]
    assert [c.panel_id for c in moved] == ["P", "P", "P"]
    numbers = [c.number for c in plan.circuits if c.panel_id == "P"]
    assert len(numbers) == len(set(numbers))
    assert {f.downstream_panel_id: f.upstream_panel_id for f in plan.feeders} == {
        "P": None,
        "R": "P",
    }
    assert plan.unassigned_device_ids == []
    assert ErrorCode.LOCK_CONFLICT.value not in codes(output)
    assert all(g.panel_id != "Q" for g in plan.rcd_groups)


def test_main_panel_cannot_be_removed_and_agent_cannot_remove_locked_circuits(service):
    with pytest.raises(ValueError, match="tủ tổng"):
        save(service, "remove", "panel", "P")
    save(service, "set", "circuit", "c-Q-02", {"panel_id": "R"})
    save(service, "set", "circuit", "c-Q-02", {"panel_id": "Q"})
    op = {"op": "remove", "entity_type": "panel", "entity_id": "Q", "reason": "gộp"}
    with pytest.raises(LockConflict):
        service.modify(version(service), [op], "agent")


def test_panel_source_cannot_be_its_own_child(service):
    save(service, "set", "panel", "R", {"upstream_panel_id": "Q"})
    form = PanelForms(service).form("panel", "Q", {})
    sources = next(f for f in form.fields if f.key == "upstream_panel_id")
    assert [o.value for o in sources.options] == ["P"]


def test_single_phase_panel_moves_its_circuits_to_that_phase(service):
    save(service, "set", "panel", "R", {"phases": "L2"})
    plan = current(service)
    assert next(p for p in plan.panels if p.panel_id == "R").phases == ["L2"]
    assert next(f for f in plan.feeders if f.downstream_panel_id == "R").phases == ["L2"]
    assert {tuple(c.phases) for c in plan.circuits if c.panel_id == "R"} == {("L2",)}


def test_main_panel_form_has_no_position_fields(service):
    form = PanelForms(service).form("panel", "P", {})
    assert [f.key for f in form.fields] == ["name", "served_storey_ids"]
    assert {o.value for o in form.fields[1].options} == {T1, T2, T3}


def test_rcd_group_edit_locks_fields(service):
    save(service, "set", "circuit", "c-Q-01", {"name": "Bếp"})  # tủ Q gom nhóm RCD
    group = current(service).rcd_groups[0]
    save(service, "set", "rcd_group", group.rcd_group_id, {"implementation": "per_circuit_rcbo"})
    after = {g.rcd_group_id: g for g in current(service).rcd_groups}[group.rcd_group_id]
    assert after.implementation == "per_circuit_rcbo"
    assert after.meta.locked_fields == ["implementation"]


# --- hoàn tác, chạy lại ---------------------------------------------------------------------------


def test_every_form_action_is_one_undo_step(service):
    save(service, "add", "panel", value={"storey_id": T2, "x_m": 2.0, "y_m": 0.1, "name": "A"})
    save(service, "set", "circuit", "c-Q-01", {"name": "Bếp"})
    save(service, "remove", "panel", "R")
    history = draft_history(service.revisions.rows)
    assert (history.undo_count, history.undo_version) == (3, 3)


def test_rerun_keeps_panel_and_circuit_added_by_form():
    svc = make_service(house({T1: 10, T2: 9}))
    place(svc, 5.0)
    run_engine(svc)
    save(svc, "add", "panel", value={"storey_id": T1, "x_m": 2.0, "y_m": 0.1, "name": "TĐ-Bếp"})
    added = next(p for p in current(svc).panels if p.name == "TĐ-Bếp")
    moved = next(c for c in current(svc).circuits if c.device_ids)
    value = {
        "panel_id": added.panel_id,
        "circuit_group": moved.circuit_group,
        "device_ids": moved.device_ids[:1],
    }
    save(svc, "add", "circuit", value=value)
    run_engine(svc, "panels:run:2")
    plan = current(svc)
    kept = next(p for p in plan.panels if p.panel_id == added.panel_id)
    assert (kept.name, kept.location) == (added.name, added.location)
    circuit = next(c for c in plan.circuits if c.panel_id == added.panel_id and c.device_ids)
    assert circuit.device_ids == moved.device_ids[:1] and circuit.meta.origin == "engineer"
    assert plan.unassigned_device_ids == []
