"""F028 — layer cuối khi duyệt sizing: ``layer_panels`` (tủ thật + ``IfcProtectiveDevice``) và
``layer_routing`` (``ifc_engine/writers/routing.py``): cáp, ống/máng, fitting, mạch, port; tất định;
chỉ ``IfcExtrudedAreaSolid``/``IfcTriangulatedFaceSet``; merger ánh xạ tham chiếu chéo layer.

Dữ liệu: workspace sizing giả của unit test engine (giá trị chỉ dùng trong test), tầng ánh xạ sang
tầng trệt của IFC mẫu.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element
import pytest

from contracts.common import Dimensions, ErrorCode, Point3, Stage
from contracts.panels import PanelLocation, PanelPlanPayload
from contracts.placement import Orientation, PlacementPayload
from contracts.routing import RoutingPayload
from contracts.sizing import SizingPayload
from database.errors import StoreConflict
from ifc_engine.layers import build_design_layers, build_layer
from ifc_engine.merger import MergeError, merge_layers
from ifc_engine.writers.common import EXTERNAL_REF
from ifc_engine.writers.panels import protective_device_global_id
from tests.unit.engines.sizing_fixture import STOREY, p
from tests.unit.engines.test_sizing_validation import payload_of, valid_ws
from tests.unit.ifc_engine.test_layers_devices import FIXTURE, GROUND, HALL, PARTITION, placed
from tests.unit.ifc_engine.test_layers_panels import world_box
from tools.phase3.design_apply import carrier_sections

TOP = 2.8
ALLOWED_ITEMS = {"IfcExtrudedAreaSolid", "IfcTriangulatedFaceSet"}


def _remap(model):  # noqa: ANN001, ANN202
    return type(model).model_validate_json(model.model_dump_json().replace(STOREY, GROUND))


def scenario():  # noqa: ANN201
    """(panels, routing, sizing, placement, snapshot) trên tầng trệt IFC mẫu."""
    ws = valid_ws()
    sizing: SizingPayload = _remap(payload_of(ws))
    panels: PanelPlanPayload = _remap(ws.panels)
    location = PanelLocation(
        space_id=HALL,
        host_id=PARTITION,
        position_m=Point3(x=0.0, y=-0.2, z=1.5),
        orientation=Orientation(yaw_deg=90),
        mounting="surface",
    )
    panels = panels.model_copy(
        update={"panels": [panels.panels[0].model_copy(update={"location": location})]}
    )
    routing: RoutingPayload = _remap(ws.routing)
    paths = {
        "TR1": [p(0, 1, 0), p(0, 1, 3)],
        "T1": [p(0, 0, TOP), p(6, 0, TOP)],
        "K1": [p(0, 0, 1.5), p(0, 0, TOP)],  # nối đầu T1 vuông góc → BEND
        "K2": [p(4, 0, TOP), p(4, 0, 0.4)],  # rẽ giữa T1 → TEE
        "K3": [p(5, 0, TOP), p(5, 0, 0.4)],
    }
    routing = routing.model_copy(
        update={
            "containments": [
                c.model_copy(update={"path": paths[c.containment_id]}) for c in routing.containments
            ],
            "routes": [
                r.model_copy(update={"stops": ["D"]}) if r.route_id == "R-C1" else r
                for r in routing.routes
            ],
        }
    )
    device = placed(1, "outlet", "IfcOutlet", PARTITION, 0.4).model_copy(update={"device_id": "D"})
    return panels, routing, sizing, PlacementPayload(devices=[device]), ws.playbook


def build(folder: Path):  # noqa: ANN201
    panels, routing, sizing, placement, snapshot = scenario()
    return build_design_layers(
        base_path=FIXTURE,
        folder=folder,
        key="proj",
        panels=panels,
        routing=routing,
        sizing=sizing,
        placement=placement,
        carriers=carrier_sections(sizing, snapshot),
    )


@pytest.fixture(scope="module")
def layers(tmp_path_factory):  # noqa: ANN201
    return build(tmp_path_factory.mktemp("design"))


def test_design_layers_are_deterministic(layers, tmp_path):
    panels_path, routing_path, _ = layers
    again_panels, again_routing, _ = build(tmp_path)
    digest = lambda path: hashlib.sha256(path.read_bytes()).digest()  # noqa: E731
    assert digest(again_panels) == digest(panels_path)
    assert digest(again_routing) == digest(routing_path)


@pytest.mark.parametrize("index", [0, 1])
def test_only_allowed_geometry(layers, index):
    model = ifcopenshell.open(str(layers[index]))
    for banned in ("IfcSweptDiskSolid", "IfcBooleanResult", "IfcBSplineSurface", "IfcBSplineCurve"):
        assert not model.by_type(banned)
    for product in model.by_type("IfcProduct"):
        if product.Representation is None:
            continue
        (body,) = product.Representation.Representations
        assert body.RepresentationIdentifier == "Body"
        assert body.ContextOfItems.ContextIdentifier == "Body"
        assert body.ContextOfItems.TargetView == "MODEL_VIEW"
        items = list(body.Items)
        if body.RepresentationType == "MappedRepresentation":  # M18: hình dùng chung
            items = [i for m in items for i in m.MappingSource.MappedRepresentation.Items]
        assert items and {i.is_a() for i in items} <= ALLOWED_ITEMS


def test_final_panels_layer_has_real_cabinet_and_protective_devices(layers):
    _, sizing, _ = scenario()[1:4]
    model = ifcopenshell.open(str(layers[0]))
    (board,) = model.by_type("IfcElectricDistributionBoard")
    design = ifcopenshell.util.element.get_pset(board, "Pset_MVP_Design")
    (selection,) = sizing.panel_selections
    assert design["Status"] == "final"
    assert design["CabinetCatalogId"] == selection.cabinet_catalog_id
    dims = selection.cabinet_dimensions_m
    # Kích thước tủ thật từ catalog (không phải envelope dự kiến).
    low, high = world_box(model, board)
    assert sorted(h - lo for lo, h in zip(low, high, strict=True)) == pytest.approx(
        sorted((dims.depth_m, dims.width_m, dims.height_m)), abs=1e-5
    )
    devices = model.by_type("IfcProtectiveDevice")
    boxes = [world_box(model, d) for d in devices]
    for inner_low, inner_high in boxes:  # CB nằm gọn trong tủ
        assert all(a < b for a, b in zip(low, inner_low, strict=True))
        assert all(a > b for a, b in zip(high, inner_high, strict=True))
    for i, (low_a, high_a) in enumerate(boxes):  # và không chồng lên nhau
        for low_b, high_b in boxes[i + 1 :]:
            assert any(high_a[k] <= low_b[k] or high_b[k] <= low_a[k] for k in range(3))
    rccb = sum(1 for r in sizing.rcd_selections if r.protection is not None)
    assert len(devices) == 1 + len(sizing.lines) + rccb  # CB tổng + CB mỗi tuyến + RCCB
    (aggregate,) = board.IsDecomposedBy
    assert set(aggregate.RelatedObjects) == set(devices)
    kinds = {d.PredefinedType for d in devices}
    assert "CIRCUITBREAKER" in kinds and "RESIDUALCURRENTCIRCUITBREAKER" in kinds  # C2 dùng RCBO
    for device in devices:
        assert [r.RelatingStructure.GlobalId for r in device.ContainedInStructure] == [GROUND]
        ports = {p.Name for rel in device.IsNestedBy for p in rel.RelatedObjects}
        assert ports == {"in", "out"}
    main = model.by_guid(protective_device_global_id("proj", "main", "P1"))
    assert ifcopenshell.util.element.get_pset(main, "Pset_MVP_Design")["Role"] == "main"


def test_routing_layer_cables_carriers_fittings_and_circuits(layers):
    panels, routing, sizing, _, _ = scenario()
    _, routing_path, result = layers
    model = ifcopenshell.open(str(routing_path))
    stubs = {e.GlobalId for e in model.by_type("IfcRoot") if e.Description == EXTERNAL_REF}
    cables = model.by_type("IfcCableSegment")
    assert len(cables) == sum(len(r.segments) for r in routing.routes)
    for cable in cables:
        assert cable.PredefinedType == "CABLESEGMENT"
        profile = cable.Representation.Representations[0].Items[0].SweptArea
        design = ifcopenshell.util.element.get_pset(cable, "Pset_MVP_Design")
        line = next(x for x in sizing.lines if x.route_id == design["RouteId"])
        assert profile.is_a("IfcCircleProfileDef")
        assert profile.Radius == pytest.approx(line.cable.outer_diameter_mm / 2)  # mm
    # 3 cáp chung máng T1: mỗi cáp một thực thể, đặt lệch nhau trong tiết diện máng
    on_tray = [
        c
        for c in cables
        if ifcopenshell.util.element.get_pset(c, "Pset_MVP_Design").get("ContainmentId") == "T1"
    ]
    origins = {tuple(c.ObjectPlacement.RelativePlacement.Location.Coordinates) for c in on_tray}
    assert len(on_tray) == 3 and len(origins) == 3

    carriers = model.by_type("IfcCableCarrierSegment")
    assert {c.PredefinedType for c in carriers} == {
        "CONDUITSEGMENT",
        "CABLETRAYSEGMENT",
        "CABLETRUNKINGSEGMENT",
    }
    assert len(carriers) == len(routing.containments)
    conduit = next(c for c in carriers if c.PredefinedType == "CONDUITSEGMENT")
    assert (
        conduit.Representation.Representations[0]
        .Items[0]
        .SweptArea.is_a("IfcCircleHollowProfileDef")
    )
    fittings = {f.PredefinedType for f in model.by_type("IfcCableCarrierFitting")}
    assert {"BEND", "TEE"} <= fittings
    junctions = model.by_type("IfcCableFitting")
    assert junctions and {j.PredefinedType for j in junctions} == {"JUNCTION"}

    circuits = model.by_type("IfcDistributionCircuit")
    assert len(circuits) == len(sizing.lines) == result.circuits
    assert {c.PredefinedType for c in circuits} == {"ELECTRICAL"}
    c1 = next(c for c in circuits if c.Name == "C1")
    members = {o.GlobalId for rel in c1.IsGroupedBy for o in rel.RelatedObjects}
    cb_c1 = protective_device_global_id("proj", "circuit", "C1")
    assert cb_c1 in members and cb_c1 in stubs
    assert placed(1, "outlet", "IfcOutlet", PARTITION, 0.4).ifc_global_id in members
    assert all(c.ServicesBuildings for c in circuits)
    (system,) = [
        s for s in model.by_type("IfcDistributionSystem") if not s.is_a("IfcDistributionCircuit")
    ]
    assert set(system.IsDecomposedBy[0].RelatedObjects) == set(circuits)
    # mọi phần tử thật (không phải cuống) nằm đúng một tầng
    for element in model.by_type("IfcElement"):
        if element.GlobalId not in stubs:
            assert len(element.ContainedInStructure) == 1
    assert result.connections == len(model.by_type("IfcRelConnectsPorts")) > 0


def test_merge_resolves_cross_layer_references(layers, tmp_path):
    panels_path, routing_path, _ = layers
    _, _, _, placement, _ = scenario()
    devices_path = build_layer(
        Stage.DEVICES,
        placement,
        {"D": Dimensions(width_m=0.1, height_m=0.08, depth_m=0.05)},
        FIXTURE,
        tmp_path / "layer_devices.ifc",
        "proj",
    )
    report = merge_layers(FIXTURE, [devices_path, panels_path, routing_path], tmp_path / "m.ifc")
    model = ifcopenshell.open(str(tmp_path / "m.ifc"))
    assert report.element_counts["IfcCableSegment"] == len(model.by_type("IfcCableSegment"))
    # cuống không bị sao chép thành phần tử thứ hai
    assert len(model.by_type("IfcProtectiveDevice")) == report.element_counts["IfcProtectiveDevice"]
    assert not [e for e in model.by_type("IfcRoot") if e.Description == EXTERNAL_REF]
    cb = model.by_guid(protective_device_global_id("proj", "circuit", "C1"))
    out_port = next(p for rel in cb.IsNestedBy for p in rel.RelatedObjects if p.Name == "out")
    (connection,) = out_port.ConnectedTo
    assert connection.RelatedPort.Nests[0].RelatingObject.is_a("IfcCableSegment")
    outlet = model.by_guid(placement.devices[0].ifc_global_id)
    assert any(rel.RelatingGroup.Name == "C1" for rel in outlet.HasAssignments)


def test_merge_without_referenced_layer_is_rejected(layers, tmp_path):
    _, routing_path, _ = layers
    with pytest.raises(MergeError, match="tham chiếu chéo layer"):
        merge_layers(FIXTURE, [routing_path], tmp_path / "m.ifc")


def test_carrier_sections_require_catalog_dimensions():
    _, _, sizing, _, snapshot = scenario()
    items = [
        i.model_copy(update={"specs": {k: v for k, v in i.specs.items() if k != "width_mm"}})
        if i.category == "tray"
        else i
        for i in snapshot.catalog
    ]
    with pytest.raises(StoreConflict) as error:
        carrier_sections(sizing, snapshot.model_copy(update={"catalog": items}))
    assert error.value.code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert {m["containment_id"] for m in error.value.details["items"]} == {"T1", "TR1"}
