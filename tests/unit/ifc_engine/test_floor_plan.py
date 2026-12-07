"""Mặt bằng 2D theo tầng (``ifc_engine/floor_plan.py``): kiến trúc + mọi thiết bị điện có trong IFC."""

from __future__ import annotations

import ifcopenshell
import ifcopenshell.api
import numpy as np
import pytest

from ifc_engine.floor_plan import ELECTRICAL_TYPES, extract_floor_plan, storey_roles

FIXTURE = "tests/fixtures/Ifc4_SampleHouse.ifc"


def _placed(model, ifc_class, storey, xyz, name):
    element = ifcopenshell.api.run("root.create_entity", model, ifc_class=ifc_class, name=name)
    ifcopenshell.api.run(
        "spatial.assign_container", model, products=[element], relating_structure=storey
    )
    matrix = np.eye(4)
    matrix[:3, 3] = xyz
    ifcopenshell.api.run(
        "geometry.edit_object_placement", model, product=element, matrix=matrix, is_si=True
    )
    return element


@pytest.fixture
def electrical_ifc(tmp_path):
    """IFC mẫu + ổ cắm không có hình học, đèn có mesh, tủ điện có mesh, nằm ở tầng trệt."""
    model = ifcopenshell.open(FIXTURE)
    storey = min(model.by_type("IfcBuildingStorey"), key=lambda s: s.Elevation or 0)
    body = next(
        c
        for c in model.by_type("IfcGeometricRepresentationSubContext")
        if c.ContextIdentifier == "Body"
    )
    outlet = _placed(model, "IfcOutlet", storey, (1.0, 2.0, 0.3), "Ổ cắm A")
    light = _placed(model, "IfcLightFixture", storey, (2.0, 1.0, 2.7), "Đèn B")
    board = _placed(model, "IfcElectricDistributionBoard", storey, (-3.0, 1.0, 1.5), "TĐ")
    box = [
        [
            (0, 0, 0),
            (0.2, 0, 0),
            (0.2, 0.2, 0),
            (0, 0.2, 0),
            (0, 0, 0.1),
            (0.2, 0, 0.1),
            (0.2, 0.2, 0.1),
            (0, 0.2, 0.1),
        ]
    ]
    faces = [[(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]]
    for element in (light, board):
        rep = ifcopenshell.api.run(
            "geometry.add_mesh_representation", model, context=body, vertices=box, faces=faces
        )
        ifcopenshell.api.run(
            "geometry.assign_representation", model, product=element, representation=rep
        )
    path = tmp_path / "electrical.ifc"
    model.write(str(path))
    return path, storey.GlobalId, outlet.GlobalId, light.GlobalId, board.GlobalId


def test_floor_plan_keeps_architecture_per_storey():
    plan, props = extract_floor_plan(FIXTURE)
    assert plan["unit"] == "m" and plan["source"] == "Ifc4_SampleHouse.ifc"
    ground = plan["storeys"][0]
    cats = {e["category"] for e in ground["elements"]}
    assert {"IfcWall", "IfcSpace", "IfcDoor", "IfcWindow"} <= cats
    walls = [e for e in ground["elements"] if e["category"] == "IfcWall"]
    assert all(w["geometry_mode"] == "section" and w["geometry"] for w in walls)
    space = next(e for e in ground["elements"] if e["category"] == "IfcSpace")
    assert space["area_m2"] > 0 and space["label_point"]
    assert ground["cut_z"] == pytest.approx(ground["elevation"] + 1.2)
    # Phần tử không có representation vẫn được ghi trạng thái (chẩn đoán), không làm lỗi cả tầng.
    assert plan["summary"]["IfcCurtainWall"] == {"no_representation": 2}
    assert space["guid"] in props and props[space["guid"]]["type"] == "IfcSpace"


def test_floor_plan_includes_every_electrical_element(electrical_ifc):
    path, storey_id, outlet_id, light_id, board_id = electrical_ifc
    plan, props = extract_floor_plan(path)
    storey = next(s for s in plan["storeys"] if s["guid"] == storey_id)
    by_guid = {e["guid"]: e for e in storey["elements"]}
    outlet, light, board = by_guid[outlet_id], by_guid[light_id], by_guid[board_id]
    assert all(e["electrical"] for e in (outlet, light, board))
    assert {outlet["category"], light["category"], board["category"]} == {
        "IfcOutlet",
        "IfcLightFixture",
        "IfcElectricDistributionBoard",
    }
    # Không có hình học: vẫn có điểm đặt (gốc placement) để frontend vẽ ký hiệu.
    assert outlet["status"] == "no_representation" and outlet["point"] == [1.0, 2.0]
    assert outlet["origin_z"] == pytest.approx(0.3)
    # Đèn trên trần (dưới/ trên mặt cắt 1,2 m): vẽ dấu chân, ký hiệu ở tâm dấu chân.
    assert light["geometry_mode"] == "footprint" and light["geometry"]
    assert light["point"] == pytest.approx([2.1, 1.1], abs=1e-3)
    assert plan["summary"]["IfcOutlet"] == {"no_representation": 1}
    assert props[board_id]["name"] == "TĐ" and props[board_id]["storey"] == storey["name"]
    xmin, ymin, xmax, ymax = storey["bounds"]
    assert xmin <= -3.0 and xmax >= 2.2  # bounds tính cả thiết bị điện
    assert "IfcOutlet" in ELECTRICAL_TYPES and "IfcCableSegment" in ELECTRICAL_TYPES


def test_floor_plan_rejects_model_without_storeys(tmp_path):
    model = ifcopenshell.file(schema="IFC4")
    ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="p")
    path = tmp_path / "empty.ifc"
    model.write(str(path))
    with pytest.raises(ValueError, match="IfcBuildingStorey"):
        extract_floor_plan(path)


BOX = [
    [
        (0, 0, 0),
        (0.6, 0, 0),
        (0.6, 0.7, 0),
        (0, 0.7, 0),
        (0, 0, 1.8),
        (0.6, 0, 1.8),
        (0.6, 0.7, 1.8),
        (0, 0.7, 1.8),
    ]
]
BOX_FACES = [[(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]]


@pytest.fixture
def layered_ifc(tmp_path):
    """IFC mẫu + tủ lạnh (proxy có lưới), cọc tiếp địa ở tầng trệt, kim thu sét ở tầng mái."""
    model = ifcopenshell.open(FIXTURE)
    storeys = sorted(model.by_type("IfcBuildingStorey"), key=lambda s: s.Elevation or 0)
    ground, roof = storeys[0], storeys[-1]
    body = next(
        c
        for c in model.by_type("IfcGeometricRepresentationSubContext")
        if c.ContextIdentifier == "Body"
    )
    fridge = _placed(model, "IfcBuildingElementProxy", ground, (4.0, 3.0, 0.0), "Tủ lạnh 2 cánh")
    rep = ifcopenshell.api.run(
        "geometry.add_mesh_representation", model, context=body, vertices=BOX, faces=BOX_FACES
    )
    ifcopenshell.api.run(
        "geometry.assign_representation", model, product=fridge, representation=rep
    )
    rod = _placed(model, "IfcBuildingElementProxy", ground, (-1.0, -2.0, -0.8), "Cọc tiếp địa D16")
    air = _placed(model, "IfcDiscreteAccessory", roof, (2.0, 2.0, 6.0), "Kim thu sét")
    path = tmp_path / "layered.ifc"
    model.write(str(path))
    return path, ground.GlobalId, roof.GlobalId, fridge.GlobalId, rod.GlobalId, air.GlobalId


def test_floor_plan_layers_every_element(layered_ifc):
    path, ground_id, roof_id, fridge_id, rod_id, air_id = layered_ifc
    plan, props = extract_floor_plan(path)
    by_storey = {s["guid"]: s for s in plan["storeys"]}
    ground, roof = by_storey[ground_id], by_storey[roof_id]
    assert ground["role"] == "ground" and roof["role"] == "roof"
    layers = {e["layer"] for e in ground["elements"]}
    # Nội thất, trần, sàn, kết cấu (mullion/panel vách kính) đều có mặt, mỗi phần tử một lớp.
    assert {"furniture", "covering", "slab", "structure", "wall", "door", "space"} <= layers
    furniture = [e for e in ground["elements"] if e["layer"] == "furniture"]
    assert len(furniture) == 14 and all(f["geometry"] for f in furniture)
    assert {f["category"] for f in furniture} == {"IfcFurniture"}
    assert {e["layer"] for e in roof["elements"]} >= {"slab", "lightning"}
    by_guid = {e["guid"]: e for s in plan["storeys"] for e in s["elements"]}
    # Proxy nhận diện theo tên: tủ lạnh → thiết bị (dấu chân nhanh từ lưới), cọc → nối đất.
    fridge = by_guid[fridge_id]
    assert fridge["layer"] == "equipment" and fridge["geometry_mode"] == "footprint"
    xs = [x for x, _ in fridge["geometry"][0]["exterior"]]
    ys = [y for _, y in fridge["geometry"][0]["exterior"]]
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((4.0, 4.6, 3.0, 3.7), abs=1e-3)
    rod = by_guid[rod_id]
    assert rod["layer"] == "grounding" and rod["status"] == "no_representation"
    assert rod["point"] == [-1.0, -2.0]  # không có hình học: ký hiệu tại gốc placement
    air = by_guid[air_id]
    assert air["layer"] == "lightning" and air["category"] == "IfcDiscreteAccessory"
    assert props[air_id]["storey"] == roof["name"]


def test_storey_roles_ground_and_roof():
    def s(guid, name, elevation):
        return {"guid": guid, "name": name, "elevation": elevation}

    named = [s("a", "SÂN", -0.45), s("b", "TẦNG 1", 0.0), s("c", "TẦNG 2", 3.3), s("d", "MÁI", 6.6)]
    assert storey_roles(named) == {"b": "ground", "d": "roof"}
    # Không có tên gợi ý: tầng thấp nhất có cao độ ≥ 0 là tầng 1, tầng cao nhất là mái.
    plain = [s("a", "L-1", -0.45), s("b", "L0", 0.0), s("c", "L2", 3.3)]
    assert storey_roles(plain) == {"b": "ground", "c": "roof"}
    assert storey_roles([s("a", "Only", 0.0)]) == {"a": "ground"}  # một tầng: không có mái
    assert storey_roles([]) == {}


def test_element_crossing_cut_plane_is_drawn_on_every_storey(tmp_path):
    """Cột gán tầng trệt nhưng cao qua mặt cắt tầng mái (Revit: cột gán tầng sân cao tới mái)."""
    model = ifcopenshell.open(FIXTURE)
    storeys = sorted(model.by_type("IfcBuildingStorey"), key=lambda s: s.Elevation or 0)
    ground, roof = storeys[0], storeys[-1]
    body = next(
        c
        for c in model.by_type("IfcGeometricRepresentationSubContext")
        if c.ContextIdentifier == "Body"
    )
    tall = [[(x, y, z) for z in (0.0, 4.0) for x, y in ((0, 0), (0.3, 0), (0.3, 0.3), (0, 0.3))]]
    faces = [[(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]]
    column = _placed(model, "IfcColumn", ground, (1.0, 1.0, 0.0), "Cột cao")
    rep = ifcopenshell.api.run(
        "geometry.add_mesh_representation", model, context=body, vertices=tall, faces=faces
    )
    ifcopenshell.api.run(
        "geometry.assign_representation", model, product=column, representation=rep
    )
    path = tmp_path / "tall.ifc"
    model.write(str(path))

    plan, props = extract_floor_plan(path)
    by_storey = {s["guid"]: s for s in plan["storeys"]}
    own = next(e for e in by_storey[ground.GlobalId]["elements"] if e["guid"] == column.GlobalId)
    assert own["geometry_mode"] == "section" and "host_storey" not in own
    roof_storey = by_storey[roof.GlobalId]
    assert roof_storey["cut_z"] < 4.0  # mặt cắt tầng mái nằm trong chiều cao cột
    crossing = [e for e in roof_storey["elements"] if e["guid"] == column.GlobalId]
    assert len(crossing) == 1
    assert crossing[0]["layer"] == "wall" and crossing[0]["geometry_mode"] == "section"
    assert crossing[0]["host_storey"] == {"guid": ground.GlobalId, "name": ground.Name}
    xmin, ymin, xmax, ymax = roof_storey["bounds"]
    assert xmin <= 1.0 and xmax >= 1.3  # bounds tính cả phần tử mượn
    # Tường thấp (không đi qua mặt cắt tầng trên) không bị lặp; summary chỉ đếm ở tầng gán.
    assert sum(1 for e in roof_storey["elements"] if e.get("host_storey")) == 1
    assert plan["summary"]["IfcColumn"] == {"ok": 1}
    assert props[column.GlobalId]["storey"] == ground.Name
