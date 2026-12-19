"""M13 — dàn nóng liên kết dàn lạnh (``engines/devices/outdoor_plan.py``, §10.14)."""

from __future__ import annotations

from contracts.common import Point3
from database.playbook_store import build_snapshot
from engines.devices.appliance_plan import RoomApplianceInputs, appliance_parameters
from engines.devices.outdoor_plan import (
    ExistingOutdoor,
    IndoorUnit,
    OutdoorInputs,
    pair_existing,
    plan_outdoor_units,
)
from tests.support.playbook_fixture import one_run_tables
from tests.unit.engines.test_outlet_plan import geometry, space

SNAPSHOT = build_snapshot(one_run_tables())
PARAMS, _ = appliance_parameters(SNAPSHOT.parameters)
SIZES = {
    r.terminal_class_id: r.size_m for r in SNAPSHOT.mounting_rules if r.device_type == "appliance"
}
KEYWORDS = {
    o.value: o.room_keywords
    for o in SNAPSHOT.survey_options
    if o.question_id == "KS.2_3.vi_tri_dan_nong"
}
P, B = "P" * 22, "B" * 22
INDOOR = IndoorUnit("P:DH1", P, (2.0, 0.1, 2.2))
OUTSIDE = {("KS.2_3.vi_tri_dan_nong", None): ["treo_mat_ngoai"]}


def shifted(dx):
    geo = geometry()

    def move(p):
        return Point3(x=p.x + dx, y=p.y, z=p.z)

    return geo.model_copy(
        update={
            "footprint": [move(p) for p in geo.footprint],
            "walls": [
                w.model_copy(
                    update={
                        "wall_id": chr(ord(w.wall_id[0]) + 8) * 22,
                        "start": move(w.start),
                        "end": move(w.end),
                    }
                )
                for w in geo.walls
            ],
        }
    )


def rooms(balcony=True):
    geos = {P: ("P. Ngủ", geometry())}
    if balcony:
        geos[B] = ("Ban công", shifted(4.2))
    # IsExternal=True cho mọi tường như Revit xuất: tường ngoài xác định bằng hình học.
    geos = {
        key: (
            name,
            geo.model_copy(
                update={"walls": [w.model_copy(update={"is_external": True}) for w in geo.walls]}
            ),
        )
        for key, (name, geo) in geos.items()
    }
    walls = [w for _n, g in geos.values() for w in g.walls]
    return {
        key: RoomApplianceInputs(
            space=space(name),
            geometry=geo,
            openings=[],
            furniture=[],
            sizes=SIZES,
            storey_walls=walls,
        )
        for key, (name, geo) in geos.items()
    }


def plan(indoor=(INDOOR,), existing=(), answers=None, shared=False, balcony=True):
    return plan_outdoor_units(
        OutdoorInputs(
            indoor=list(indoor),
            existing=list(existing),
            rooms=rooms(balcony),
            answers=answers or {},
            room_keywords=KEYWORDS,
            shared=shared,
        ),
        rules=SNAPSHOT.appliance_rules,
        furniture_rules=SNAPSHOT.furniture_rules,
        params=PARAMS,
    )


def test_each_indoor_unit_gets_a_linked_outdoor_unit_on_the_balcony():
    second = IndoorUnit("P:DH2", P, (2.0, 2.9, 2.2))
    result = plan([INDOOR, second])
    assert {u.key: u.space_id for u in result.units} == {"DN:P:DH1": B, "DN:P:DH2": B}
    assert result.links == {"DN:P:DH1": ["P:DH1"], "DN:P:DH2": ["P:DH2"]}
    assert all(u.height_m == 0.4 and not u.outside for u in result.units)
    assert result.unplaced == {}


def test_outside_wall_when_engineer_chose_facade():
    (unit,) = plan(answers=OUTSIDE).units
    assert (unit.rule_id, unit.outside, unit.space_id) == ("DTB-DN-MAT-NGOAI", True, P)
    assert unit.y_m == -0.2  # mặt ngoài của tường gần dàn lạnh nhất, nằm ngoài phòng


def test_no_balcony_is_reported_not_guessed():
    result = plan(balcony=False)
    assert result.units == [] and "ban công" in result.unplaced["DN:P:DH1"]


def test_multi_split_shares_one_outdoor_unit():
    second = IndoorUnit("Q:DH1", P, (0.1, 1.0, 2.2))
    result = plan([INDOOR, second], shared=True)
    assert [u.key for u in result.units] == ["DN:nha"]
    assert result.links == {"DN:nha": ["P:DH1", "Q:DH1"]}


def test_existing_outdoor_units_are_used_first():
    near = ExistingOutdoor("E1", (2.0, -1.0, 0.4))
    assert plan(existing=[near]).units == []
    assert plan(existing=[near]).links == {"E1": ["P:DH1"]}
    other = IndoorUnit("P:DH2", P, (0.0, 1.0, 2.2))
    chosen = ExistingOutdoor("E2", (9.0, 9.0, 0.4), linked=("P:DH1",))  # kỹ sư đã nối
    links = pair_existing([INDOOR, other], [near, chosen], shared=False)
    assert links == {"E1": ["P:DH2"], "E2": ["P:DH1"]}
