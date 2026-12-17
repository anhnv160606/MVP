"""M18 — thư viện hình thiết bị (``ifc_engine/shapes``) và sự khớp nhau giữa Workbench và IFC (§6.5)."""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.geom
import pytest

from contracts.common import Dimensions, Point3, Stage
from contracts.placement import PlacementPayload
from contracts.project import SpaceGeometry, WallFace
from engines.validation import placements
from ifc_engine.layers import build_layer
from ifc_engine.merger import merge_layers
from ifc_engine.reader import BuildingReader
from ifc_engine.shapes import (
    ShapeSpec,
    build_shape,
    device_pose,
    is_outside,
    select_shape,
    wall_pose,
)
from ifc_engine.validator import validate_model
from tests.unit.ifc_engine.test_layers_devices import CEILING, FIXTURE, HALL, PARTITION, placed
from tools.phase1.device_shapes import device_poses, device_shapes, device_size

LAMP_SIZE = Dimensions(width_m=0.11, height_m=0.11, depth_m=0.05)
SIZE = Dimensions(width_m=0.086, height_m=0.086, depth_m=0.045)
WALL = "W" * 22
SPECS = {
    ShapeSpec("outlet", "thuong", 1): 250,
    ShapeSpec("outlet", "thuong", 2): 400,
    ShapeSpec("outlet", "chong_nuoc", 1): 500,
    ShapeSpec("outlet", "chong_nuoc", 2): 500,
    **{ShapeSpec("switch", "thuong", n): 250 for n in (1, 2, 3, 4)},
    **{ShapeSpec("switch", "dao_chieu", n): 300 for n in (1, 2, 3)},
    ShapeSpec("switch", "binh_nong_lanh", 1): 200,
}


def device(kind="outlet", x=2.0, y=0.0, yaw=0.0, host=WALL, n=1, z=0.4, **properties):
    ifc_class = {
        "outlet": "IfcOutlet",
        "switch": "IfcSwitchingDevice",
        "appliance": "IfcElectricAppliance",
        "light": "IfcLightFixture",
        "junction_box": "IfcJunctionBox",
        "isolator": "IfcSwitchingDevice",
    }[kind]
    base = placed(n, kind, ifc_class, host, z)
    return base.model_copy(
        update={
            "position_m": Point3(x=x, y=y, z=z),
            "orientation": base.orientation.model_copy(update={"yaw_deg": yaw}),
            "properties": properties,
        }
    )


def room(reverse=False, axis_y=-0.05, thickness=0.1) -> SpaceGeometry:
    """Phòng 4×3 m, mặt tường dưới ở y = 0; tường vẽ theo chiều +x hoặc −x."""
    ends = [Point3(x=0, y=axis_y, z=0), Point3(x=4, y=axis_y, z=0)]
    start, end = reversed(ends) if reverse else ends
    return SpaceGeometry(
        space_id=HALL,
        footprint=[Point3(x=x, y=y, z=0) for x, y in ((0, 0), (4, 0), (4, 3), (0, 3))],
        floor_z_m=0,
        ceiling_z_m=2.6,
        slab_above_bottom_z_m=None,
        walls=[
            WallFace(
                wall_id=WALL,
                start=start,
                end=end,
                thickness_m=thickness,
                height_m=2.6,
                is_external=None,
                openings=[],
            )
        ],
    )


# --- chọn hình ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "properties", "expected"),
    [
        ("outlet", {"outlet": {"socket": "don"}}, ("outlet", "thuong", 1)),
        ("outlet", {"outlet": {"socket": "doi"}}, ("outlet", "thuong", 2)),
        ("outlet", {"outlet": {"socket": "don", "waterproof": True}}, ("outlet", "chong_nuoc", 1)),
        ("outlet", {"outlet": {"socket": "doi", "waterproof": True}}, ("outlet", "chong_nuoc", 2)),
        # thiếu hoặc sai thuộc tính: bản nháp cũ, thiết bị kỹ sư tự thêm
        ("outlet", {}, ("outlet", "thuong", 1)),
        ("outlet", {"outlet": None, "supply": {"rule": "CD-TU-LANH"}}, ("outlet", "thuong", 1)),
        ("switch", {"switch": {"kind": "thuong", "gangs": [{}] * 4}}, ("switch", "thuong", 4)),
        ("switch", {"switch": {"kind": "thuong", "gangs": [{}] * 9}}, ("switch", "thuong", 4)),
        ("switch", {"switch": {"kind": "dao_chieu", "gangs": [{}] * 2}}, ("switch", "dao_chieu", 2)),
        ("switch", {"switch": {"kind": "binh_nong_lanh", "gangs": [{}]}},
         ("switch", "binh_nong_lanh", 1)),
        ("switch", {"switch": {"kind": "thuong", "gangs": []}}, ("switch", "thuong", 1)),
        ("switch", {"switch": {"kind": ["la"], "gangs": 3}}, ("switch", "thuong", 1)),
        ("switch", {}, ("switch", "thuong", 1)),
    ],
)  # fmt: skip
def test_variant_follows_properties(kind, properties, expected):
    assert select_shape(device(kind, **properties)) == ShapeSpec(*expected)


def test_name_is_not_used_and_appliance_has_no_shape():
    named = device(outlet={"socket": "don"}).model_copy(update={"name": "Ổ cắm đôi chống nước"})
    assert select_shape(named) == ShapeSpec("outlet", "thuong", 1)
    assert select_shape(device("appliance")) is None


# --- lưới -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.key)
def test_mesh_fills_the_envelope_and_is_closed(spec):
    shape = build_shape(spec, SIZE)
    low, high = shape.bounds
    assert [h - lo for lo, h in zip(low, high, strict=True)] == pytest.approx(
        [SIZE.width_m, SIZE.depth_m, SIZE.height_m], abs=1e-6
    )
    assert low[0] == pytest.approx(-high[0]) and low[2] == pytest.approx(-high[2])
    assert low[1] < 0 < high[1]  # đế âm tường, mặt nạ nổi
    assert shape.triangle_count <= SPECS[spec]
    assert_closed(shape)


def assert_closed(shape):
    for part in shape.parts:
        edges = Counter((t[i], t[(i + 1) % 3]) for t in part.triangles for i in range(3))
        assert all(n == 1 and edges[(b, a)] == 1 for (a, b), n in edges.items())  # kín
        volume = sum(
            sum(
                part.vertices[a][i]
                * (
                    part.vertices[b][(i + 1) % 3] * part.vertices[c][(i + 2) % 3]
                    - part.vertices[b][(i + 2) % 3] * part.vertices[c][(i + 1) % 3]
                )
                for i in range(3)
            )
            for a, b, c in part.triangles
        )
        assert volume > 0  # mặt hướng ra ngoài


CEILING_SPECS = {
    ShapeSpec("light", "am_tran"): 300,
    ShapeSpec("light", "op_tran"): 250,
    ShapeSpec("junction_box", "hop_noi_tran"): 150,
    ShapeSpec("junction_box", "diem_cho_tran"): 150,
}
WALL_SPECS = {
    ShapeSpec("junction_box", "hop_noi"): 150,
    ShapeSpec("junction_box", "diem_cho"): 150,
    ShapeSpec("isolator", "xoay"): 250,
}


@pytest.mark.parametrize("spec", CEILING_SPECS, ids=lambda s: s.key)
def test_ceiling_shape_hangs_below_the_ceiling(spec):
    shape = build_shape(spec, LAMP_SIZE)
    (x0, y0, z0), (x1, y1, z1) = shape.bounds
    assert (x1 - x0, z1 - z0) == pytest.approx((0.11, 0.05), abs=1e-6)
    assert y1 - y0 == pytest.approx(0.11, abs=1e-6)
    assert z0 < 0 <= z1  # mặt đèn ở dưới trần
    assert (z1 == 0) == (spec.variant == "op_tran")  # đèn ốp: đế áp trần, không âm
    assert shape.triangle_count <= CEILING_SPECS[spec]
    assert_closed(shape)


@pytest.mark.parametrize("spec", WALL_SPECS, ids=lambda s: s.key)
def test_wall_shape_fills_the_envelope(spec):
    shape = build_shape(spec, SIZE)
    low, high = shape.bounds
    assert [h - lo for lo, h in zip(low, high, strict=True)] == pytest.approx(
        [SIZE.width_m, SIZE.depth_m, SIZE.height_m], abs=1e-6
    )
    assert (low[1] == 0) == (spec.kind == "isolator")  # cầu dao lắp nổi, lưng áp tường
    assert shape.triangle_count <= WALL_SPECS[spec]
    assert_closed(shape)


def lamp(mounting="am_tran", diameter=0.14, depth=0.05, key="DEN-X"):
    return SimpleNamespace(luminaire_id=key, mounting=mounting, diameter_m=diameter, depth_m=depth)


def test_new_types_follow_properties_and_playbook():
    light = device("light", z=2.6, luminaire={"id": "DEN-X"})
    assert select_shape(light, lamp()) == ShapeSpec("light", "am_tran")
    assert select_shape(light, lamp("op_tran")) == ShapeSpec("light", "op_tran")
    assert select_shape(light, lamp(None)) == ShapeSpec("light", "op_tran")  # playbook cũ
    assert select_shape(light) == ShapeSpec("light", "op_tran")
    box = device("junction_box")
    waiting = device("junction_box", terminal_point={"serves": "x"})
    assert select_shape(box) == ShapeSpec("junction_box", "hop_noi")
    assert select_shape(waiting) == ShapeSpec("junction_box", "diem_cho")
    supplied = device("junction_box", supply={"rule": "CD-BEP-TU"})
    assert select_shape(supplied) == ShapeSpec("junction_box", "diem_cho")
    assert select_shape(waiting, ceiling=True) == ShapeSpec("junction_box", "diem_cho_tran")
    assert select_shape(device("isolator")) == ShapeSpec("isolator", "xoay")


def test_lamp_size_comes_from_the_catalog_then_the_mounting_rule():
    rules = [
        SimpleNamespace(
            rule_id="r", device_type="light", terminal_class_id=None, space_type=None, size_m=SIZE
        )
    ]
    snapshot = SimpleNamespace(mounting_rules=rules, luminaires=[lamp()])
    known = device("light", luminaire={"id": "DEN-X"})
    assert device_size(known, snapshot, {}).width_m == 0.14
    assert device_size(device("light", luminaire={"id": "KHAC"}), snapshot, {}) == SIZE
    assert device_size(device("light"), snapshot, {}) == SIZE
    snapshot.luminaires = [lamp(diameter=None)]
    assert device_size(known, snapshot, {}) == SIZE


def test_ceiling_or_wall_mounting():
    assert device_pose(device("light", yaw=30, host="T" * 22), None).ceiling
    top = device_pose(device("junction_box", yaw=30, host="T" * 22, z=2.6), room())
    assert top.ceiling and top.rotation_deg == pytest.approx(30) and top.shift_m == 0
    for other in (
        device("junction_box", z=2.6),  # sát trần nhưng thuộc tường
        device("junction_box", host="T" * 22, z=1.0),
        device("isolator", z=1.4),
    ):
        pose = device_pose(other, room())
        assert not pose.ceiling and pose.front_deg == pytest.approx(90)


def test_variants_differ_and_same_shape_is_shared():
    meshes = {build_shape(spec, SIZE).parts for spec in SPECS}
    assert len(meshes) == len(SPECS)
    spec = ShapeSpec("outlet", "thuong", 2)
    assert build_shape(spec, SIZE) is build_shape(spec, SIZE.model_copy())


# --- hướng và điểm neo -----------------------------------------------------------------------------


@pytest.mark.parametrize("reverse", [False, True])
def test_front_faces_the_room_for_both_wall_directions(reverse):
    pose = wall_pose(device(yaw=180.0 if reverse else 0.0), room(reverse))
    assert pose.front_deg == pytest.approx(90) and pose.shift_m == 0
    assert pose.rotation_deg == pytest.approx(0)


@pytest.mark.parametrize("yaw", [0.0, 30.0, 90.0, 180.0, 271.5])
def test_rotated_by_engineer_still_lies_flat_on_the_wall(yaw):
    assert wall_pose(device(yaw=yaw), room()).front_deg == pytest.approx(90)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("key", ["supply", "terminal_point", "appliance"])
def test_outside_device_faces_away_from_the_house(reverse, key):
    outer = device(y=-0.1, **{key: {"outside": True}})
    pose = wall_pose(outer, room(reverse))
    assert pose.front_deg == pytest.approx(270) and pose.shift_m == 0


def test_outside_on_thin_wall_faces_away():
    outer = device(y=-0.01, supply={"outside": True})
    assert wall_pose(outer, room(axis_y=-0.005, thickness=0.01)).front_deg == pytest.approx(270)


@pytest.mark.parametrize("y", [-0.05, -0.08])
def test_point_inside_the_wall_is_drawn_at_the_wall_face(y):
    """Điểm chờ ở trục tường, hoặc biên phòng trong IFC nằm trong lòng tường (ctr.ifc)."""
    geometry = room()
    if y == -0.08:  # biên phòng ở y = -0,08 trong khi mặt tường ở y = 0
        geometry = geometry.model_copy(
            update={"footprint": [p.model_copy(update={"y": p.y or y}) for p in geometry.footprint]}
        )
    pose = wall_pose(device(y=y), geometry, lambda d, front: -d.position_m.y * front[1])
    assert pose.front_deg == pytest.approx(90)
    assert pose.shift_xy == pytest.approx((0.0, -y))


@pytest.mark.parametrize("found", [None, 0.0, -0.02, 0.5])
def test_shift_never_exceeds_the_wall(found):
    assert wall_pose(device(), room(), lambda *_: found).shift_m == 0


def test_face_distance_is_measured_on_the_wall_mesh(reader):
    left = reader.wall_face_distance(PARTITION, 1.6677, -0.8, (-1.0, 0.0))
    right = reader.wall_face_distance(PARTITION, 1.6677, -0.8, (1.0, 0.0))
    assert min(left, right) == pytest.approx(0, abs=1e-3)
    assert left + right == pytest.approx(0.095, abs=1e-3)  # bề dày tường
    assert reader.wall_face_distance("X" * 22, 0, 0, (1.0, 0.0)) is None


def test_wall_standing_inside_the_room_uses_the_side_of_the_point():
    stub = room(axis_y=1.0)
    assert wall_pose(device(y=1.05), stub).front_deg == pytest.approx(90)
    assert wall_pose(device(y=0.95), stub).front_deg == pytest.approx(270)


def test_without_wall_or_geometry():
    lost = device(yaw=180.0, host="X" * 22)  # tường chủ không thuộc phòng
    assert wall_pose(lost, room()).front_deg == pytest.approx(90)
    assert wall_pose(device(yaw=30.0), None).front_deg == pytest.approx(120)

    def broken(_space_id):
        raise ValueError("không có hình học")

    source = SimpleNamespace(space_geometry=broken, wall_face_distance=lambda *_: None)
    assert device_poses([lost], source)[lost.device_id].front_deg == pytest.approx(270)


@pytest.mark.parametrize(
    "properties",
    [{}, {"supply": {"outside": True}}, {"supply": {"outside": False}}, {"outlet": {"outside": 1}}],
)
def test_outside_flag_matches_the_engine(properties):
    assert is_outside(device(**properties)) == placements.is_outside(device(**properties))


# --- IFC và Workbench ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def reader():
    return BuildingReader(FIXTURE, "m")


DEVICES = [
    device(x=1.6677, y=-0.8, yaw=90, host=PARTITION, n=1, outlet={"socket": "doi"}),
    device(x=1.6677, y=-0.4, yaw=270, host=PARTITION, n=2, outlet={"socket": "doi"}),
    device("switch", 1.6677, -0.1, 45, PARTITION, 3, 1.25, switch={"kind": "dao_chieu"}),
    device("appliance", 1.6677, 0.2, 90, PARTITION, 4, 1.5),
    device("light", 3.0, -0.5, 0, CEILING, 5, 2.2),
]
SNAPSHOT = SimpleNamespace(
    mounting_rules=[
        SimpleNamespace(
            rule_id=kind, device_type=kind, terminal_class_id=None, space_type=None, size_m=SIZE
        )
        for kind in ("outlet", "switch", "appliance", "light")
    ]
)


def make_layer(path: Path, reader, devices=DEVICES) -> Path:
    return build_layer(
        Stage.DEVICES,
        PlacementPayload(devices=devices),
        {d.device_id: SIZE for d in devices},
        FIXTURE,
        path,
        "proj",
        device_poses(devices, reader),
    )


@pytest.fixture(scope="module")
def merged(tmp_path_factory, reader):
    folder = tmp_path_factory.mktemp("merged")
    layer = make_layer(folder / "layer.ifc", reader)
    report = merge_layers(FIXTURE, [layer], folder / "merged.ifc")
    return report, folder / "merged.ifc"


def world(model, element):
    """(đỉnh thế giới theo mét, [màu + độ trong của từng vật liệu])."""
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    shape = ifcopenshell.geom.create_shape(settings, element)
    flat = shape.geometry.verts
    styles = {
        (m.name, *(round(float(getattr(m.diffuse, c)()), 3) for c in "rgb"))
        for m in shape.geometry.materials
    }
    return [flat[i : i + 3] for i in range(0, len(flat), 3)], styles


def extent(points):
    return [f(p[i] for p in points) for i in range(3) for f in (min, max)]


def test_workbench_and_ifc_have_the_same_geometry(merged, reader):
    model = ifcopenshell.open(str(merged[1]))
    web = device_shapes(DEVICES, SNAPSHOT, {}, reader)
    shaped = [d for d in DEVICES if d.device_type != "appliance"]
    assert set(web["items"]) == {d.device_id for d in shaped}
    assert len(web["shapes"]) == 3  # hai ổ đôi dùng chung một lưới
    for d in shaped:
        item = web["items"][d.device_id]
        shape, a = web["shapes"][item["shape"]], math.radians(item["rotation_deg"])
        dx, dy = item["shift_m"]
        points = []
        for part in shape["parts"]:
            flat = part["positions"]
            for x, y, z in (flat[i : i + 3] for i in range(0, len(flat), 3)):
                points.append(
                    (
                        d.position_m.x + dx + x * math.cos(a) - y * math.sin(a),
                        d.position_m.y + dy + x * math.sin(a) + y * math.cos(a),
                        d.position_m.z + z,
                    )
                )
        in_ifc, styles = world(model, model.by_guid(d.ifc_global_id))
        assert extent(in_ifc) == pytest.approx(extent(points), abs=1e-5)
        assert {p[1:] for p in styles} == {
            tuple(round(c, 3) for c in part["color"]) for part in shape["parts"]
        }


def test_plate_stands_on_the_room_side_of_the_wall(merged, reader):
    """Hai ổ cắm cùng tường, ``yaw_deg`` ngược nhau: cùng quay về phòng, đế nằm trong tường."""
    model = ifcopenshell.open(str(merged[1]))
    xs = [extent(world(model, model.by_guid(d.ifc_global_id))[0])[:2] for d in DEVICES[:2]]
    assert xs[0] == pytest.approx(xs[1], abs=1e-6)
    centre = sum(p.x for p in reader.space_geometry(HALL).footprint) / len(
        reader.space_geometry(HALL).footprint
    )
    toward = 1 if centre > 1.6677 else -1
    proud, recess = (xs[0][1] - 1.6677, 1.6677 - xs[0][0])[::toward]
    assert proud == pytest.approx(SIZE.depth_m * 0.25, abs=1e-5)
    assert recess == pytest.approx(SIZE.depth_m * 0.75, abs=1e-5)


def test_merge_keeps_colours_shares_meshes_and_is_valid(merged):
    report, path = merged
    model = ifcopenshell.open(str(path))
    items = {
        i.id(): i
        for d in DEVICES[:3]
        for r in model.by_guid(d.ifc_global_id).Representation.Representations
        for m in r.Items
        for i in m.MappingSource.MappedRepresentation.Items
    }
    assert items and all(len(i.StyledByItem) == 1 for i in items.values())
    maps = {
        model.by_guid(d.ifc_global_id).Representation.Representations[0].Items[0].MappingSource.id()
        for d in DEVICES[:3]
    }
    assert len(maps) == 2
    validation = validate_model(
        path,
        first_system_step_id=report.first_system_step_id,
        system_global_ids=report.system_global_ids,
    )
    assert validation.valid, [i.message for i in validation.system_errors]


def test_merge_adds_no_style_to_the_base(merged):
    base = ifcopenshell.open(str(FIXTURE))
    model = ifcopenshell.open(str(merged[1]))
    assert len(model.by_type("IfcStyledItem")) - len(base.by_type("IfcStyledItem")) == sum(
        len(build_shape(spec, SIZE).parts)
        for spec in (
            ShapeSpec("outlet", "thuong", 2),
            ShapeSpec("switch", "dao_chieu", 1),
            ShapeSpec("light", "op_tran"),
        )
    )


def test_files_are_deterministic(tmp_path, merged, reader):
    layer = make_layer(tmp_path / "layer.ifc", reader, list(reversed(DEVICES)))
    merge_layers(FIXTURE, [layer], tmp_path / "merged.ifc")
    assert (
        hashlib.sha256((tmp_path / "merged.ifc").read_bytes()).digest()
        == hashlib.sha256(merged[1].read_bytes()).digest()
    )


def test_appliance_keeps_its_box(merged):
    model = ifcopenshell.open(str(merged[1]))
    body = model.by_guid(DEVICES[3].ifc_global_id).Representation.Representations[0]
    assert body.RepresentationType == "SweptSolid"
    (solid,) = body.Items
    assert solid.is_a("IfcExtrudedAreaSolid") and not solid.StyledByItem
    assert (solid.SweptArea.XDim, solid.SweptArea.YDim, solid.Depth) == pytest.approx((86, 45, 86))
    assert solid.Position.Location.Coordinates[2] == pytest.approx(-43)


def test_placement_and_port_do_not_move(merged):
    model = ifcopenshell.open(str(merged[1]))
    skewed = DEVICES[2]
    element = model.by_guid(skewed.ifc_global_id)
    placement = element.ObjectPlacement.RelativePlacement
    assert placement.Location.Coordinates == pytest.approx((1667.7, -100.0, 1250.0))
    assert placement.RefDirection.DirectionRatios[:2] == pytest.approx((math.sqrt(0.5),) * 2)
    (port,) = [p for rel in element.IsNestedBy for p in rel.RelatedObjects]
    assert port.ObjectPlacement.PlacementRelTo.id() == element.ObjectPlacement.id()


def test_missing_playbook_size_falls_back_to_symbol(reader):
    empty = SimpleNamespace(mounting_rules=[])
    assert device_shapes(DEVICES, empty, {}, reader) == {"shapes": {}, "items": {}}
