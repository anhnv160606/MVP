"""M27 — tường, cột, cửa, phòng so với số liệu rút từ IFC gốc (docs/dxf-import-plan.md §7)."""

from __future__ import annotations

import math

import ezdxf
import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from dxf_engine.recognize import recognize
from tests.unit.dxf_engine.conftest import SEPARATE, files
from tests.unit.dxf_engine.test_read import payload

TOL_M = 0.010


@pytest.fixture(scope="module")
def draft():
    return recognize(files("00_mat_bang_tong_hop.dxf"))[0]


def strip(wall) -> Polygon:  # noqa: ANN001
    line = LineString([wall.start, wall.end])
    return line.buffer(wall.thickness_m / 2, cap_style="flat")


def region(rings) -> Polygon:  # noqa: ANN001
    return unary_union([Polygon(r[0], r[1:]) for r in rings])


def smooth(geom, r: float):  # noqa: ANN001, ANN201
    return geom.buffer(r, join_style="mitre").buffer(-r, join_style="mitre")


def edges(geom, least: float = 0.1):  # noqa: ANN001, ANN201
    for g in getattr(geom, "geoms", [geom]):
        for ring in (g.exterior, *g.interiors):
            c = list(ring.coords)
            for a, b in zip(c, c[1:], strict=False):
                if math.dist(a, b) >= least:
                    yield LineString([a, b])


def worst_face_gap(faces, other) -> float:  # noqa: ANN001
    """Lệch lớn nhất từ các mặt tường này tới mặt tường kia; bỏ 30 mm sát góc (mẻ góc lớp trát)."""
    worst = 0.0
    boundary = other.boundary
    for e in edges(faces):
        n = max(2, int(e.length / 0.05))
        for k in range(n + 1):
            p = e.interpolate(0.03 + (e.length - 0.06) * k / n)
            worst = max(worst, boundary.distance(Point(p)))
    return worst


def test_wall_faces(draft, expected):
    for storey, truth in zip(draft.storeys, expected["storeys"], strict=True):
        gaps = unary_union([Polygon(o["rect"]).buffer(1e-3) for o in truth["openings"]])
        found = unary_union([strip(w) for w in storey.walls if not w.low]).difference(gaps)
        real = region(truth["walls"]).difference(gaps)
        # bỏ lớp trát 15 mm phủ mặt cột và khe 15 mm giữa hai lớp trát: không phải mặt tường
        real = smooth(smooth(real, -0.02), 0.02)
        found = smooth(found, 0.002)  # khe 0,1 mm giữa hai tường do làm tròn
        assert worst_face_gap(real, found) <= TOL_M, storey.name
        assert worst_face_gap(found, real) <= TOL_M, storey.name
        assert found.symmetric_difference(real).area < 0.01 * real.area


def test_walls_do_not_overlap_lengthwise(draft):
    for storey in draft.storeys:
        shapes = [strip(w) for w in storey.walls if not w.low]
        for i, a in enumerate(shapes):
            for b in shapes[i + 1 :]:
                assert a.intersection(b).area < 0.05 * min(a.area, b.area) + 0.01


def test_columns(draft, expected):
    for storey, truth in zip(draft.storeys, expected["storeys"], strict=True):
        assert len(storey.columns) == 10
        found = unary_union([Polygon(c.outline) for c in storey.columns])
        assert found.symmetric_difference(region(truth["columns"])).area < 1e-3


def test_openings(draft, expected):
    count = 0
    for storey, truth in zip(draft.storeys, expected["storeys"], strict=True):
        assert len(storey.openings) == len(truth["openings"])
        walls = {w.wall_key: w for w in storey.walls}
        for t in truth["openings"]:
            center = Polygon(t["rect"]).centroid
            o = min(
                storey.openings,
                key=lambda o: center.distance(LineString([o.start, o.end]).centroid),
            )
            line = LineString([o.start, o.end])
            assert (o.kind, o.tag) == (t["kind"], t["tag"])
            assert line.centroid.distance(center) <= TOL_M
            assert line.length == pytest.approx(t["width_m"], abs=TOL_M)
            assert o.height.value_m == pytest.approx(t["height_m"], abs=TOL_M)
            assert o.sill.value_m == pytest.approx(t["sill_m"], abs=TOL_M)
            assert o.hinge == t["hinge"]
            assert o.wall_key in walls
            if o.kind == "door":  # phía mở nằm bên trái hướng start → end
                x, y = t["opens_to"]
                (ax, ay), (bx, by) = o.start, o.end
                assert (bx - ax) * (y - ay) - (by - ay) * (x - ax) > 0
            count += 1
    assert count == 19


def test_rooms(draft, expected):
    count = 0
    for storey, truth in zip(draft.storeys, expected["storeys"], strict=True):
        named = [r for r in storey.rooms if r.name]
        assert len(named) == len(truth["rooms"])
        for t in truth["rooms"]:
            real = region(t["outline"])
            room = max(named, key=lambda r: Polygon(r.outline).intersection(real).area)
            assert room.name.upper() == t["name"]
            assert room.area_m2 == pytest.approx(t["area_m2"], rel=0.03), t["name"]
            count += 1
    assert count == 13


def test_unnamed_regions_are_warned(draft):
    codes = {i.code for i in draft.issues}
    assert not draft.blocked
    assert {"ROOM_UNNAMED", "ROOM_JOINED", "WALL_NOT_STRAIGHT"} == codes
    hall = [i for i in draft.issues if i.code == "ROOM_UNNAMED" and i.storey_key == "s1"]
    assert len(hall) == 2 and all(i.at for i in hall)


def test_void_is_taken_out_of_the_surrounding_region(draft):
    """Hành lang tầng 2 bao quanh thông tầng phòng khách: chỉ còn phần có sàn."""
    [corridor] = [r for r in draft.storeys[1].rooms if not r.name]
    [slab] = draft.storeys[1].slabs
    floor = Polygon(slab.outline, slab.holes)
    region_ = Polygon(corridor.outline, corridor.holes)
    assert region_.area == pytest.approx(15.66, abs=0.1)
    assert region_.difference(floor.buffer(1e-3)).area < 0.01


def test_separate_files_give_the_same_draft(draft):
    other = recognize(files(*SEPARATE))[0]

    def shape(d):  # noqa: ANN001, ANN202
        return [
            (len(s.walls), [(o.tag, o.hinge) for o in s.openings],
             [(r.name, round(r.area_m2, 1)) for r in s.rooms])
            for s in d.storeys
        ]  # fmt: skip

    assert shape(other) == shape(draft)


# --- bản vẽ nhỏ dựng trong test -----------------------------------------------------------------


def house(separator: bool = True, names=("PHÒNG KHÁCH", "BẾP"), stray_door: bool = False):
    """Nhà 8 × 4 m tường 200, một cửa rộng 900 trên tường dưới, hai phòng ngăn bằng nét rời."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for tag, a, b in (("1", (0, -2000), (0, 6000)), ("A", (-2000, 0), (9000, 0))):
        msp.add_line(a, b, dxfattribs={"layer": "A-TRUC"})
        msp.add_text(tag, height=200, dxfattribs={"layer": "A-TRUC"}).set_placement(a)
    msp.add_text("MẶT BẰNG TẦNG 1", height=400).set_placement((0, -3000))
    outer = [(-100, -100), (1000, -100), (1000, 100), (100, 100), (100, 3900), (7900, 3900),
             (7900, 100), (1900, 100), (1900, -100), (8100, -100), (8100, 4100), (-100, 4100)]  # fmt: skip
    msp.add_lwpolyline(outer, close=True, dxfattribs={"layer": "A-TUONG"})
    if separator:
        msp.add_line((4000, 50), (4000, 3950), dxfattribs={"layer": "A-RANH-PHONG"})
    for x, name in zip((2000, 6000), names, strict=True):
        if name:
            msp.add_text(name, height=200, dxfattribs={"layer": "A-TEN-PHONG"}).set_placement(
                (x, 2000)
            )
    msp.add_arc((1000, 100), 900, 0, 90, dxfattribs={"layer": "A-CUA-DI"})
    if stray_door:
        msp.add_arc((2000, 2000), 900, 0, 90, dxfattribs={"layer": "A-CUA-DI"})
    return doc


def test_missing_separator_is_an_error_not_a_guess():
    split = recognize(payload(house()))[0]
    assert [(r.name, r.area_m2) for r in split.storeys[0].rooms] == [
        ("PHÒNG KHÁCH", pytest.approx(14.82)),
        ("BẾP", pytest.approx(14.82)),
    ]
    assert not split.blocked
    merged = recognize(payload(house(separator=False)))[0]
    assert [r.name for r in merged.storeys[0].rooms] == [""]
    [issue] = [i for i in merged.issues if i.severity == "error"]
    assert issue.code == "ROOM_MULTIPLE_NAMES"
    assert "PHÒNG KHÁCH, BẾP" in issue.message and "A-RANH-PHONG" in issue.message


def test_unnamed_room_and_door_off_the_wall_are_warned():
    draft = recognize(payload(house(names=("PHÒNG KHÁCH", ""))))[0]
    assert [i.code for i in draft.issues] == ["ROOM_UNNAMED"]
    draft = recognize(payload(house(stray_door=True)))[0]
    assert [i.code for i in draft.issues] == ["OPENING_NOT_ON_WALL"]
    assert [bool(o.wall_key) for o in draft.storeys[0].openings] == [True, False]


def test_loose_arc_door_uses_assumed_height():
    [door] = recognize(payload(house()))[0].storeys[0].openings
    assert door.hinge == "left" and door.wall_key
    assert (door.start, door.end) == ((1.0, 0.0), (1.9, 0.0))
    assert (door.height.value_m, door.height.source) == (2.2, "assumed")
