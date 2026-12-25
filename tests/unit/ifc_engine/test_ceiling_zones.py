"""M19 — chia mặt bằng phòng theo mặt che phía trên (``ifc_engine/ceiling.py``)."""

from __future__ import annotations

from pathlib import Path

import numpy
import pytest

from ifc_engine.ceiling import CoverMesh, ceiling_zones
from ifc_engine.reader import BuildingReader

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
ROOM = [(0.0, 0.0), (6.0, 0.0), (6.0, 4.0), (0.0, 4.0)]


def plate(host, *rects, z, z_right=None):
    """Mặt che ghép từ các hình chữ nhật (x0, y0, x1, y1); ``z_right`` khác z → mặt nghiêng theo x."""
    vertices, faces = [], []
    for x0, y0, x1, y1 in rects:
        n = len(vertices)
        right = z if z_right is None else z_right
        vertices += [(x0, y0, z), (x1, y0, right), (x1, y1, right), (x0, y1, z)]
        faces += [(n, n + 1, n + 2), (n, n + 2, n + 3)]
    return CoverMesh(host * 22, numpy.array(vertices, dtype=float), numpy.array(faces))


def zones(*covers, levels=(0.0, 3.3), min_void=0.0, top=3.0):
    return ceiling_zones(ROOM, 0.0, top, covers, levels, min_void)


def kinds(result):
    return [
        (z.kind, None if z.bottom_z_m is None else round(z.bottom_z_m, 3), round(z.area_m2, 1))
        for z in result
    ]


def test_partial_slab_leaves_a_void_up_to_the_roof():
    result = zones(plate("S", (0, 0, 6, 1), z=3.13), plate("M", (-1, -1, 7, 5), z=6.48))
    assert kinds(result) == [("tran", 3.13, 6.0), ("thong_tang", 6.48, 18.0)]
    assert [z.host_id for z in result] == ["S" * 22, "M" * 22]


def test_open_to_the_sky_without_anything_above():
    assert kinds(zones(plate("S", (0, 0, 6, 1), z=3.13))) == [
        ("tran", 3.13, 6.0),
        ("ho_troi", None, 18.0),
    ]


def test_hole_inside_the_slab_and_small_hole_below_the_threshold():
    slab = plate(
        "S", (0, 0, 2, 4), (3, 0, 6, 4), (2, 0, 3, 1.5), (2, 2.2, 3, 4), z=3.13
    )  # lỗ 0,7 m²
    roof = plate("M", (0, 0, 6, 4), z=6.48)
    found = zones(slab, roof)
    assert kinds(found) == [("tran", 3.13, 23.3), ("thong_tang", 6.48, 0.7)]
    assert len(found[0].holes) == 1 and not found[0].contains(2.5, 1.8)
    assert kinds(zones(slab, roof, min_void=1.0)) == [("tran", 3.13, 24.0)]


def test_gap_along_the_wall_is_not_a_void():
    ceiling = plate("C", (0.08, 0.08, 5.92, 3.92), z=2.8)
    assert kinds(zones(ceiling, plate("M", (0, 0, 6, 4), z=6.48))) == [("tran", 2.8, 24.0)]


def test_high_roof_without_a_storey_between_is_still_the_ceiling():
    """Tầng trên cùng: mái cao nhưng không có sàn phòng nào ở giữa; nhà lệch tầng: sàn cạnh thấp hơn trần."""
    assert kinds(zones(plate("M", (0, 0, 6, 4), z=4.5), levels=(0.0,))) == [("tran", 4.5, 24.0)]
    assert kinds(zones(plate("M", (0, 0, 6, 4), z=2.9), levels=(0.0, 1.5, 3.0))) == [
        ("tran", 2.9, 24.0)
    ]


def test_sloped_roof_is_measured_over_the_room_only():
    """Mái dốc có mép ngoài phòng thấp hơn trần: trần vẫn là mặt che gần nhất."""
    roof = plate("M", (-4, 0, 6, 4), z=1.0, z_right=6.0)  # tại x = 0 cao 3,0 m
    assert kinds(zones(roof, plate("C", (0, 0, 6, 4), z=2.6))) == [("tran", 2.6, 24.0)]
    assert zones(roof)[0].bottom_z_m == pytest.approx(3.0)


@pytest.fixture(scope="module")
def ctr():
    return BuildingReader(FIXTURES / "ctr_tran_gia_hop_ky_thuat.ifc", "m" * 64)


def test_ctr_living_room_void(ctr):
    """PHÒNG KHÁCH: sàn tầng 2 (trần thạch cao 2,8 m) che một dải, còn lại mở lên sàn mái."""
    rooms = {s.long_name: s for s in ctr.spaces() if s.bbox.min.z < 1}
    living = ctr.space_geometry(rooms["PHÒNG KHÁCH"].space_id)
    assert kinds(living.ceiling_zones) == [("tran", 2.8, 6.0), ("thong_tang", 6.48, 16.9)]
    assert living.ceiling_at(-7.0, -2.5).kind == "thong_tang"
    assert living.ceiling_z_at(-7.0, -4.7) == pytest.approx(2.8)
    kitchen = ctr.space_geometry(rooms["BẾP + ĂN"].space_id)
    assert [z.kind for z in kitchen.ceiling_zones] == ["tran"]


def test_sample_house_ceiling_wins_over_the_curved_roof():
    reader = BuildingReader(FIXTURES / "Ifc4_SampleHouse.ifc", "m" * 64)
    for space in reader.spaces():
        if space.bbox.min.z < 1:
            zone = reader.space_geometry(space.space_id).ceiling_zones
            assert [(z.kind, round(z.bottom_z_m, 3)) for z in zone] == [("tran", 2.2)]
