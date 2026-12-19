"""F045 — ổ cắm theo nội thất và quy tắc phòng (``engines/devices/outlet_plan.py``, §10.10)."""

from __future__ import annotations

import math

import pytest

from contracts.common import BBox3, Point3
from contracts.placement import FurnitureItem
from contracts.project import Space, SpaceGeometry
from database.playbook_store import build_snapshot
from engines.devices.furniture import accepts, classify, split_camel
from engines.devices.outlet_candidates import outlet_candidates
from engines.devices.outlet_plan import (
    PLAN_PARAMETERS,
    RoomOutletInputs,
    against_wall,
    match_room_rule,
    plan_parameters,
    plan_room_outlets,
)
from engines.devices.slots import parse_wall_ref
from tests.support.playbook_fixture import playbook_tables
from tests.unit.engines.test_device_slots import door, wall

SNAPSHOT = build_snapshot(playbook_tables())
PARAMS, MISSING = plan_parameters(SNAPSHOT.parameters, SNAPSHOT.furniture_rules)


def geometry() -> SpaceGeometry:
    # Phòng 4×3, tường đặt ở tim (ngoài mặt bằng 0,1 m): A dưới, B phải, C trên, D trái.
    return SpaceGeometry(
        space_id="S" * 22,
        footprint=[Point3(x=x, y=y, z=0) for x, y in ((0, 0), (4, 0), (4, 3), (0, 3))],
        floor_z_m=0.0,
        ceiling_z_m=3.0,
        slab_above_bottom_z_m=3.0,
        walls=[
            wall("A", (0, -0.1), (4, -0.1)),
            wall("B", (4.1, 0), (4.1, 3)),
            wall("C", (0, 3.1), (4, 3.1)),
            wall("D", (-0.1, 0), (-0.1, 3)),
        ],
    )


def space(name: str) -> Space:
    return Space(
        space_id="S" * 22,
        storey_id="T" * 22,
        name="1",
        long_name=name,
        space_type=None,
        area_m2=12.0,
        bbox=BBox3(min=Point3(x=0, y=0, z=0), max=Point3(x=4, y=3, z=3)),
    )


def item(gid: str, name: str, x0: float, y0: float, x1: float, y1: float) -> FurnitureItem:
    return FurnitureItem(
        element_id=gid * 22,
        ifc_class="IfcFurniture",
        name=name,
        storey_id="T" * 22,
        space_id="S" * 22,
        outline=[Point3(x=x, y=y, z=0) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))],
    )


def plan(name: str, furniture, openings=(), **extra):
    geo = geometry()
    candidates = outlet_candidates(geo, list(openings), PARAMS, 0.45)
    inputs = RoomOutletInputs(
        space=space(name),
        geometry=geo,
        openings=list(openings),
        furniture=furniture,
        candidates=candidates,
        default_height_m=0.4,
        outlet_half_height_m=0.043,
        **extra,
    )
    return plan_room_outlets(
        inputs,
        furniture_rules=SNAPSHOT.furniture_rules,
        room_rules=SNAPSHOT.outlet_room_rules,
        outlet_rules=SNAPSHOT.outlet_rules,
        params=PARAMS,
    )


def distance_to_box(x: float, y: float, box: tuple[float, float, float, float]) -> float:
    x0, y0, x1, y1 = box
    return math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))


def test_parameters_and_rules_from_playbook():
    assert MISSING == []
    assert set(PLAN_PARAMETERS) <= set(PARAMS)
    assert "BO_TRI_O_CAM_CACH_CHAU_RUA_M" in PARAMS  # tham số khoảng cách mà quy tắc nội thất dùng
    _values, missing = plan_parameters({}, SNAPSHOT.furniture_rules)
    assert "BO_TRI_O_CAM_SAT_TUONG_M" in missing and "BO_TRI_O_CAM_CACH_BEP_NAU_M" in missing
    rules = SNAPSHOT.outlet_room_rules
    assert match_room_rule(space("P. NGỦ 01"), rules).rule_id == "OCP-NGU"
    assert match_room_rule(space("BẾP + ĂN"), rules).rule_id == "OCP-BEP"
    assert match_room_rule(space("BAN CÔNG"), rules).rule_id == "OCP-BAN-CONG"  # không khớp "an"
    assert match_room_rule(space("Kho"), rules).rule_id == "OCP-MAC-DINH"


def test_classify_furniture_by_keywords_priority_and_camel_case():
    items = [
        item("A", "Giường Ngủ1:K.Giường ngủ 18X20", 0, 0, 1, 1),
        item("B", "Tad đầu giường1:K.Tad đầu giường", 0, 0, 1, 1),
        item("C", "TuLanh2Canh:TuLanh2Canh", 0, 0, 1, 1),
        item("D", "Chair - Dining", 0, 0, 1, 1),
    ]
    kinds = {k[0]: v.furniture_kind for k, v in classify(items, SNAPSHOT.furniture_rules).items()}
    assert kinds == {"A": "giuong", "B": "tab_dau_giuong"} | {"C": "tu_lanh"}
    assert split_camel("TuLanh2Canh") == "Tu Lanh 2 Canh"
    accept = accepts(SNAPSHOT.furniture_rules)
    assert accept("IfcFurniture", "Chair", None, None)  # nội thất rời luôn đọc (che tường)
    assert accept("IfcFlowTerminal", "Lavabo 2", None, None)
    assert not accept("IfcFlowTerminal", "toilet", None, None)


def test_bed_outlets_both_sides_of_head_wall_then_fill_to_target():
    bed = (1.2, 1.0, 2.8, 3.0)  # 1,6 × 2,0, đầu giường tựa tường C (y = 3)
    result = plan("P. NGỦ 01", [item("G", "Giường ngủ", *bed)])
    assert result.room_rule_id == "OCP-NGU" and result.target_count == 4
    head = [o for o in result.outlets if o.purpose == "dau_giuong"]
    assert sorted(parse_wall_ref(o.wall_ref) for o in head) == [("W3", 1.05), ("W3", 2.95)]
    assert all(o.height_m == 0.65 and o.shutter and o.socket == "doi" for o in head)
    assert all(o.rule_id == "OC-DAU-GIUONG" and o.furniture_id == "G" * 22 for o in head)
    fill = [o for o in result.outlets if o.purpose == "chung"]
    assert len(result.outlets) == 4 and len(fill) == 2
    assert all(distance_to_box(o.x_m, o.y_m, bed) >= 0.4 for o in fill)  # không sau giường
    assert all(o.height_m == 0.4 and o.rule_id is None for o in fill)
    assert [o.label for o in result.outlets] == ["A1", "A2", "A3", "A4"]
    assert result == plan("P. NGỦ 01", [item("G", "Giường ngủ", *bed)])  # tất định


def test_against_wall_uses_requested_side():
    bed = [(1.2, 1.0), (2.8, 1.0), (2.8, 3.0), (1.2, 3.0)]
    assert against_wall(geometry(), bed, "ngan", 0.4) == (
        "W3",
        pytest.approx(1.2),
        pytest.approx(2.8),
    )
    floating = [(1.2, 1.0), (2.8, 1.0), (2.8, 2.0), (1.2, 2.0)]
    assert against_wall(geometry(), floating, "dai", 0.4) is None


def test_wc_outlets_outside_shower_zone_and_away_from_lavabo():
    shower = (3.4, 2.4, 3.9, 2.9)  # sen không khay ở góc B-C: vùng 1 bán kính 1,2 m
    lavabo = (0.4, 2.5, 1.2, 3.0)
    result = plan("WC", [item("S", "SEN TẮM", *shower), item("L", "Lavabo 2", *lavabo)])
    assert result.room_rule_id == "OCP-WC" and result.outlets
    centre = ((shower[0] + shower[2]) / 2, (shower[1] + shower[3]) / 2)
    for outlet in result.outlets:
        assert math.dist((outlet.x_m, outlet.y_m), centre) >= 1.2 - 1e-6
        assert distance_to_box(outlet.x_m, outlet.y_m, lavabo) >= 0.6 - 1e-6
        assert outlet.waterproof and outlet.height_m == 1.2  # ổ WC chịu nước, cao 1,2 m


def test_tall_furniture_blocks_counter_outlet_and_reason_is_reported():
    hob = (1.6, 2.4, 2.2, 3.0)
    fridge = (0.3, 2.3, 1.1, 3.0)  # tủ lạnh sát bên trái bếp: ổ mặt bếp trái rơi vào sau tủ
    result = plan("BẾP", [item("H", "Bếp Ga", *hob), item("F", "Tủ lạnh", *fridge)])
    counter = [o for o in result.outlets if o.purpose == "mat_bep"]
    assert all(distance_to_box(o.x_m, o.y_m, fridge) >= 0.4 for o in counter)
    assert all(distance_to_box(o.x_m, o.y_m, hob) >= 0.5 - 1e-6 for o in counter)
    hood = [o for o in result.outlets if o.purpose == "hut_mui"]
    assert len(hood) == 1 and hood[0].height_m == 1.7  # bỏ qua khoảng cách bếp (trên cao)
    fridge_outlet = [o for o in result.outlets if o.purpose == "tu_lanh"]
    assert len(fridge_outlet) == 1 and fridge_outlet[0].height_m == 0.4


def test_not_against_wall_is_reported_and_min_count_note_when_no_room():
    # Giữa phòng: cạnh dài cách mặt tường A/C 1,4 m (> BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M 1,2 m, F046)
    tv = item("V", "Kệ tivi", 1.0, 1.4, 3.0, 1.6)
    door_wide = [door(0.4, 3.6)]  # cửa chiếm gần hết tường A
    result = plan("Phòng khách", [tv], door_wide)
    reasons = {(u.purpose, u.reason) for u in result.unplaced}
    assert ("tivi", "khong_sat_tuong") in reasons and ("tivi_treo", "khong_sat_tuong") in reasons
    assert len(result.outlets) <= result.target_count


def test_served_equipment_is_skipped_and_zero_target_room_has_no_outlets():
    bed = item("G", "Giường ngủ", 1.2, 1.0, 2.8, 3.0)
    skipped = plan("P. NGỦ", [bed], served_ids=frozenset({"G" * 22}))
    assert not [o for o in skipped.outlets if o.purpose == "dau_giuong"]
    none = plan("BỂ nước", [bed])
    assert none.room_rule_id == "OCP-KHONG" and none.outlets == [] and none.target_count == 0


def test_missing_room_rules_note_playbook_missing():
    geo = geometry()
    result = plan_room_outlets(
        RoomOutletInputs(
            space=space("P. NGỦ"),
            geometry=geo,
            openings=[],
            furniture=[],
            candidates=outlet_candidates(geo, [], PARAMS, 0.45),
            default_height_m=0.4,
            outlet_half_height_m=0.04,
        ),
        furniture_rules=[],
        room_rules=[],
        outlet_rules=[],
        params=PARAMS,
    )
    assert result.outlets == [] and "PLAYBOOK_MISSING_DATA" in result.notes[0]


def test_furniture_set_back_from_wall_gets_outlet_within_wall_reach():
    """F046: kệ TV kê cách mặt tường 1,0 m (> 0,4 m sát tường) vẫn có ổ trên tường đó nhờ
    ``BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M``; thiếu tham số → dùng ``BO_TRI_O_CAM_SAT_TUONG_M`` + ghi chú."""
    tv = item(
        "K", "Kệ tivi1:K-Kệ tivi", 1.0, 1.6, 3.0, 2.0
    )  # cạnh trên cách mặt tường C (W3) 1,0 m
    result = plan("PHÒNG KHÁCH", [tv])
    tv_outlets = [o for o in result.outlets if o.purpose in ("tivi", "tivi_treo")]
    assert {o.purpose for o in tv_outlets} == {"tivi", "tivi_treo"}
    assert all(o.wall_ref.startswith("W3@") for o in tv_outlets)
    assert all(1.0 <= parse_wall_ref(o.wall_ref)[1] <= 3.0 for o in tv_outlets)
    assert result.unplaced == []
    assert not any("PLAYBOOK_MISSING_DATA" in n for n in result.notes)

    # Edge: playbook cũ chưa có tham số → khe hở 0,4 m → khong_sat_tuong, có ghi chú thiếu dữ liệu.
    params = {k: v for k, v in PARAMS.items() if k != "BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M"}
    geo = geometry()
    inputs = RoomOutletInputs(
        space=space("PHÒNG KHÁCH"),
        geometry=geo,
        openings=[],
        furniture=[tv],
        candidates=outlet_candidates(geo, [], params, 0.45),
        default_height_m=0.4,
        outlet_half_height_m=0.043,
    )
    old = plan_room_outlets(
        inputs,
        furniture_rules=SNAPSHOT.furniture_rules,
        room_rules=SNAPSHOT.outlet_room_rules,
        outlet_rules=SNAPSHOT.outlet_rules,
        params=params,
    )
    assert {u.reason for u in old.unplaced} == {"khong_sat_tuong"}
    assert any("BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M" in n for n in old.notes)


def test_wall_reach_is_optional_parameter():
    _values, missing = plan_parameters(
        {k: v for k, v in SNAPSHOT.parameters.items() if k != "BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M"},
        SNAPSHOT.furniture_rules,
    )
    assert missing == []
    assert PARAMS["BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M"] == 1.2
