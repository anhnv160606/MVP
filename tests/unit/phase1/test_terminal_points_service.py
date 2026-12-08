"""F039 — điểm chờ sinh khi lưu draft cho thiết bị Agent đặt (PlacementService, fake Supabase)."""

from __future__ import annotations

from contracts.common import ErrorCode
from tests.unit.phase1.test_placement_validate import (  # noqa: F401
    HALL,
    PARTITION,
    light,
    make_service,
    outlet,
    reader,
)
from tools.phase1.placement_drafts import device_id_for


def ac(pid="ac1", **extra):
    return {
        "proposed_id": pid,
        "device_type": "appliance",
        "space_id": HALL,
        "host_id": PARTITION,
        "position": {"x": 1.6677, "y": -0.5, "z": 2.2},
        "terminal_class_id": "ĐIỂM-006",
        **extra,
    }


def by_proposed(service):
    return {d["proposed_id"]: d for d in service.latest()["payload"]["devices"]}


def test_agent_appliance_gets_one_terminal_point(reader):  # noqa: F811
    service = make_service(reader)
    saved = service.placement_save_draft([outlet(), light(), ac()], "r1").data
    devices = by_proposed(service)
    ac_id = device_id_for(service.project_id, "ac1")
    point = devices[f"tp-{ac_id}"]
    assert point["device_type"] == "junction_box" and point["ifc_class"] == "IfcJunctionBox"
    assert point["properties"]["terminal_point"] == {"serves": ac_id, "source": "agent"}
    assert point["host_id"] == PARTITION and point["requires_supply"] is True
    assert point["load_class_id"] == "TẢI-006" and point["meta"]["origin"] == "rule"
    assert devices["ac1"]["requires_supply"] is False  # tải nằm ở điểm chờ
    assert not [i for i in saved.validation.issues if i.code == ErrorCode.TERMINAL_POINT_MISSING]
    # chạy lại: cùng id, không thay đổi điểm chờ
    again = service.placement_save_draft([outlet(), light(), ac()], "r2").data
    assert not [c for c in again.diff.changes if c.entity_id == point["device_id"]]
    # bỏ thiết bị → điểm chờ bị bỏ theo
    service.placement_save_draft([outlet(), light()], "r3")
    assert set(by_proposed(service)) == {"o1", "l1"}


def test_appliance_without_terminal_class_is_reported(reader):  # noqa: F811
    service = make_service(reader)
    report = service.placement_validate([ac(terminal_class_id=None)]).data
    missing = [i for i in report.issues if i.code == ErrorCode.TERMINAL_POINT_MISSING]
    assert missing and not report.valid
