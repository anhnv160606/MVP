"""F051 — engine đặt điều hòa/bình nóng lạnh/quạt hút vào draft, AI không đụng (fake Supabase)."""

from __future__ import annotations

import math

import pytest

from contracts.common import ErrorCode
from database.errors import StoreConflict
from database.playbook_store import build_snapshot
from engines.terminals.points import serves_of
from tests.support.playbook_fixture import appliance_tables
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tests.unit.phase1.test_room_tools import BEDROOM, requirement
from tools.phase1.device_form import DeviceForms
from tools.phase1.room_tools import RoomTools
from workflow.runtime import survey_answers

AC, FAN = "ĐIỂM-006", "ĐIỂM-015"
LOW_M = {"DTB-DH-TUONG": 1.9, "DTB-QH-TUONG": 1.9}


@pytest.fixture
def tools(reader):  # noqa: F811
    requirements = [
        requirement("R-AC", BEDROOM, "TẢI-006").model_copy(update={"count": 2, "p_w": 1100}),
        requirement("R-FAN", HALL, "TẢI-017").model_copy(update={"p_w": 40}),
    ]
    tables = appliance_tables()
    for rule in tables["quy_tac_dat_thiet_bi"]:  # nhà mẫu trần 2,2 m: hạ cao độ để có chỗ lắp
        if rule["ma_quy_tac"] in LOW_M:
            rule["cao_do_m"] = LOW_M[rule["ma_quy_tac"]]
    service = make_service(reader, snapshot=build_snapshot(tables), requirements=requirements)
    return RoomTools(service)


def devices(tools, terminal=None):
    found = tools.service.payload_of(tools.service.latest()).devices
    return {
        d.proposed_id.rpartition(":")[2]: d
        for d in found
        if d.device_type == "appliance" and terminal in (None, d.terminal_class_id)
    }


def issues(tools, code):
    return [i for i in tools.service.latest()["validation"]["issues"] if i["code"] == code]


def engineer(tools, *operations):
    ops = [{"entity_type": "device", "reason": "test", **op} for op in operations]
    version = tools.service.latest()["version"]
    return tools.service.modify(version, DeviceForms(tools).operations(ops), "engineer")


def test_seed_places_devices_with_power_terminal_point_and_valid_draft(tools):
    tools.seed_devices("s1")
    placed = devices(tools)
    assert set(placed) == {"DH1", "DH2", "QH1"}
    assert placed["DH1"].requirement_id == "R-AC" and placed["DH1"].p_w == 1100
    assert placed["DH1"].meta.origin == "rule" and placed["DH1"].rule_ids == ["DTB-DH-TUONG"]
    row = tools.service.latest()
    assert row["validation"]["valid"], row["validation"]["issues"]
    assert issues(tools, ErrorCode.REQUIREMENT_UNPLACED) == []
    everything = tools.service.payload_of(row).devices
    for device in placed.values():
        (point,) = [d for d in everything if serves_of(d) == device.device_id]
        gap = math.hypot(
            point.position_m.x - device.position_m.x, point.position_m.y - device.position_m.y
        )
        expected = 0.5 if device.terminal_class_id == AC else 0.25
        assert gap == pytest.approx(expected, abs=0.02)  # cạnh máy, không nằm sau thân máy
        assert point.position_m.z == pytest.approx(device.position_m.z)
    tools.seed_devices("s2")  # chạy lại: không nhân đôi, không đổi
    assert devices(tools) == placed


def test_engineer_edits_survive_rerun(tools):
    tools.seed_devices("s1")
    first = devices(tools)
    engineer(
        tools,
        {
            "op": "set",
            "entity_id": first["DH1"].device_id,
            "path": "form",
            "value": {"mounting_height_m": 2.0},
        },
    )
    tools.seed_devices("s2")
    again = devices(tools)
    assert again["DH1"].mounting_height_m == pytest.approx(2.0)
    assert set(again) == set(first)
    (point,) = [
        d
        for d in tools.service.payload_of(tools.service.latest()).devices
        if serves_of(d) == first["DH1"].device_id
    ]
    assert point.mounting_height_m == pytest.approx(2.0)  # điểm chờ đi theo máy
    engineer(tools, {"op": "remove", "entity_id": first["DH2"].device_id})
    tools.seed_devices("s3")
    assert set(devices(tools, AC)) == {"DH1"}  # máy kỹ sư xóa không bị đặt lại


def test_engineer_added_device_replaces_engine_one(tools):
    tools.seed_devices("s1")
    position = devices(tools)["DH2"].position_m
    engineer(tools, {"op": "remove", "entity_id": devices(tools)["DH2"].device_id})
    value = {
        "device_type": "appliance",
        "space_id": BEDROOM,
        "point": {"x": position.x, "y": position.y},
        "terminal_class_id": AC,
        "requirement_id": "R-AC",
    }
    engineer(tools, {"op": "add", "value": value})
    tools.seed_devices("s2")
    assert set(devices(tools, AC)) == {"DH1", "K1"}


def test_unplaced_reason_reaches_engineer_and_survives_edits(tools):
    tools.service.answers = survey_answers(
        {
            "answers": [
                {"question_id": "KS.2_2.loai_dieu_hoa", "scope_id": None, "value": ["cassette"]}
            ]
        }
    )
    tools.seed_devices("s1")
    assert set(devices(tools)) == {"QH1"}
    (issue,) = issues(tools, ErrorCode.REQUIREMENT_UNPLACED)
    assert "0/2" in issue["message"] and "kiểu máy" in issue["message"]
    engineer(tools, {"op": "remove", "entity_id": devices(tools)["QH1"].device_id})
    assert any("kiểu máy" in i["message"] for i in issues(tools, ErrorCode.REQUIREMENT_UNPLACED))


def test_wall_fan_form_keeps_wall_mounting(tools):
    tools.service.answers = {("KS.2_4.kieu_quat_hut", None): "gan_tuong"}
    tools.seed_devices("s1")
    fan = devices(tools, FAN)["QH1"]
    assert fan.mounting_height_m == pytest.approx(1.9)
    assert not [
        i for i in tools.service.latest()["validation"]["issues"] if i["severity"] == "error"
    ]
    form = DeviceForms(tools).form(fan.device_id, {})
    host = next(f for f in form.fields if f.key == "host_id")
    assert form.values["host_id"] in [o.value for o in host.options]


def test_equipment_in_ifc_is_not_duplicated(tools):
    service = tools.service
    space = service.space(BEDROOM)
    point = service.geometry(BEDROOM).footprint[0]
    from contracts.placement import Equipment

    service._ifc_equipment = service._with_requirements(
        [
            Equipment(
                equipment_id="E" * 22,
                source="ifc",
                name="Điều hòa có sẵn",
                space_id=space.space_id,
                position=point.model_copy(update={"z": point.z + 2.2}),
                terminal_class_id=AC,
            )
        ]
    )
    tools.seed_devices("s1")
    assert set(devices(tools, AC)) == {"DH1"}  # bảng hỏi 2 máy, IFC có 1 → chỉ đặt thêm 1
    assert issues(tools, ErrorCode.REQUIREMENT_UNPLACED) == []


def test_agent_removes_engine_device_and_rerun_keeps_it_removed(tools):
    tools.seed_devices("s1")
    service = tools.service
    target = devices(tools)["DH1"]
    base = {"entity_type": "device", "reason": "x"}
    service.modify(1, [{**base, "op": "remove", "entity_id": target.device_id}], "agent")
    tools.seed_devices("s2")
    assert "DH1" not in devices(tools)
    draft = service.payload_of(service.latest())
    assert target.proposed_id in draft.removed_ids and draft.agent_removed_ids
    # AI khôi phục được thứ chính mình xóa; thứ kỹ sư xóa thì không.
    restore = {**base, "op": "add", "value": {"restore": target.proposed_id}}
    service.modify(service.latest()["version"], [restore], "agent")
    tools.seed_devices("s3")
    again = devices(tools)["DH1"]
    remove = {**base, "op": "remove", "entity_id": again.device_id}
    service.modify(service.latest()["version"], [remove], "engineer")
    with pytest.raises(StoreConflict, match="kỹ sư xóa"):
        service.modify(service.latest()["version"], [restore], "agent")


def test_old_snapshot_without_rules_places_no_machine_and_says_so(reader):  # noqa: F811
    tools = RoomTools(make_service(reader, requirements=[requirement("R-AC", BEDROOM, "TẢI-006")]))
    _version, notes = tools.seed_devices("s1")
    assert devices(tools) == {}
    assert any("thiet_bi_cap_dien" in n for n in notes)
    assert any("loai_cong_tac" in n for n in notes)


def test_low_ceiling_is_reported_not_forced(reader):  # noqa: F811
    tools = RoomTools(
        make_service(
            reader,
            snapshot=build_snapshot(appliance_tables()),
            requirements=[requirement("R-AC", BEDROOM, "TẢI-006")],
        )
    )
    tools.seed_devices("s1")  # trần 2,2 m, máy cần 2,45 m
    assert devices(tools) == {}
    (issue,) = issues(tools, ErrorCode.REQUIREMENT_UNPLACED)
    assert "trần thấp" in issue["message"]
