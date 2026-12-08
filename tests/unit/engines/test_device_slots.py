"""F040 — slot ứng viên tất định (``engines/devices/slots.py``)."""

from __future__ import annotations

import pytest

from contracts.common import BBox3, Point3
from contracts.project import Opening, SpaceGeometry, WallFace
from database.playbook_store import build_snapshot
from engines.devices.slots import (
    faces_room,
    layout_parameters,
    opening_labels,
    outlet_slots,
    parse_wall_ref,
    switch_slots,
    wall_point,
)
from tests.support.playbook_fixture import playbook_tables

PARAMS = {
    "BO_TRI_CONG_TAC_CACH_MEP_CUA_M": 0.2,
    "BO_TRI_O_CAM_BUOC_M": 1.5,
    "BO_TRI_CACH_GOC_M": 0.3,
}


def wall(gid, a, b):
    return WallFace(
        wall_id=gid * 22,
        start=Point3(x=a[0], y=a[1], z=0),
        end=Point3(x=b[0], y=b[1], z=0),
        thickness_m=0.2,
        height_m=3,
        is_external=False,
        openings=[],
    )


def room():
    # tường đặt ở tim (ngoài mặt bằng 0,1 m), tường A dài hơn phòng (chạy sang phòng bên)
    return SpaceGeometry(
        space_id="S" * 22,
        footprint=[Point3(x=x, y=y, z=0) for x, y in ((0, 0), (4, 0), (4, 3), (0, 3))],
        floor_z_m=0.0,
        ceiling_z_m=3.0,
        slab_above_bottom_z_m=3.0,
        walls=[wall("A", (0, -0.1), (8, -0.1)), wall("B", (4.1, 0), (4.1, 3))],
    )


def door(lo, hi):
    return Opening(
        element_id="D" * 22,
        kind="door",
        host_wall_id="A" * 22,
        bbox=BBox3(min=Point3(x=lo, y=-0.2, z=0), max=Point3(x=hi, y=0, z=2.1)),
    )


def test_layout_parameters_from_playbook_and_missing():
    snapshot = build_snapshot(playbook_tables())
    values, missing = layout_parameters(snapshot.parameters)
    assert values == PARAMS and missing == []
    assert layout_parameters({})[1] == list(PARAMS)


def test_switch_slots_beside_door_and_outlets_avoid_door():
    geometry = room()
    openings = [door(1.0, 1.9)]
    assert opening_labels(geometry, openings)["D1"][1:] == ("W1", (1.0, 1.9))
    assert switch_slots(geometry, openings, PARAMS) == {"S1": "W1@0.80", "S2": "W1@2.10"}
    outlets = outlet_slots(geometry, openings, PARAMS, outlet_top_z=0.45)
    ats = [parse_wall_ref(v) for v in outlets.values()]
    # tường A: chỉ đoạn giáp phòng (x ≤ 4,3), tránh cửa ± 0,3 m
    assert all(at <= 4.3 and not 0.7 <= at <= 2.2 for label, at in ats if label == "W1")
    assert any(label == "W2" for label, _ in ats)
    assert not faces_room(geometry, geometry.walls[0], 7.0)


def test_wall_point_snaps_to_room_face():
    geometry = room()
    point = wall_point(geometry, geometry.walls[0], 3.0, 0.4)
    assert point == Point3(x=3.0, y=0.0, z=0.4)  # từ tim tường (y = -0,1) về mặt phòng
    with pytest.raises(ValueError):
        parse_wall_ref("O3")
