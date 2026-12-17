"""Nét nội thất trên mặt bằng 2D (``ifc_engine/plan_lines.py``, M17)."""

from __future__ import annotations

import re
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.util.unit
import numpy as np
import pytest
import shapely

from ifc_engine import plan_lines as pl
from ifc_engine.floor_plan import extract_floor_plan, fast_footprint, footprint_polygons, layer_of
from ifc_engine.furniture import read_furniture
from ifc_engine.reader import BuildingReader

FIXTURE = "tests/fixtures/Ifc4_SampleHouse.ifc"
MIGRATIONS = Path("supabase/migrations")
LINE_FIELDS = ("lines", "lines_source", "z_level")


def box(x0, y0, z0, x1, y1, z1):
    verts = [(x, y, z) for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    faces = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return verts, faces


def mesh(*boxes):
    out = []
    for item in boxes:
        verts, faces = box(*item)
        made = pl._mesh(np.array(verts, float), faces, list(range(len(faces))))
        assert made is not None
        out.append(made)
    return out


def drawn(*boxes, kind=None):
    work = pl.draw(mesh(*boxes), kind)
    assert work is not None
    return work


def covers(lines, a, b):
    """Đoạn a–b có nằm trên các nét không (sai số 1 cm)."""
    union = shapely.union_all([shapely.LineString(line) for line in lines])
    return shapely.covers(shapely.buffer(union, 0.01), shapely.LineString([a, b]))


# --- Nét chiếu --------------------------------------------------------------------------------


def test_hidden_edges_are_dropped():
    """Mặt bàn che chân bàn; vật đặt trên mặt bàn vẫn hiện."""
    work = drawn(
        (0, 0, 0.7, 1.2, 0.8, 0.75), (0.3, 0.3, 0, 0.4, 0.4, 0.7), (0.8, 0.3, 0.75, 1.0, 0.5, 0.9)
    )
    assert work.source == "projection" and work.level == pytest.approx(0.75)
    assert covers(work.lines, (0.02, 0), (1.18, 0))  # mép bàn
    assert covers(work.lines, (0.82, 0.3), (0.98, 0.3))  # vật trên bàn
    leg = shapely.box(0.28, 0.28, 0.42, 0.42)
    assert not any(shapely.LineString(line).intersects(leg) for line in work.lines)


def test_partly_hidden_edge_keeps_the_visible_part():
    work = drawn((0, 0, 0.7, 1.0, 1.0, 0.75), (0.5, 0.4, 0.2, 1.6, 0.6, 0.4))
    assert covers(work.lines, (1.05, 0.4), (1.58, 0.4))
    assert not covers(work.lines, (0.6, 0.4), (0.9, 0.4))


def test_flat_faces_have_no_inner_lines_and_segments_are_joined():
    verts = np.array([(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1), (0.5, 0.5, 1)], float)
    made = pl._mesh(verts, [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)], [0, 1, 2, 3])
    work = pl.draw([made], None)
    assert work is not None and len(work.lines) == 1  # bốn cạnh biên nối thành một vòng
    assert len(work.lines[0]) == 5 and work.lines[0][0] == work.lines[0][-1]


def test_concave_face_and_hole_do_not_hide_what_is_below():
    """Mặt lõm/có lỗ tô đúng vùng: vật nằm dưới lỗ vẫn thấy."""
    outer = [(0, 0, 1), (2, 0, 1), (2, 2, 1), (0, 2, 1)]
    hole = [(0.5, 0.5, 1), (1.5, 0.5, 1), (1.5, 1.5, 1), (0.5, 1.5, 1)]
    top = pl._mesh(np.array(outer + hole, float), [(0, 1, 2, 3), (4, 5, 6, 7)], [0, 0])
    work = pl.draw([top, *mesh((0.8, 0.8, 0, 1.2, 1.2, 0.3))], None)
    assert covers(work.lines, (0.82, 0.8), (1.18, 0.8))


def test_dense_model_is_capped():
    rng = np.random.default_rng(1)
    boxes = [(x, y, 0, x + 0.04, y + 0.04, z) for x, y, z in rng.random((900, 3)) * (3, 3, 1)]
    work = drawn(*boxes)
    assert 0 < sum(map(len, work.lines)) <= pl.MAX_POINTS


def test_chair_back_does_not_put_the_chair_above_the_table():
    chair = drawn((0, 0, 0, 0.45, 0.45, 0.46), (0, 0.4, 0.46, 0.45, 0.45, 1.2))
    table = drawn((0, 0, 0.7, 1.2, 0.8, 0.75))
    assert chair.level < table.level


# --- Ký hiệu ----------------------------------------------------------------------------------

BED = (0, 0, 0, 1.6, 2.0, 0.45)
HEADBOARD = (0, 1.94, 0.45, 1.6, 2.0, 1.1)
PILLOWS = ((0.1, 1.5, 0.45, 0.7, 1.9, 0.53), (0.9, 1.5, 0.45, 1.5, 1.9, 0.53))


def pillow_side(work):
    """Hướng đầu giường: tâm hai vòng gối so với tâm giường."""
    rings = [np.array(line) for line in work.lines if line[0] == line[-1]]
    small = [r for r in rings if np.ptp(r[:, 0]) < 1.0 and np.ptp(r[:, 1]) < 1.0]
    assert len(small) == 2
    return np.mean([r.mean(axis=0) for r in small], axis=0) - (0.8, 1.0)


@pytest.mark.parametrize("parts", [(BED, HEADBOARD), (BED, *PILLOWS), (BED, HEADBOARD, *PILLOWS)])
def test_bed_symbol_faces_the_headboard_or_pillows(parts):
    work = drawn(*parts, kind="bed")
    assert work.source == "symbol"
    side = pillow_side(work)
    assert side[1] > 0.5 and abs(side[0]) < 0.05
    points = np.vstack([np.array(line) for line in work.lines])
    assert points.min(axis=0) == pytest.approx((0, 0), abs=0.02)
    assert points.max(axis=0) == pytest.approx((1.6, 2.0), abs=0.02)  # co giãn theo kích thước thật


def test_bed_without_clear_head_uses_projection():
    assert drawn(BED, kind="bed").source == "projection"
    footboard = (0, 0, 0.45, 1.6, 0.06, 1.1)
    assert drawn(BED, HEADBOARD, footboard, kind="bed").source == "projection"  # hai đầu như nhau
    assert (
        drawn(BED, footboard, *PILLOWS, kind="bed").source == "projection"
    )  # hai dấu hiệu trái nhau


def test_plain_sofa_with_arms_uses_symbol_but_detailed_one_keeps_projection():
    seat, back = (0, 0, 0, 2.0, 0.9, 0.42), (0, 0.75, 0.42, 2.0, 0.9, 0.9)
    arms = ((0, 0, 0.42, 0.12, 0.9, 0.62), (1.88, 0, 0.42, 2.0, 0.9, 0.62))
    assert drawn(seat, back, *arms, kind="sofa").source == "symbol"
    cushions = [(0.15 + i * 0.6, 0.05, 0.42, 0.65 + i * 0.6, 0.7, 0.5) for i in range(3)]
    assert drawn(seat, back, *arms, *cushions, kind="sofa").source == "projection"
    assert drawn(seat, kind="sofa").source == "projection"  # không có lưng: không đoán


# --- Nhận diện loại đồ ------------------------------------------------------------------------


def playbook_keywords():
    text = "".join(p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS.glob("*.sql")))
    found: dict[str, set[str]] = {}
    for kind, words in re.findall(r"\('NT-[^']+',\s*'(\w+)',\s*'[^']*',\s*array\[([^\]]*)\]", text):
        found.setdefault(kind, set()).update(re.findall(r"'([^']+)'", words))
    return found


def test_display_kinds_agree_with_playbook_rules():
    """Từ khóa hiển thị không được lệch với ``nhan_dien_noi_that`` mà engine dùng."""
    expected = {
        "tab_dau_giuong": "bedside",
        "giuong": "bed",
        "lavabo": "basin",
        "chau_rua": "sink",
        "bep_nau": "cooktop",
        "bon_cau": "toilet",
        "bon_tam": "bath",
        "sen_tam": "shower",
    }
    words = playbook_keywords()
    assert expected.keys() <= words.keys()
    wrong = {
        w: pl.kind_of_texts(w)
        for k, v in expected.items()
        for w in words[k]
        if pl.kind_of_texts(w) != v
    }
    assert wrong == {}


def test_kind_of_real_names():
    names = {
        "Giường Ngủ1:K.Giường ngủ 18X20 5": "bed",
        "Furniture_Bed_1:1525x2007x355mm-Queen": "bed",
        "Tad đầu giường1:K.Tad đầu giường": "bedside",
        "Bàn ghế  Đồng Gia1:K.Bàn ghế Đồng Gia 2": "set",  # cả bộ: không dùng ký hiệu một ghế
        "Chair - Dining": "chair",
        "Furniture_Couch_Viper": "sofa",
        "3D_Plant_8134": "plant",
        "Generic Models 1": None,
    }
    assert {n: pl.kind_of_texts(n) for n in names} == names


# --- Phần tử IFC ------------------------------------------------------------------------------


def add_item(model, name, position, boxes, ifc_class="IfcFurniture", yaw=0.0):
    storey = min(model.by_type("IfcBuildingStorey"), key=lambda s: s.Elevation or 0)
    body = next(
        c
        for c in model.by_type("IfcGeometricRepresentationSubContext")
        if c.ContextIdentifier == "Body"
    )
    element = ifcopenshell.api.run("root.create_entity", model, ifc_class=ifc_class, name=name)
    ifcopenshell.api.run(
        "spatial.assign_container", model, products=[element], relating_structure=storey
    )
    matrix = np.eye(4)
    matrix[:2, :2] = [[np.cos(yaw), -np.sin(yaw)], [np.sin(yaw), np.cos(yaw)]]
    matrix[:3, 3] = position
    ifcopenshell.api.run(
        "geometry.edit_object_placement", model, product=element, matrix=matrix, is_si=True
    )
    shapes = [box(*b) for b in boxes]
    rep = ifcopenshell.api.run(
        "geometry.add_mesh_representation",
        model,
        context=body,
        vertices=[v for v, _ in shapes],
        faces=[f for _, f in shapes],
    )
    ifcopenshell.api.run(
        "geometry.assign_representation", model, product=element, representation=rep
    )
    return element


@pytest.fixture
def house():
    return ifcopenshell.open(FIXTURE)


def test_shared_geometry_is_computed_once_and_placed_per_element(house):
    scale = ifcopenshell.util.unit.calculate_unit_scale(house)
    chairs = [e for e in house.by_type("IfcFurniture") if "Chair_Viper" in e.Name]
    assert len(chairs) == 2
    lines = pl.PlanLines(scale)
    first, second = (lines.of(e) for e in chairs)
    assert lines.computed == 1
    assert first["lines"] != second["lines"] and len(first["lines"]) == len(second["lines"])
    # Bản sao lưới nằm ở representation khác (Revit xuất trùng) cũng chỉ tính một lần.
    a = add_item(house, "Bàn A", (0, 0, 0), [(0, 0, 0, 1, 0.5, 0.7)])
    b = add_item(house, "Bàn B", (3, 0, 0), [(0, 0, 0, 1, 0.5, 0.7)], yaw=np.pi / 2)
    made = [lines.of(e) for e in (a, b)]
    assert lines.computed == 2
    for element, record in zip((a, b), made, strict=True):
        want = shapely.union_all(fast_footprint(element, scale)).bounds
        points = np.vstack([np.array(line) for line in record["lines"]])
        assert (*points.min(axis=0), *points.max(axis=0)) == pytest.approx(want, abs=0.005)


def test_failed_element_falls_back_to_outline(tmp_path, house, monkeypatch):
    good = add_item(house, "Bàn tốt", (0, 0, 0), [(0, 0, 0, 1, 0.5, 0.7)]).GlobalId
    bad = add_item(house, "Bàn hỏng", (3, 0, 0), [(0, 0, 0, 2, 0.5, 0.7)]).GlobalId
    path = tmp_path / "bad.ifc"
    house.write(str(path))
    original = pl.read_meshes

    def broken(element, scale):
        if element.GlobalId == bad:
            raise RuntimeError("lưới hỏng")
        return original(element, scale)

    monkeypatch.setattr(pl, "read_meshes", broken)
    plan, _ = extract_floor_plan(path)
    records = {e["guid"]: e for s in plan["storeys"] for e in s["elements"]}
    assert records[good]["lines"]
    assert records[bad]["status"] == "ok" and records[bad]["geometry"]
    assert not any(field in records[bad] for field in LINE_FIELDS)


def test_sample_house_furniture_gets_lines_and_keeps_old_footprint(monkeypatch):
    """Nội thất B-rep và khối đùn đều có nét; trường cũ giống hệt khi không tính nét."""
    plan, _ = extract_floor_plan(FIXTURE)
    monkeypatch.setattr(pl.PlanLines, "of", lambda self, element: {})
    plain, _ = extract_floor_plan(FIXTURE)
    furniture = [e for s in plan["storeys"] for e in s["elements"] if e["layer"] == "furniture"]
    assert len(furniture) == 14 and all(e["lines"] and e["z_level"] > 0 for e in furniture)
    bed = next(e for e in furniture if "Bed" in e["name"])
    assert bed["lines_source"] == "symbol"
    for storey in plan["storeys"]:
        for record in storey["elements"]:
            for field in LINE_FIELDS:
                record.pop(field, None)
    assert plan == plain


def test_footprints_used_by_outlet_engine_are_unchanged(house):
    """Số chốt lấy từ bản trước M17: ``fast_footprint()``, ``read_furniture()`` phải giữ nguyên."""
    scale = ifcopenshell.util.unit.calculate_unit_scale(house)
    item = add_item(house, "Tủ", (2, 1, 0), [(0, 0, 0, 1, 0.5, 2), (1, 0, 0, 1.4, 0.2, 2)])
    shape = shapely.union_all(fast_footprint(item, scale))
    assert shape.area == pytest.approx(0.58) and shape.bounds == pytest.approx((2, 1, 3.4, 1.5))
    reader = BuildingReader(FIXTURE, "rev")
    items = read_furniture(reader, reader.spaces())
    total = sum(shapely.Polygon([(p.x, p.y) for p in i.outline]).area for i in items)
    assert (len(items), round(total, 3)) == (14, 15.722)


def test_layers_split_fixtures_kitchen_and_plants(house):
    def layer(name, ifc_class="IfcFurniture"):
        element = ifcopenshell.api.run("root.create_entity", house, ifc_class=ifc_class, name=name)
        return layer_of(element, "IfcFlowTerminal" if "Terminal" in ifc_class else ifc_class)

    assert layer("Tủ quần áo") == "furniture"
    assert layer("Kệ tivi") == "furniture"  # đồ rời, không phải thiết bị
    assert layer("Bếp Ga") == "kitchen" and layer("Chậu rửa bát", "IfcFlowTerminal") == "kitchen"
    assert layer("toilet", "IfcFlowTerminal") == "sanitary"
    assert layer("K-01", "IfcSanitaryTerminal") == "sanitary"
    assert layer("Máy giặt", "IfcFlowTerminal") == "equipment"
    assert layer("TuLanh2Canh", "IfcBuildingElementProxy") == "equipment"
    assert layer("3D_Plant_8134", "IfcBuildingElementProxy") == "plant"
    assert layer("Generic Models 1", "IfcBuildingElementProxy") == "other"


def test_projection_matches_kernel_outline(house):
    """Đường bao của nét trùng dấu chân dựng bằng kernel hình học."""
    scale = ifcopenshell.util.unit.calculate_unit_scale(house)
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    couch = next(e for e in house.by_type("IfcFurniture") if "Couch" in e.Name)
    shape = ifcopenshell.geom.create_shape(settings, couch)
    verts = np.array(shape.geometry.verts).reshape(-1, 3)
    faces = np.array(shape.geometry.faces).reshape(-1, 3)
    want = shapely.union_all(footprint_polygons(verts, faces)).bounds
    points = np.vstack([np.array(line) for line in pl.PlanLines(scale).of(couch)["lines"]])
    assert (*points.min(axis=0), *points.max(axis=0)) == pytest.approx(want, abs=0.05)
