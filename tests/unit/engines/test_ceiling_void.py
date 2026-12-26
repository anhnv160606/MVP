"""M19 — engine đèn, máy gắn trần và bộ kiểm tra với phòng có thông tầng."""

from __future__ import annotations

import pytest
from shapely.geometry import Point, Polygon

from contracts.common import ErrorCode, Point3
from contracts.project import CeilingZone
from database.playbook_store import build_snapshot
from engines.ceiling import ceiling_host
from engines.lighting.lumen import compute_room_lighting
from engines.validation.placements import has_errors, reference_z, validate_placements
from tests.support.playbook_fixture import playbook_tables
from tests.unit.engines.test_lighting import room
from tests.unit.engines.test_placements import CEIL, GEOMETRY, RULES, SPACE, device, inputs

ROOF = "R" * 22


def zone(kind, x0, y0, x1, y1, z, host):
    return CeilingZone(
        kind=kind,
        outline=[Point3(x=x, y=y, z=z or 0) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))],
        area_m2=(x1 - x0) * (y1 - y0),
        bottom_z_m=z,
        host_id=host,
    )


@pytest.fixture(scope="module")
def snap():
    return build_snapshot(playbook_tables())


def light(snap, zones, clearance=0.3):
    space, geometry = room("PHÒNG KHÁCH", 6.0, 4.0, 3.0)
    geometry = geometry.model_copy(update={"ceiling_zones": zones})
    return compute_room_lighting(
        space,
        geometry,
        snap.lighting_standards,
        snap.luminaires,
        snap.utilization_factors,
        partition_clearance_m=clearance,
    )


def codes(result):
    return {i.code for i in result.issues}


def test_lights_stay_under_the_ceiling_and_the_void_is_reported(snap):
    void = zone("thong_tang", 0, 1.5, 6, 4, 6.5, ROOF)
    result = light(snap, [zone("tran", 0, 0, 6, 1.5, 3.1, CEIL), void])
    assert result.points and all(p.y <= 1.2 + 1e-6 and p.z == 3.1 for p in result.points)
    assert (result.area_m2, result.void_area_m2) == (9.0, 15.0)
    assert result.achieved_lux >= result.required_lux  # chỉ tính trên phần có trần
    issue = next(i for i in result.issues if i.code == ErrorCode.LIGHTING_VOID_UNLIT)
    assert "15.0 m² thông tầng" in issue.message


def test_room_entirely_open_gets_no_light(snap):
    result = light(snap, [zone("thong_tang", 0, 0, 6, 4, 6.5, ROOF)])
    assert result.points == [] and codes(result) == {ErrorCode.LIGHTING_VOID_UNLIT}
    sky = light(snap, [zone("ho_troi", 0, 0, 6, 4, None, None)])
    assert sky.points == [] and codes(sky) == {ErrorCode.GEOMETRY_MISSING}


def test_full_ceiling_gives_the_same_lights_as_before(snap):
    with_zone = light(snap, [zone("tran", 0, 0, 6, 4, 3.0, CEIL)])
    assert with_zone == light(snap, [])


def with_void():
    zones = [
        zone("tran", 0, 0, 4, 1, 2.6, CEIL),
        zone("thong_tang", 0, 1, 2, 3, 6.0, ROOF),
        zone("ho_troi", 2, 1, 4, 3, None, None),
    ]
    data = inputs()
    data.geometries = {SPACE: GEOMETRY.model_copy(update={"ceiling_zones": zones})}
    data.ceiling_hosts = {SPACE: {CEIL, ROOF}}
    return data


def check(x, y, z, host=CEIL, locked=()):
    lamp = device("l1", "light", x, y, z, host=host)
    lamp = lamp.model_copy(
        update={"meta": lamp.meta.model_copy(update={"locked_fields": list(locked)})}
    )
    issues = validate_placements([lamp], with_void())
    return [i.data["check"] for i in issues if i.code == ErrorCode.PLACEMENT_INVALID], issues


def test_device_floating_in_the_void_is_an_error_even_from_the_engineer():
    assert check(1, 0.5, 2.6)[0] == []
    assert check(1, 2, 2.6)[0] == ["ceiling"]
    found, issues = check(1, 2, 2.6, locked=["position_m"])
    assert found == ["ceiling"] and has_errors(issues)
    assert check(3, 2, 2.6)[0] == ["ceiling"]  # hở trời


def test_device_on_the_real_roof_of_the_void_is_accepted():
    assert check(1, 2, 6.0, host=ROOF)[0] == []
    geometry = with_void().geometries[SPACE]
    assert reference_z(RULES[2], geometry, (1, 2)) == 6.0
    assert reference_z(RULES[2], geometry) == 2.6
    assert ceiling_host(geometry, {CEIL, ROOF}, 1, 2) == ROOF
    assert ceiling_host(geometry, {CEIL, ROOF}, 3, 2) is None


def test_ceiling_fan_moves_under_the_slab(monkeypatch):
    from tests.unit.engines import test_appliance_plan as appliance

    base = appliance.geometry()
    zones = [
        zone("tran", 0, 0, 4, 1, 2.7, CEIL),
        zone("thong_tang", 0, 1, 4, 3, 6.0, ROOF),
    ]
    monkeypatch.setattr(
        appliance, "geometry", lambda: base.model_copy(update={"ceiling_zones": zones})
    )
    (fan,) = appliance.plan(appliance.FAN).appliances
    assert fan.mounting == "tran" and fan.y_m < 1 and fan.height_m == 2.7
    whole = [zone("thong_tang", 0, 0, 4, 3, 6.0, ROOF)]
    monkeypatch.setattr(
        appliance, "geometry", lambda: base.model_copy(update={"ceiling_zones": whole})
    )
    result = appliance.plan(appliance.FAN)
    assert not [a for a in result.appliances if a.mounting == "tran"]


@pytest.mark.parametrize("notch_y", [1.9, 1.99, 2.0, 2.01, 2.05, 2.4])
def test_lights_of_an_l_shaped_hall_keep_clear_of_its_edges(snap, notch_y):
    """Hành lang chữ L quanh thông tầng: tâm ô lưới lọt qua mép vài mm phải dời vào, không treo ngoài sàn."""
    space, geometry = room("HÀNH LANG", 8.0, 4.0, 3.0)
    outline = [(0, 0), (8, 0), (8, 4), (3, 4), (3, notch_y), (0, notch_y)]
    geometry = geometry.model_copy(
        update={"footprint": [Point3(x=x, y=y, z=0) for x, y in outline]}
    )
    args = (snap.lighting_standards, snap.luminaires, snap.utilization_factors)
    result = compute_room_lighting(space, geometry, *args, partition_clearance_m=0.3)
    shape = Polygon(outline)
    assert result.points and result.achieved_lux >= result.required_lux
    for lamp in result.points:
        at = Point(lamp.x, lamp.y)
        assert shape.contains(at) and shape.exterior.distance(at) >= 0.3 - 1e-3


def test_narrow_hall_still_gets_lights(snap):
    space, geometry = room("HÀNH LANG", 4.0, 0.5, 3.0)
    args = (snap.lighting_standards, snap.luminaires, snap.utilization_factors)
    result = compute_room_lighting(space, geometry, *args, partition_clearance_m=0.3)
    assert result.points and all(p.y == 0.25 for p in result.points)
