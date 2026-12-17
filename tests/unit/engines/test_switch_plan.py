"""M15 — công tắc theo cửa và chiều mở cửa (``engines/devices/switch_plan.py``, §10.14)."""

from __future__ import annotations

import pytest

from contracts.common import BBox3, Point3
from contracts.placement import OutletCandidates
from contracts.project import Opening, SpaceGeometry
from database.playbook_store import build_snapshot
from engines.devices.furniture import classify
from engines.devices.outlet_plan import (
    RoomOutletInputs,
    TakenPoint,
    WallPlanner,
    plan_parameters,
)
from engines.devices.switch_plan import (
    SwitchLoads,
    SwitchRoom,
    match_switch_room,
    plan_switches,
    switch_parameters,
)
from tests.support.playbook_fixture import one_run_tables
from tests.unit.engines.test_device_slots import wall
from tests.unit.engines.test_outlet_plan import item, space

SNAPSHOT = build_snapshot(one_run_tables())
OUTLET_PARAMS, _ = plan_parameters(SNAPSHOT.parameters, SNAPSHOT.furniture_rules)
PARAMS, MISSING = switch_parameters(SNAPSHOT.parameters)
H = 1.25
P, W, T1, T2 = ("P" * 22, "W" * 22, "T" * 22, "U" * 22)


def box_room(x0, x1, walls, *, floor=0.0):
    corners = ((x0, 0), (x1, 0), (x1, 3), (x0, 3))
    return SpaceGeometry(
        space_id="S" * 22,
        footprint=[Point3(x=x, y=y, z=floor) for x, y in corners],
        floor_z_m=floor,
        ceiling_z_m=floor + 3,
        slab_above_bottom_z_m=floor + 3,
        walls=walls,
    )


# Hai phòng cạnh nhau, vách chung V ở x = 4,1: trái (0–4), phải (4,2–7).
def left(**extra):
    walls = [
        wall("A", (0, -0.1), (4, -0.1)),
        wall("V", (4.1, 0), (4.1, 3)),
        wall("C", (0, 3.1), (4, 3.1)),
        wall("D", (-0.1, 0), (-0.1, 3)),
    ]
    return box_room(0, 4, walls, **extra)


def right(**extra):
    walls = [
        wall("E", (4.2, -0.1), (7, -0.1)),
        wall("F", (7.1, 0), (7.1, 3)),
        wall("G", (4.2, 3.1), (7, 3.1)),
        wall("V", (4.1, 0), (4.1, 3)),
    ]
    return box_room(4.2, 7, walls, **extra)


def door(gid, host, low, high, handle=None, *, floor=0.0):
    """Cửa trên vách đứng V (x = 4,1) hoặc tường dưới A."""
    if host == "V":
        a, b = Point3(x=4.0, y=low, z=floor), Point3(x=4.2, y=high, z=floor + 2.1)
    else:
        a, b = Point3(x=low, y=-0.2, z=floor), Point3(x=high, y=0.0, z=floor + 2.1)
    return Opening(
        element_id=gid * 22,
        kind="door",
        host_wall_id=host * 22,
        bbox=BBox3(min=a, max=b),
        handle_dir=handle,
    )


def make(name, geo, openings=(), furniture=(), taken=(), interior=()):
    inputs = RoomOutletInputs(
        space=space(name),
        geometry=geo,
        openings=list(openings),
        furniture=list(furniture),
        candidates=OutletCandidates(),
        default_height_m=0.0,
        outlet_half_height_m=0.043,
        taken=list(taken),
    )
    kinds = classify(inputs.furniture, SNAPSHOT.furniture_rules)
    rule = match_switch_room(space(name), SNAPSHOT.switch_room_rules)
    assert rule is not None
    return SwitchRoom(space(name), rule, WallPlanner(inputs, None, OUTLET_PARAMS, kinds), interior)


def run(rooms, loads):
    return plan_switches(rooms, loads, SNAPSHOT.switch_types, PARAMS)


ONE = SwitchLoads(lights=[["L1", "L2"]])


def test_parameters_and_roles_from_playbook():
    assert MISSING == []
    rules = SNAPSHOT.switch_room_rules
    assert match_switch_room(space("WC 1"), rules).outside_door
    assert match_switch_room(space("Cầu thang"), rules).role == "cau_thang"
    assert match_switch_room(space("P. Khách"), rules).role == "o"


@pytest.mark.parametrize(
    ("handle", "x", "side"),
    [([1.0, 0.0], 2.2, "tay_nam"), ([-1.0, 0.0], 0.8, "tay_nam"), (None, 2.2, "khong_ro")],
)
def test_switch_on_handle_side_of_door(handle, x, side):
    (switch,) = run({P: make("Ngủ", left(), [door("1", "A", 1.0, 2.0, handle)])}, {P: ONE}).switches
    assert (switch.x_m, switch.y_m, switch.height_m, switch.side) == (x, 0.0, H, side)
    assert switch.gangs == [("Đèn", ["L1", "L2"])] and not switch.two_way


def test_blocked_position_shifts_away_from_the_door():
    blocker = TakenPoint(2.2, 0.0, H, True)
    room = make("Ngủ", left(), [door("1", "A", 1.0, 2.0, [1.0, 0.0])], taken=[blocker])
    (switch,) = run({P: room}, {P: ONE}).switches
    assert switch.side == "tay_nam" and 2.28 <= switch.x_m <= 2.4


def test_hinge_side_used_when_handle_side_has_no_room():
    room = make("Ngủ", left(), [door("1", "A", 2.9, 3.85, [1.0, 0.0])])
    (switch,) = run({P: room}, {P: ONE}).switches
    assert (switch.x_m, switch.side) == (2.7, "khong_ro")


def test_bedroom_main_door_is_not_the_bathroom_door():
    to_wc = door("2", "V", 0.5, 1.9, [0.0, 1.0])  # cửa WC rộng hơn nhưng không phải cửa chính
    main = door("1", "A", 1.0, 1.9, [1.0, 0.0])
    rooms = {P: make("Ngủ", left(), [to_wc, main]), W: make("WC", right(), [to_wc])}
    (switch,) = run(rooms, {P: ONE}).switches
    assert (switch.space_id, switch.y_m, switch.x_m) == (P, 0.0, 2.1)


def test_bathroom_switch_is_outside_with_fan_and_separate_heater_switch():
    shared = door("2", "V", 0.5, 1.2, [0.0, 1.0])
    rooms = {P: make("Ngủ", left(), [shared]), W: make("WC", right(), [shared])}
    load = SwitchLoads(lights=[["L1"]], fans=["QH"], heaters=["NL"])
    switch, heater = run(rooms, {W: load}).switches
    assert (switch.space_id, switch.controls_space_id) == (P, W)
    assert switch.x_m == 4.0 and switch.y_m == 1.4
    assert switch.gangs == [("Đèn", ["L1"]), ("Quạt hút", ["QH"])]
    assert heater.type_id == "CT-BINH-NL" and heater.gangs == [("Bình nóng lạnh", ["NL"])]
    assert abs(heater.y_m - switch.y_m) >= 0.1 - 1e-6 and heater.space_id == P


def test_fan_can_share_the_light_gang():
    room = make("Ngủ", left(), [door("1", "A", 1.0, 2.0)])
    load = SwitchLoads(lights=[["L1"]], fans=["QH"], fans_with_lights=True)
    (switch,) = run({P: room}, {P: load}).switches
    assert switch.gangs == [("Đèn + quạt hút", ["L1", "QH"])]


def test_bathroom_without_room_outside_keeps_switch_inside_away_from_shower():
    shower = item("S", "Sen tắm", 2.2, 0.0, 3.0, 0.8)
    room = make("WC", left(), [door("1", "A", 0.6, 1.4, [1.0, 0.0])], [shower])
    (switch,) = run({W: room}, {W: ONE}).switches
    assert switch.space_id == W
    assert ((switch.x_m - 2.6) ** 2 + (switch.y_m - 0.4) ** 2) ** 0.5 >= 1.2 - 1e-6


def test_room_without_door_uses_the_passage_edge():
    geo = left()
    geo = geo.model_copy(update={"walls": [w for w in geo.walls if w.wall_id[0] != "V"]})
    (switch,) = run({P: make("Bếp", geo)}, {P: ONE}).switches
    assert switch.side == "loi_mo" and switch.x_m >= 3.8


def test_no_door_and_no_passage_is_reported():
    plan = run({P: make("Bếp", left())}, {P: ONE})
    assert plan.switches == [] and "không có cửa" in plan.unplaced[f"{P}:CT1"]


def test_many_groups_are_split_into_faces():
    room = make("Khách", left(), [door("1", "A", 1.0, 2.0, [1.0, 0.0])])
    load = SwitchLoads(lights=[[f"L{i}"] for i in range(6)])
    first, second = run({P: room}, {P: load}).switches
    assert (len(first.gangs), len(second.gangs)) == (4, 2)
    assert (first.key, second.key) == ("CT1", "CT2") and first.x_m != second.x_m


def test_stairs_get_two_way_switches_on_both_storeys():
    lower = make("Cầu thang", left(), [door("1", "A", 1.0, 2.0, [1.0, 0.0])])
    upper_geo = left(floor=3.3)
    upper = make("Cầu thang", upper_geo, [door("2", "A", 1.0, 2.0, [1.0, 0.0], floor=3.3)])
    plan = run({T1: lower, T2: upper}, {T1: ONE})
    assert [(s.space_id, s.two_way, s.gangs) for s in plan.switches] == [
        (T1, True, [("Đèn", ["L1", "L2"])]),
        (T2, True, [("Đèn", ["L1", "L2"])]),
    ]


def test_single_stair_room_without_second_access_reports_the_missing_switch():
    room = make("Cầu thang", left(), [door("1", "A", 1.0, 2.0, [1.0, 0.0])])
    plan = run({T1: room}, {T1: ONE})
    assert len(plan.switches) == 1 and list(plan.unplaced) == [f"{T1}:CT2"]


def test_room_without_load_gets_no_switch_and_result_is_deterministic():
    rooms = {P: make("Ngủ", left(), [door("1", "A", 1.0, 2.0)])}
    assert run(rooms, {}).switches == []
    again = {P: make("Ngủ", left(), [door("1", "A", 1.0, 2.0)])}
    assert run(rooms, {P: ONE}) == run(again, {P: ONE})
