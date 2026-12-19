"""F051 — điều hòa, bình nóng lạnh, quạt hút theo quy tắc hình học (``engines/devices/appliance_plan.py``)."""

from __future__ import annotations

import math

import pytest

from contracts.common import BBox3, Point3
from contracts.project import Opening
from database.playbook_store import build_snapshot
from engines.devices.appliance_plan import (
    ApplianceSlot,
    Occupied,
    RoomApplianceInputs,
    appliance_parameters,
    plan_room_appliances,
)
from tests.support.playbook_fixture import appliance_tables
from tests.unit.engines.test_outlet_plan import geometry, item, space

SNAPSHOT = build_snapshot(appliance_tables())
PARAMS, MISSING = appliance_parameters(SNAPSHOT.parameters)
AC, HEATER, FAN = "ĐIỂM-006", "ĐIỂM-007", "ĐIỂM-015"
SIZES = {
    r.terminal_class_id: r.size_m for r in SNAPSHOT.mounting_rules if r.device_type == "appliance"
}


def opening(kind, x0, y0, x1, y1, z0, z1):
    return Opening(
        element_id="O" * 22,
        kind=kind,
        host_wall_id=None,
        bbox=BBox3(min=Point3(x=x0, y=y0, z=z0), max=Point3(x=x1, y=y1, z=z1)),
    )


def plan(terminal, *, count=1, slots=None, height=3.0, furniture=(), openings=(), **extra):
    # IsExternal=True cho mọi tường như Revit xuất: tường ngoài phải xác định bằng hình học.
    walls = [w.model_copy(update={"is_external": True}) for w in geometry().walls]
    geo = geometry().model_copy(
        update={"ceiling_z_m": height, "slab_above_bottom_z_m": height, "walls": walls}
    )
    inputs = RoomApplianceInputs(
        space=space("Phòng"),
        geometry=geo,
        openings=list(openings),
        furniture=list(furniture),
        sizes=SIZES,
        storey_walls=extra.pop("storey_walls", geo.walls),
        **extra,
    )
    slots = slots or [ApplianceSlot(f"M{i + 1}", terminal, f"R{i + 1}") for i in range(count)]
    return plan_room_appliances(
        inputs,
        slots,
        rules=SNAPSHOT.appliance_rules,
        furniture_rules=SNAPSHOT.furniture_rules,
        params=PARAMS,
    )


def terminal_xy(a):
    dx, dy = a.terminal_direction
    return a.x_m + dx * a.terminal_offset_m, a.y_m + dy * a.terminal_offset_m


def test_parameters_from_playbook():
    assert MISSING == []
    assert appliance_parameters({})[1] == [
        "BO_TRI_O_CAM_VUNG_1_SEN_M",
        "BO_TRI_O_CAM_VUNG_2_M",
        "BO_TRI_VUNG_AM_CAO_M",
    ]


def test_air_conditioner_does_not_blow_on_bed_and_is_deterministic():
    bed = item("G", "Giường ngủ", 2.0, 0.0, 4.0, 1.8)  # góc dưới phải
    result = plan(AC, furniture=[bed])
    (ac,) = result.appliances
    assert (ac.rule_id, ac.height_m, ac.name) == ("DTB-DH-TUONG", 2.2, "Điều hòa")
    # Dải gió rộng 1,1 m (máy 0,8 + 2 × 0,15) thẳng góc với tường: không cắt giường quá 5%.
    if ac.x_m in (0.0, 4.0):
        overlap = max(0.0, min(ac.y_m + 0.55, 1.8) - max(ac.y_m - 0.55, 0.0)) / 1.8
    else:
        overlap = max(0.0, min(ac.x_m + 0.55, 4.0) - max(ac.x_m - 0.55, 2.0)) / 2.0
    assert overlap <= 0.05
    assert plan(AC, furniture=[bed]) == result


def test_air_conditioner_avoids_window_and_tall_wardrobe():
    window = opening("window", 0.0, -0.2, 4.0, 0.0, 0.9, 2.4)  # chắn cả tường dưới
    wardrobe = item("T", "Tủ quần áo", 0.0, 2.4, 4.0, 3.0)  # che cả tường trên
    (ac,) = plan(AC, furniture=[wardrobe], openings=[window]).appliances
    assert ac.host_id in ("B" * 22, "D" * 22)
    assert ac.y_m + 0.4 <= 2.4 + 1e-6  # thân máy không ở trên tủ
    # Cửa sổ có đỉnh thấp hơn đáy máy (2,05 m) thì không chặn
    low = opening("window", 0.0, -0.2, 4.0, 0.0, 0.9, 2.0)
    assert plan(AC, openings=[low]).appliances


def test_air_conditioner_prefers_exterior_wall_from_geometry():
    geo = geometry()
    # Phòng kề bên phải/trên/dưới: chỉ tường D (trái) nhìn ra ngoài.
    beyond = [
        w.model_copy(update={"wall_id": key * 22, "start": a, "end": b})
        for w, key, a, b in (
            (geo.walls[0], "E", Point3(x=-5, y=-4, z=0), Point3(x=9, y=-4, z=0)),
            (geo.walls[0], "F", Point3(x=-5, y=7, z=0), Point3(x=9, y=7, z=0)),
            (geo.walls[0], "H", Point3(x=9, y=-4, z=0), Point3(x=9, y=7, z=0)),
        )
    ]
    (ac,) = plan(AC, storey_walls=[*geo.walls, *beyond]).appliances
    assert ac.host_id == "D" * 22


def test_two_air_conditioners_keep_spacing():
    a, b = plan(AC, count=2).appliances
    assert math.hypot(a.x_m - b.x_m, a.y_m - b.y_m) >= 2.0
    crowded = plan(AC, occupied=[Occupied(AC, 2.0, 1.5, 2.2)])
    for ac in crowded.appliances:
        assert math.hypot(ac.x_m - 2.0, ac.y_m - 1.5) >= 2.0


def test_heater_near_shower_but_outside_wet_zone():
    shower = item("S", "Sen tắm", 3.6, 2.6, 4.0, 3.0)
    (heater,) = plan(HEATER, furniture=[shower]).appliances
    assert (heater.rule_id, heater.height_m) == ("DTB-NL-THAP", 1.8)
    distance = math.hypot(heater.x_m - 3.8, heater.y_m - 2.8)
    assert 1.2 <= distance <= 1.8  # ngoài vùng 1 nhưng gần sen
    assert math.hypot(*(a - b for a, b in zip(terminal_xy(heater), (3.8, 2.8), strict=True))) >= 1.2


def test_heater_is_raised_above_zone_when_room_is_all_wet_zone():
    showers = [
        item(k, "Sen tắm", x, 1.4, x + 0.2, 1.6) for k, x in (("S", 0.6), ("X", 1.9), ("Z", 3.2))
    ]
    showers += [
        item(k, "Sen tắm", x, y, x + 0.2, y + 0.2)
        for k, x, y in (
            ("1", 0.2, 0.2),
            ("2", 2.0, 0.2),
            ("3", 3.6, 0.2),
            ("4", 0.2, 2.6),
            ("5", 2.0, 2.6),
            ("6", 3.6, 2.6),
        )
    ]
    (heater,) = plan(HEATER, furniture=showers).appliances
    assert (heater.rule_id, heater.height_m) == ("DTB-NL-CAO", 2.45)
    assert heater.height_m - SIZES[HEATER].height_m / 2 >= 2.25
    # Trần thấp không nâng được → báo lý do, không đặt bừa
    low = plan(HEATER, furniture=showers, height=2.5)
    assert low.appliances == []
    (missing,) = low.unplaced
    assert missing.reasons == ["vung_tam", "tran_thap"] and missing.requirement_id == "R1"
    assert "vùng sen" in missing.message and "trần thấp" in missing.message


def test_heater_never_above_door():
    door = opening("door", 0.0, -0.2, 4.0, 0.0, 0.0, 1.2)  # cửa thấp hơn đáy bình vẫn chặn
    (heater,) = plan(HEATER, openings=[door]).appliances
    assert heater.host_id != "A" * 22


def test_ceiling_fan_near_toilet_away_from_lights():
    toilet = item("W", "Toilet", 3.0, 2.3, 3.4, 3.0)
    light = (3.2, 2.6)
    (fan,) = plan(FAN, furniture=[toilet], lights=[light]).appliances
    assert (fan.rule_id, fan.mounting, fan.host_id, fan.height_m) == (
        "DTB-QH-TRAN",
        "tran",
        None,
        3.0,
    )
    assert math.hypot(fan.x_m - light[0], fan.y_m - light[1]) >= 0.4 - 1e-6
    assert math.hypot(fan.x_m - 3.2, fan.y_m - 2.65) <= 0.8
    tx, ty = terminal_xy(fan)
    assert 0 < tx < 4 and 0 < ty < 3


def test_questionnaire_answer_selects_machine_type():
    wall_fan = plan(FAN, answers={("KS.2_4.kieu_quat_hut", None): "gan_tuong"}).appliances
    assert [(f.rule_id, f.mounting, f.height_m) for f in wall_fan] == [
        ("DTB-QH-TUONG", "tuong", 2.45)
    ]
    cassette = plan(AC, answers={("KS.2_2.loai_dieu_hoa", None): ["cassette"]})
    assert cassette.appliances == [] and cassette.unplaced[0].reasons == ["loai_may"]
    mixed = plan(AC, answers={("KS.2_2.loai_dieu_hoa", None): ["cassette", "treo_tuong"]})
    assert len(mixed.appliances) == 1
    pump = plan(HEATER, answers={("P.binh_nong_lanh", "S" * 22): "heat_pump"})
    assert pump.appliances == []


def test_removed_slot_still_reserves_its_place():
    both = plan(AC, count=2).appliances
    slots = [ApplianceSlot("M1", AC, "R1", emit=False), ApplianceSlot("M2", AC, "R2")]
    only = plan(AC, slots=slots).appliances
    assert only == [both[1]]  # M2 không nhảy vào chỗ kỹ sư vừa xóa


@pytest.mark.parametrize("terminal", [AC, HEATER])
def test_room_without_walls_reports_reason(terminal):
    geo = geometry().model_copy(update={"walls": []})
    result = plan_room_appliances(
        RoomApplianceInputs(space("x"), geo, [], [], SIZES),
        [ApplianceSlot("M1", terminal, "R1")],
        rules=SNAPSHOT.appliance_rules,
        furniture_rules=SNAPSHOT.furniture_rules,
        params=PARAMS,
    )
    assert result.appliances == [] and result.unplaced[0].reasons == ["khong_co_tuong"]


def test_partition_inside_room_blocks_and_separates():
    """IfcSpace gộp WC + sảnh đệm (ctr.ifc WC tầng 2): vách bên trong không thuộc tường bao phòng."""
    wall = (
        geometry()
        .walls[0]
        .model_copy(
            update={
                "wall_id": "P" * 22,
                "start": Point3(x=2, y=0, z=0),
                "end": Point3(x=2, y=3, z=0),
                "thickness_m": 0.1,
                "height_m": 3.0,
            }
        )
    )
    shower = item("S", "Sen tắm", 3.2, 1.4, 3.4, 1.6)
    walls = [*geometry().walls, wall]
    (heater,) = plan(HEATER, furniture=[shower], storey_walls=walls).appliances
    assert heater.x_m - 0.2 >= 2.05 and terminal_xy(heater)[0] >= 2.05  # cùng ngăn với sen
    (fan,) = plan(FAN, furniture=[shower], storey_walls=walls).appliances
    assert fan.x_m - 0.15 >= 2.05
    for ac in plan(AC, count=2, storey_walls=walls).appliances:
        assert not (ac.x_m - 0.4 < 2.05 and ac.x_m + 0.4 > 1.95)


def test_boundary_wall_slightly_inside_footprint_is_not_a_partition():
    """Mặt bằng IfcSpace lẹm vài mm vào tường bao (ctr.ifc GIAN THỜ) không được chặn cả bức tường."""
    walls = [w.model_copy(update={"height_m": 3.0}) for w in geometry().walls]
    half = walls[0].thickness_m / 2
    y = 0.052 - half  # mặt tường lấn 5,2 cm vào phòng, quá dung sai 2 mm
    walls[0] = walls[0].model_copy(
        update={"start": Point3(x=0, y=y, z=0), "end": Point3(x=4, y=y, z=0)}
    )
    assert plan(AC, storey_walls=walls).appliances == plan(AC).appliances
