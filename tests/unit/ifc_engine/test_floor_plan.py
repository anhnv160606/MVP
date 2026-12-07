"""Mặt bằng 2D theo tầng (``ifc_engine/floor_plan.py``): kiến trúc + mọi thiết bị điện có trong IFC."""

from __future__ import annotations

import ifcopenshell
import ifcopenshell.api
import numpy as np
import pytest

from ifc_engine.floor_plan import ELECTRICAL_TYPES, extract_floor_plan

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
