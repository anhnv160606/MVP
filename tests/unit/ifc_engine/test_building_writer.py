"""M28 — IFC4 dựng từ DXF mẫu, đọc lại bằng chính ``BuildingReader`` (không mở IFC gốc 56 MB)."""

from __future__ import annotations

import hashlib
import json
import math

import pytest
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from contracts.building_draft import DxfConfirmation
from contracts.common import ErrorCode
from database.playbook_store import build_snapshot
from dxf_engine.heights import apply_confirmation, value_table
from dxf_engine.recognize import recognize
from engines.devices.furniture import classify
from ifc_engine.building_writer import write_building
from ifc_engine.furniture import read_furniture
from ifc_engine.reader import BuildingReader
from ifc_engine.validator import validate_model
from tests.support.playbook_fixture import one_run_tables
from tests.unit.dxf_engine.conftest import DXF, files
from tests.unit.dxf_engine.test_read import payload
from tests.unit.dxf_engine.test_recognize import house, region, smooth, worst_face_gap
from tests.unit.phase1.test_placement_validate import make_service
from tools.phase0.ifc_upload import check_ifc_file
from tools.phase1.engine_run import EngineRun
from tools.phase1.room_tools import RoomTools

TOL_M = 0.010


@pytest.fixture(scope="module")
def draft():
    return recognize(files("00_mat_bang_tong_hop.dxf"))[0]


@pytest.fixture(scope="module")
def built(draft, tmp_path_factory):
    return write_building(draft, tmp_path_factory.mktemp("ifc") / "nha.ifc", "Nhà mẫu")


@pytest.fixture(scope="module")
def reader(built):
    return BuildingReader(built, hashlib.sha256(built.read_bytes()).hexdigest())


@pytest.fixture(scope="module")
def expected():
    return json.loads((DXF / "expected.json").read_text(encoding="utf-8"))


def test_file_passes_upload_check_and_validation(built, reader):
    assert check_ifc_file(built) is None
    ids = [
        e.GlobalId for e in reader.model.by_type("IfcElement") if not e.is_a("IfcOpeningElement")
    ]
    assert len(ids) == len(set(ids)) > 80
    report = validate_model(built, first_system_step_id=1, system_global_ids=ids)
    assert report.valid, report.system_errors[:5]
    assert reader.summary().space_count_by_type


def test_same_input_gives_same_bytes(draft, built, tmp_path):
    again = write_building(draft.model_copy(deep=True), tmp_path / "khac.ifc", "Nhà mẫu")
    assert again.read_bytes() == built.read_bytes()
    other = write_building(draft, tmp_path / "ten.ifc", "Nhà khác")
    assert other.read_bytes() != built.read_bytes()


def test_storeys(reader, expected):
    assert [(s.name, s.elevation_m) for s in reader.storeys()] == [
        (s["name"], pytest.approx(s["elevation_m"], abs=1e-4)) for s in expected["storeys"]
    ]


def test_wall_faces_match_the_original(reader, expected):
    levels = [s.storey_id for s in reader.storeys()]
    for storey_id, truth in zip(levels, expected["storeys"], strict=True):
        gaps = unary_union([Polygon(o["rect"]).buffer(1e-3) for o in truth["openings"]])
        real = smooth(smooth(region(truth["walls"]).difference(gaps), -0.02), 0.02)
        shapes = [
            LineString([a, b]).buffer(t / 2, cap_style="flat")
            for wall, a, b, t, *_rest, storey in reader.walls()
            if storey == storey_id and "lửng" not in wall.Name
        ]
        found = smooth(unary_union(shapes).difference(gaps), 0.002)
        assert worst_face_gap(real, found) <= TOL_M
        assert worst_face_gap(found, real) <= TOL_M


def test_openings_match_the_original(reader, expected):
    storeys = {s.storey_id: s for s in reader.storeys()}
    total = 0
    for storey, truth in zip(storeys.values(), expected["storeys"], strict=True):
        found = [
            o
            for o in reader.wall_openings([w[0].GlobalId for w in reader.walls()], -1, 20)
            if reader.storey_of(reader.model.by_guid(o.element_id)) == storey.storey_id
        ]
        assert len(found) == len(truth["openings"])
        for t in truth["openings"]:
            center = Polygon(t["rect"]).centroid
            o = min(found, key=lambda o: center.distance(middle(o.bbox)))
            assert middle(o.bbox).distance(center) <= TOL_M
            size = max(o.bbox.max.x - o.bbox.min.x, o.bbox.max.y - o.bbox.min.y)
            assert size == pytest.approx(t["width_m"], abs=TOL_M)
            assert o.bbox.max.z - o.bbox.min.z == pytest.approx(t["height_m"], abs=TOL_M)
            assert o.bbox.min.z - storey.elevation_m == pytest.approx(t["sill_m"], abs=TOL_M)
            if t["hinge"] in ("left", "right"):
                # nhìn theo hướng mở, bản lề trái thì tay nắm ở bên phải hướng mở
                away = (t["opens_to"][0] - center.x, t["opens_to"][1] - center.y)
                turn = o.handle_dir[0] * away[1] - o.handle_dir[1] * away[0]
                assert (turn > 0) == (t["hinge"] == "left"), t["tag"]
            total += 1
    assert total == 19


def middle(box) -> Point:  # noqa: ANN001
    return Point((box.min.x + box.max.x) / 2, (box.min.y + box.max.y) / 2)


def test_rooms_match_the_original(reader, expected):
    storeys = [s.storey_id for s in reader.storeys()]
    total = 0
    for storey_id, truth in zip(storeys, expected["storeys"], strict=True):
        spaces = reader.spaces(storey_id)
        assert sorted(s.long_name for s in spaces) == sorted(r["name"] for r in truth["rooms"])
        for t in truth["rooms"]:
            real = region(t["outline"])
            space = max(
                spaces,
                key=lambda s: (
                    Polygon(reader.footprint(reader.model.by_guid(s.space_id))[0])
                    .intersection(real)
                    .area
                ),
            )
            assert space.long_name == t["name"]
            assert space.area_m2 == pytest.approx(t["area_m2"], rel=0.03)
            total += 1
    assert total == 13


def test_every_room_has_walls_and_a_slab_above(reader):
    for space in reader.spaces():
        geometry = reader.space_geometry(space.space_id)
        if space.long_name != "BAN CÔNG":
            assert geometry.walls, space.long_name
            assert any(w.is_external is not None for w in geometry.walls)
        if space.long_name not in ("BAN CÔNG", "BỂ", "HỘP KỸ THUẬT"):
            assert geometry.slab_above_bottom_z_m is not None


def test_blocked_or_nameless_drafts_are_refused(tmp_path):
    merged = recognize(payload(house(separator=False)))[0]
    with pytest.raises(ValueError, match="lỗi nặng"):
        write_building(merged, tmp_path / "a.ifc", "x")
    nameless = recognize(payload(house(names=("", ""))))[0]
    with pytest.raises(ValueError, match="phòng nào có tên"):
        write_building(nameless, tmp_path / "a.ifc", "x")


def test_small_house_door_opens_inwards(tmp_path):
    draft = recognize(payload(house()))[0]
    reader = BuildingReader(write_building(draft, tmp_path / "a.ifc", "x"), "m" * 64)
    [door] = reader.model.by_type("IfcDoor")
    assert door.OperationType == "SINGLE_SWING_LEFT"
    assert math.isclose(door.OverallWidth, 0.9, abs_tol=1e-3)
    assert reader._handle_dir(door) == [1.0, 0.0]


def test_device_engines_finish_every_room(built):
    """Bốn engine đặt thiết bị chạy hết trên IFC dựng từ DXF; playbook lấy từ migration."""
    snapshot = build_snapshot(one_run_tables())
    reader = BuildingReader(built, "m" * 64, snapshot.object_rules)
    service = make_service(reader, snapshot=snapshot)
    result = EngineRun(RoomTools(service)).run()
    assert service.placement_validate(result.proposals).data.valid
    names = {s.space_id: s.long_name for s in service.spaces()}
    placed = {(names[p.space_id], p.device_type) for p in result.proposals}
    lived_in = {"PHÒNG KHÁCH", "BẾP + ĂN", "P. NGỦ 01", "P. NGỦ 02", "GIAN THỜ", "WC"}
    for name in lived_in:
        assert {(name, "light"), (name, "outlet"), (name, "switch")} <= placed
    unplaced = {n.space_id for n in result.notes if n.code == ErrorCode.REQUIREMENT_UNPLACED}
    assert {names[i] for i in unplaced} <= {"HỘP KỸ THUẬT"}


def test_details_are_written_with_names(reader):
    counts = {c: len(reader.model.by_type(c)) for c in ("IfcStair", "IfcBeam", "IfcCovering")}
    assert counts == {"IfcStair": 2, "IfcBeam": 32, "IfcCovering": 0}
    snapshot = build_snapshot(one_run_tables())
    items = read_furniture(reader, reader.spaces())
    rules = classify(items, snapshot.furniture_rules)
    kinds = {rule.rule_id for rule in rules.values()}
    assert kinds >= {
        "NT-GIUONG",
        "NT-BEP-NAU",
        "NT-LAVABO",
        "NT-KE-TIVI",
        "NT-TU-LANH",
        "NT-BAN-THO",
    }
    names = {s.space_id: s.long_name for s in reader.spaces()}
    beds = [
        i for i in items if rules.get(i.element_id) and rules[i.element_id].rule_id == "NT-GIUONG"
    ]
    assert len(beds) == 3 and all("NGỦ" in names[i.space_id] for i in beds)


def test_living_room_void_is_thong_tang_and_has_no_light(built):
    snapshot = build_snapshot(one_run_tables())
    reader = BuildingReader(built, "m" * 64, snapshot.object_rules)
    living = next(s for s in reader.spaces() if s.long_name == "PHÒNG KHÁCH")
    zones = reader.space_geometry(living.space_id).ceiling_zones
    [void] = [z for z in zones if z.kind == "thong_tang"]
    assert void.area_m2 == pytest.approx(16.9, abs=0.1)
    result = EngineRun(RoomTools(make_service(reader, snapshot=snapshot))).run()
    lights = [
        p.position
        for p in result.proposals
        if p.device_type == "light" and p.space_id == living.space_id
    ]
    assert lights and not any(void.contains(p.x, p.y) for p in lights)


def test_ceiling_is_written_at_the_confirmed_height(draft, tmp_path):
    values = {v.key: v.value_m for v in value_table(draft) if v.value_m is not None}
    bedroom = next(r for r in draft.storeys[0].rooms if r.name == "P. NGỦ 01")
    values[f"{bedroom.room_key}.ceiling"] = 2.8
    path = write_building(
        apply_confirmation(draft, DxfConfirmation(values=values)), tmp_path / "tran.ifc", "Trần"
    )
    reader = BuildingReader(path, "0" * 64)
    [cover] = reader.model.by_type("IfcCovering")
    assert cover.PredefinedType == "CEILING"
    space = next(s for s in reader.spaces() if s.long_name == "P. NGỦ 01" and s.bbox.min.z < 1)
    zones = reader.space_geometry(space.space_id).ceiling_zones
    assert [z.bottom_z_m for z in zones] == [pytest.approx(2.8, abs=1e-3)]
