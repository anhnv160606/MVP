"""M13 — ổ cắm/đầu chờ cho từng thiết bị điện (``engines/devices/supply_plan.py``, §10.14)."""

from __future__ import annotations

import math

from contracts.placement import OutletCandidates
from database.playbook_store import build_snapshot
from engines.devices.outlet_plan import RoomOutletInputs, TakenPoint, plan_parameters
from engines.devices.supply_plan import (
    ABOVE_OPENING,
    SupplyUnit,
    ifc_units,
    match_supply_code,
    plan_room_supply,
)
from tests.support.playbook_fixture import one_run_tables
from tests.unit.engines.test_appliance_plan import opening
from tests.unit.engines.test_outlet_plan import geometry, item, space

SNAPSHOT = build_snapshot(one_run_tables())
PARAMS, MISSING = plan_parameters(SNAPSHOT.parameters, SNAPSHOT.furniture_rules)
PARAMS[ABOVE_OPENING] = float(SNAPSHOT.parameters[ABOVE_OPENING].value_num)
RULES = {r.rule_id: r for r in SNAPSHOT.supply_rules}


def plan(units, furniture=(), openings=(), **extra):
    inputs = RoomOutletInputs(
        space=space("Bếp"),
        geometry=geometry(),
        openings=list(openings),
        furniture=list(furniture),
        candidates=OutletCandidates(),
        default_height_m=0.0,
        outlet_half_height_m=0.043,
        **extra,
    )
    return plan_room_supply(
        inputs,
        units,
        rules=SNAPSHOT.supply_rules,
        furniture_rules=SNAPSHOT.furniture_rules,
        params=PARAMS,
    )


def test_playbook_decides_outlet_or_junction_box():
    assert MISSING == []
    kinds = {r.device_code: r.connection for r in SNAPSHOT.supply_rules}
    assert kinds["tu_lanh"] == kinds["may_giat"] == "o_cam"
    assert kinds["bep_tu"] == kinds["bom_day_cao"] == "dau_cho"
    assert match_supply_code(["Tivi 55 inch"], SNAPSHOT.supply_rules) == "tivi"


def test_longest_keyword_wins():
    rules = SNAPSHOT.supply_rules
    assert match_supply_code(["Máy bơm tăng áp"], rules) == "bom_tang_ap"
    assert match_supply_code(["Máy bơm"], rules) == "bom_day_cao"
    assert match_supply_code(["Ghế ăn", None], rules) is None


def test_device_in_ifc_is_supplied_at_its_wall():
    fridge = item("F", "Tủ lạnh", 3.3, 2.3, 4.0, 3.0)
    units = ifc_units([fridge], [fridge], SNAPSHOT.supply_rules, SNAPSHOT.furniture_rules)
    assert {k: [f.element_id for f in v] for k, v in units.items()} == {"tu_lanh": ["F" * 22]}
    (point,) = plan([SupplyUnit("tu_lanh", "R1", fridge)], [fridge]).points
    assert (point.rule_id, point.requirement_id, point.in_ifc) == ("CD-TU-LANH", "R1", True)
    assert point.key == f"CD-TU-LANH:{'F' * 22}" and point.height_m == 0.4
    assert math.dist((point.x_m, point.y_m), (3.3, 2.3)) < 1.0


def test_questionnaire_device_goes_next_to_its_anchor():
    hob = item("B", "Bếp từ", 1.5, 0.0, 2.1, 0.6)
    result = plan([SupplyUnit("bep_tu", "R1", None), SupplyUnit("may_hut_mui", None, None)], [hob])
    points = {p.rule_id: p for p in result.points}
    assert result.unplaced == []
    for rule_id, height in (("CD-BEP-TU", 0.6), ("CD-HUT-MUI", 1.7)):
        assert points[rule_id].height_m == height and points[rule_id].y_m == 0.0
        assert abs(points[rule_id].x_m - 1.8) < 0.1  # trục bếp nấu
        assert not points[rule_id].in_ifc


def test_missing_anchor_is_reported_and_ifc_only_device_is_placed_provisionally():
    """Thiếu nội thất mốc → báo, không đoán. N4 (2026-12-23): thiết bị ``chi_ifc`` khai trong bảng
    hỏi mà IFC không vẽ (tủ lạnh) trước đây bị bỏ; nay đặt tạm giữa đoạn tường trống dài nhất, ghi
    ``assumed`` để engine báo PLACEMENT_ASSUMED."""
    result = plan([SupplyUnit("bep_tu", "R1", None), SupplyUnit("tu_lanh", "R2", None)])
    reasons = {u.requirement_id: u.reason for u in result.unplaced}
    assert reasons == {"R1": "khong_co_moc"}
    (fridge,) = result.points
    assert (fridge.rule_id, fridge.requirement_id, fridge.in_ifc) == ("CD-TU-LANH", "R2", False)
    assert fridge.height_m == 0.4 and fridge.assumed and "tạm" in fridge.assumed


def test_tv_gets_both_outlets_behind_the_stand():
    stand = item("K", "Kệ tivi", 1.0, 2.6, 2.6, 3.0)
    points = plan([SupplyUnit("tivi", None, stand)], [stand]).points
    assert sorted(p.height_m for p in points) == [0.4, 1.2]
    assert all(p.y_m == 3.0 and 1.0 <= p.x_m <= 2.6 for p in points)


def test_points_do_not_overlap_taken_ones_and_run_is_deterministic():
    units = [SupplyUnit("sac_xe_may_dien", "R1", None, i) for i in (1, 2)]
    first = plan(units)
    a, b = first.points
    assert math.dist((a.x_m, a.y_m), (b.x_m, b.y_m)) >= 0.1
    assert plan(list(reversed(units))) == first
    moved = plan(units[:1], taken=[TakenPoint(a.x_m, a.y_m, a.height_m, True)]).points[0]
    assert math.dist((a.x_m, a.y_m), (moved.x_m, moved.y_m)) >= 0.1


def test_curtain_point_sits_above_window():
    window = opening("window", 1.0, -0.2, 3.0, 0.0, 0.9, 2.2)
    window = window.model_copy(update={"host_wall_id": "A" * 22})
    (point,) = plan([SupplyUnit("rem_tu_dong", "R1", None)], openings=[window]).points
    assert point.height_m == 2.3 and point.x_m in (1.0, 3.0)
    tall = opening("window", 1.0, -0.2, 3.0, 0.0, 0.9, 2.95)
    tall = tall.model_copy(update={"host_wall_id": "A" * 22})
    (failed,) = plan([SupplyUnit("rem_tu_dong", "R1", None)], openings=[tall]).unplaced
    assert failed.reason == "tran_thap"
