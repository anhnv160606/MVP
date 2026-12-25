"""M30 — thang, thông tầng, dầm, nội thất, trần từ DXF mẫu và hình vẽ nhỏ dựng tay."""

from __future__ import annotations

import pytest
from shapely.geometry import Point, Polygon, box

from contracts.building_draft import DxfConfirmation
from dxf_engine.details import beam_depths, flights, furniture_group
from dxf_engine.heights import apply_confirmation, value_table
from dxf_engine.reading import DxfError, Text
from dxf_engine.recognize import recognize
from tests.unit.dxf_engine.conftest import files


@pytest.fixture(scope="module")
def draft():
    return recognize(files("00_mat_bang_tong_hop.dxf"))[0]


def confirm(draft, **values):  # noqa: ANN001, ANN003
    base = {v.key: v.value_m for v in value_table(draft) if v.value_m is not None}
    return apply_confirmation(draft, DxfConfirmation(values={**base, **values}))


def test_stairs_rise_to_the_floor_they_serve(draft):
    porch, main = draft.storeys[0].stairs
    # bậc thềm: 3 bậc 150 từ sân lên sàn tầng 1
    assert [t.top_m for t in porch.treads] == pytest.approx([-0.3, -0.15])
    # thang chính: 19 bậc lên tầng 2, bậc cuối là sàn
    assert len(main.treads) == 18
    assert main.rise_m == pytest.approx(3.3 / 19, abs=1e-3)
    assert main.treads[-1].top_m == pytest.approx(3.3 - main.rise_m, abs=2e-3)
    first, last = (Polygon(main.treads[i].outline).centroid.x for i in (0, -1))
    assert first < last
    assert not draft.storeys[1].stairs  # "XUỐNG": đã vẽ ở tầng 1


def test_flight_without_label_or_direction_is_not_guessed():
    steps = [box(i * 0.25, 0, (i + 1) * 0.25, 1) for i in range(4)]
    assert flights(steps, [], [], [], 3.3) == ([], 1)
    [flight], unclear = flights(steps[:2], steps[2:], [], [], 3.0)
    assert unclear == 0 and [t for _, t in flight.treads] == pytest.approx([0.6, 1.2, 1.8, 2.4])


def test_living_room_void_and_shaft_are_holes_in_the_slab(draft):
    [slab] = draft.storeys[1].slabs
    holes = sorted((Polygon(h) for h in slab.holes), key=lambda h: h.area)
    assert [h.area for h in holes] == pytest.approx([0.15, 17.04], abs=0.05)
    shaft = next(r for r in draft.storeys[0].rooms if r.name == "HỘP KỸ THUẬT")
    assert holes[0].centroid.distance(Polygon(shaft.outline).centroid) < 0.05


def test_beams_take_the_written_section(draft):
    first, second, roof = draft.storeys
    assert len(first.beams) == 18 and len(second.beams) == 14 and not roof.beams
    written = [b.depth.value_m for b in second.beams if b.depth.source == "drawing"]
    assert sorted(set(written)) == [0.35, 0.4]
    assert all(b.depth.source in ("drawing", "assumed") for b in first.beams)


def test_beam_without_any_section_is_assumed():
    [depth] = beam_depths([box(0, 0, 4, 0.2)], [])
    assert (depth.value_m, depth.source) == (0.4, "assumed")
    text = Text(layer="S-DAM", value="D220x500", at=(2.0, 0.1), height=0.1)
    [depth] = beam_depths([box(0, 0, 4, 0.2)], [text])
    assert (depth.value_m, depth.source) == (0.5, "drawing")


def test_furniture_keeps_names_and_gets_default_heights(draft):
    items = {f.name: f for f in draft.storeys[0].furniture}
    assert items["K Giường ngủ 18X20 5"].height.value_m == 0.5
    assert items["K Bếp Ga"].height.value_m == 0.85
    assert items["K-Tủ Quần Áo"].height.value_m == 2.2
    assert items["K-Lavabo 2"].kind == "sanitary"
    assert {f.height.source for f in items.values()} == {"assumed"}
    bedroom = next(r for r in draft.storeys[0].rooms if r.name == "P. NGỦ 01")
    bed = Polygon(items["K Giường ngủ 18X20 5"].outline)
    assert Polygon(bedroom.outline).buffer(0.05).contains(Point(bed.centroid))


@pytest.mark.parametrize(
    ("name", "group"),
    [
        ("K Tad đầu giường", "table"),
        ("TuLanh2Canh", "wardrobe"),
        ("K-Chậu rửa bát", "counter"),
        ("Bàn làm việc", "table"),
        ("PLM-ToiletNoHost", "other"),
    ],
)
def test_furniture_groups(name, group):
    assert furniture_group(name) == group


def test_ceiling_exists_only_when_the_engineer_gives_a_height(draft):
    bedroom = next(r for r in draft.storeys[0].rooms if r.name == "P. NGỦ 01")
    plain = confirm(draft)
    assert all(r.ceiling is None for s in plain.storeys for r in s.rooms)
    done = confirm(draft, **{f"{bedroom.room_key}.ceiling": 2.8, "s1.bed": 0.45})
    found = {r.room_key: r.ceiling.value_m for s in done.storeys for r in s.rooms if r.ceiling}
    assert found == {bedroom.room_key: 2.8}
    beds = [f.height for f in done.storeys[0].furniture if f.group == "bed"]
    assert beds and all((h.value_m, h.source) == (0.45, "engineer") for h in beds)
    with pytest.raises(DxfError, match="thấp hơn chiều cao tầng"):
        confirm(draft, **{f"{bedroom.room_key}.ceiling": 3.3})
