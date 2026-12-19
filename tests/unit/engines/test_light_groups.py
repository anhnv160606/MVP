"""M14 — chọn đèn theo trần, phòng không vuông, tránh vách, chia nhóm công tắc (§10.14)."""

from __future__ import annotations

import math

from shapely.geometry import Point, Polygon

from contracts.common import Point3
from database.playbook_store import build_snapshot
from engines.lighting.groups import group_lights
from engines.lighting.lumen import compute_room_lighting
from tests.support.playbook_fixture import one_run_tables
from tests.unit.engines.test_appliance_plan import opening
from tests.unit.engines.test_device_slots import wall
from tests.unit.engines.test_lighting import room
from tests.unit.engines.test_outlet_plan import geometry

SNAPSHOT = build_snapshot(one_run_tables())


def compute(space, geo, **extra):
    return compute_room_lighting(
        space,
        geo,
        SNAPSHOT.lighting_standards,
        SNAPSHOT.luminaires,
        SNAPSHOT.utilization_factors,
        **extra,
    )


def ceiling(name):
    return next(c for c in SNAPSHOT.ceiling_luminaires if c.ceiling_type == name)


def grid(columns, rows):
    return [Point3(x=0.5 + i, y=0.5 + j, z=3) for j in range(rows) for i in range(columns)]


def test_few_lights_make_one_group():
    assert group_lights(grid(3, 2), geometry(), [], 6) == [[0, 1, 2, 3, 4, 5]]
    assert group_lights([], geometry(), [], 6) == []


def test_many_lights_split_in_rows_parallel_to_the_window():
    below = opening("window", 1.0, -0.2, 3.0, 0.0, 0.9, 2.2)  # cửa sổ ở tường dưới (song song x)
    below = below.model_copy(update={"host_wall_id": "A" * 22})
    assert group_lights(grid(4, 3), geometry(), [below], 4) == [
        [0, 1, 2, 3],
        [4, 5, 6, 7],
        [8, 9, 10, 11],
    ]
    right = opening("window", 4.0, 0.5, 4.2, 2.5, 0.9, 2.2)  # cửa sổ ở tường phải (song song y)
    right = right.model_copy(update={"host_wall_id": "B" * 22})
    groups = group_lights(grid(4, 3), geometry(), [right], 4)
    assert groups == [[0, 4, 8], [1, 5, 9], [2, 6, 10], [3, 7, 11]] or groups == [
        [3, 7, 11],
        [2, 6, 10],
        [1, 5, 9],
        [0, 4, 8],
    ]


def test_neighbour_rows_are_merged_up_to_the_limit():
    groups = group_lights(grid(3, 3), geometry(), [], 6)
    assert sorted(len(g) for g in groups) == [3, 6]


def test_ceiling_type_selects_luminaire():
    space, geo = room("Phòng khách")
    assert compute(space, geo).luminaire_id == "DEN-DL-12W"  # chưa trả lời → đèn mặc định phòng
    concrete = compute(space, geo, ceiling_rule=ceiling("be_tong"))
    assert concrete.luminaire_id == "DEN-OP-18W"
    plaster = compute(space, geo, ceiling_rule=ceiling("thach_cao_phang"))
    assert plaster.luminaire_id == "DEN-DL-12W"


def test_l_shaped_room_gets_enough_lights_inside():
    space, geo = room("Phòng khách", w=6, d=6)
    corners = ((0, 0), (6, 0), (6, 2.5), (2.5, 2.5), (2.5, 6), (0, 6))
    geo = geo.model_copy(update={"footprint": [Point3(x=x, y=y, z=0) for x, y in corners]})
    result = compute(space, geo)
    shape = Polygon(corners)
    assert all(shape.covers(Point(p.x, p.y)) for p in result.points)
    assert len(result.points) == result.luminaire_count > 0
    assert result.achieved_lux is not None and result.achieved_lux >= result.required_lux


def test_lights_keep_clear_of_partitions():
    space, geo = room("Phòng khách")
    free = compute(space, geo).points
    x = free[0].x
    partition = wall("P", (x, 0), (x, 4))  # vách đúng hàng đèn đầu tiên
    moved = compute(space, geo, partitions=[partition], partition_clearance_m=0.3)
    limit = partition.thickness_m / 2 + 0.3
    assert moved.points and all(abs(p.x - x) >= limit - 1e-6 for p in moved.points)
    assert not math.isclose(moved.points[0].x, x)
