"""F038 — tính toán chiếu sáng theo phương pháp quang thông (``engines/lighting/lumen.py``)."""

from __future__ import annotations

import math

import pytest

from contracts.common import BBox3, ErrorCode, Point3
from contracts.project import Space, SpaceGeometry
from database.playbook_store import build_snapshot
from engines.lighting.lumen import (
    compute_room_lighting,
    grid_shape,
    match_standard,
    utilization_factor,
)
from engines.textmatch import matches_any, normalize
from tests.support.playbook_fixture import playbook_tables


@pytest.fixture(scope="module")
def snap():
    return build_snapshot(playbook_tables())


def room(name, w=5.0, d=4.0, ceiling=3.0, long_name=None):
    space = Space(
        space_id="S" * 22,
        name=name,
        long_name=long_name,
        storey_id="T" * 22,
        space_type=None,
        area_m2=w * d,
        bbox=BBox3(min=Point3(x=0, y=0, z=0), max=Point3(x=w, y=d, z=ceiling)),
    )
    geometry = SpaceGeometry(
        space_id=space.space_id,
        footprint=[
            Point3(x=0, y=0, z=0),
            Point3(x=w, y=0, z=0),
            Point3(x=w, y=d, z=0),
            Point3(x=0, y=d, z=0),
        ],
        floor_z_m=0.0,
        ceiling_z_m=ceiling,
        slab_above_bottom_z_m=ceiling,
        walls=[],
    )
    return space, geometry


def calc(snap, space, geometry):
    return compute_room_lighting(
        space, geometry, snap.lighting_standards, snap.luminaires, snap.utilization_factors
    )


def test_text_match_by_word_without_accents():
    assert normalize("BẾP + ĂN") == "bep an"
    assert matches_any(["an"], "BẾP + ĂN")
    assert not matches_any(["an"], "BAN CÔNG")  # 'an' không khớp một phần từ 'ban'
    assert matches_any(["ban cong"], "12", "BAN CÔNG")


def test_standard_by_room_name_and_default(snap):
    assert match_standard(room("P. NGỦ 01")[0], snap.lighting_standards).standard_id == "CS-NGU"
    assert match_standard(room("BẾP + ĂN")[0], snap.lighting_standards).standard_id == "CS-BEP"
    assert (
        match_standard(room("24", long_name="wc")[0], snap.lighting_standards).standard_id
        == "CS-WC"
    )
    assert match_standard(room("Kho lạ")[0], snap.lighting_standards).standard_id == "CS-MAC-DINH"


def test_utilization_interpolates_and_clamps(snap):
    u, inside = utilization_factor(snap.utilization_factors, "truc_tiep_rong", 1.25)
    assert inside and u == pytest.approx(0.63)
    u, inside = utilization_factor(snap.utilization_factors, "truc_tiep_rong", 0.3)
    assert not inside and u == 0.43
    assert utilization_factor(snap.utilization_factors, "khong_co", 1.0) is None


def test_grid_shape_balances_spacing():
    assert grid_shape(1, 3, 3) == (1, 1)
    assert grid_shape(4, 5, 4) == (2, 2)
    assert grid_shape(6, 6, 3) == (3, 2)


def test_living_room_lumen_method(snap):
    space, geometry = room("PHÒNG KHÁCH", 5.0, 4.0, 3.0)
    result = calc(snap, space, geometry)
    h = 3.0 - 0.75
    k = 20 / (h * 9)
    assert result.room_index == pytest.approx(round(k, 3))
    u = utilization_factor(snap.utilization_factors, "truc_tiep_rong", k)[0]
    expected = math.ceil(150 * 20 / (u * 0.8 * 1200))
    assert result.standard_id == "CS-KHACH" and result.luminaire_id == "DEN-DL-12W"
    assert result.luminaire_count >= expected
    assert result.achieved_lux >= 150
    assert result.power_w == result.luminaire_count * 12
    assert len(result.points) == result.luminaire_count
    assert all(0 < p.x < 5 and 0 < p.y < 4 and p.z == 3.0 for p in result.points)
    assert not [i for i in result.issues if i.code == ErrorCode.LIGHTING_BELOW_TARGET]
    assert result.rule_ids == ["CS-KHACH", "DEN-DL-12W"]
    # tất định
    assert calc(snap, space, geometry) == result


def test_no_lighting_room_and_lpd_warning(snap):
    space, geometry = room("BỂ", 1.5, 1.5)
    result = calc(snap, space, geometry)
    assert result.luminaire_count == 0 and result.points == []
    # LPD rất thấp → cảnh báo vượt LPD
    tables = playbook_tables()
    for row in tables["tieu_chuan_chieu_sang"]:
        row["mat_do_cong_suat_max_w_m2"] = 1
    tight = build_snapshot(tables)
    space, geometry = room("P. NGỦ", 4, 3.5)
    codes = {i.code for i in calc(tight, space, geometry).issues}
    assert ErrorCode.LIGHTING_LPD_EXCEEDED in codes
    assert ErrorCode.PLAYBOOK_UNVERIFIED in codes  # số liệu giả định 'Cần xác minh'


def test_missing_playbook_data_is_reported(snap):
    space, geometry = room("PHÒNG KHÁCH")
    result = compute_room_lighting(space, geometry, [], snap.luminaires, snap.utilization_factors)
    assert [i.code for i in result.issues] == [ErrorCode.PLAYBOOK_MISSING_DATA]
    assert result.luminaire_count == 0
    result = compute_room_lighting(space, geometry, snap.lighting_standards, snap.luminaires, [])
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert result.issues[0].data["table"] == "he_so_su_dung_den"


def test_l_shaped_room_drops_points_outside(snap):
    space, _ = room("PHÒNG KHÁCH", 6, 6)
    geometry = SpaceGeometry(
        space_id=space.space_id,
        footprint=[
            Point3(x=0, y=0, z=0),
            Point3(x=6, y=0, z=0),
            Point3(x=6, y=2, z=0),
            Point3(x=2, y=2, z=0),
            Point3(x=2, y=6, z=0),
            Point3(x=0, y=6, z=0),
        ],
        floor_z_m=0.0,
        ceiling_z_m=3.0,
        slab_above_bottom_z_m=3.0,
        walls=[],
    )
    result = calc(snap, space, geometry)
    assert result.area_m2 == pytest.approx(20.0)
    assert all(not (p.x > 2.05 and p.y > 2.05) for p in result.points)
