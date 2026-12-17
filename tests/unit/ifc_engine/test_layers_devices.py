"""F011 — layer ``devices`` tất định (``ifc_engine/layers.py``, ``writers/devices.py``)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element
import pytest

from contracts.common import Dimensions, EntityMeta, Point3, Stage
from contracts.placement import Orientation, PlacedDevice, PlacementPayload
from ifc_engine.ids import deterministic_global_id
from ifc_engine.layers import build_layer

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
HALL, GROUND = "3w0zWKm7n8SB1qbfwUzt0G", "1o0c33arXF9AEePDYchjCY"
PARTITION, CEILING = "3cUkl32yn9qRSPvBJVyWXt", "3cUkl32yn9qRSPvBJVyWgM"


def placed(n: int, kind: str, ifc_class: str, host: str, z: float) -> PlacedDevice:
    device_id = f"00000000-0000-0000-0000-{n:012d}"
    return PlacedDevice(
        device_id=device_id,
        proposed_id=f"p{n}",
        ifc_global_id=deterministic_global_id("proj", "devices", device_id, "element"),
        device_type=kind,
        ifc_class=ifc_class,
        space_id=HALL,
        storey_id=GROUND,
        host_id=host,
        position_m=Point3(x=3.0, y=-0.5 + n * 0.1, z=z),
        orientation=Orientation(yaw_deg=90),
        mounting_height_m=z,
        requirement_id=None,
        load_class_id="TẢI-001",
        terminal_class_id=None,
        p_w=12.0,
        power_factor=0.9,
        requires_supply=kind != "switch",
        meta=EntityMeta(origin="agent", inputs_fingerprint="a" * 64, updated_in_version=1),
    )


DEVICES = [
    placed(1, "outlet", "IfcOutlet", PARTITION, 0.4),
    placed(2, "light", "IfcLightFixture", CEILING, 2.2),
    placed(3, "switch", "IfcSwitchingDevice", PARTITION, 1.25),
]
SIZES = {d.device_id: Dimensions(width_m=0.1, height_m=0.08, depth_m=0.05) for d in DEVICES}


@pytest.fixture(scope="module")
def layer(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("layer") / "layer.ifc"
    return build_layer(
        Stage.DEVICES, PlacementPayload(devices=DEVICES), SIZES, FIXTURE, path, "proj"
    )


def test_layer_is_deterministic(layer, tmp_path):
    again = build_layer(
        Stage.DEVICES,
        PlacementPayload(devices=list(reversed(DEVICES))),
        SIZES,
        FIXTURE,
        tmp_path / "again.ifc",
        "proj",
    )
    assert (
        hashlib.sha256(again.read_bytes()).digest() == hashlib.sha256(layer.read_bytes()).digest()
    )


def test_layer_has_base_skeleton_and_reference_view(layer):
    model = ifcopenshell.open(str(layer))
    base = ifcopenshell.open(str(FIXTURE))
    assert model.schema == "IFC4"
    assert model.header.file_description.description == ("ViewDefinition [ReferenceView_V1.2]",)
    for kind in ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey"):
        assert {e.GlobalId for e in model.by_type(kind)} == {e.GlobalId for e in base.by_type(kind)}
    assert not model.by_type("IfcSpace") and not model.by_type("IfcWall")


def test_layer_devices_have_body_port_psets_and_storey(layer):
    model = ifcopenshell.open(str(layer))
    for device in DEVICES:
        element = model.by_guid(device.ifc_global_id)
        assert element.is_a(device.ifc_class)
        body = element.Representation.Representations[0]
        assert body.RepresentationIdentifier == "Body"
        has_shape = device.device_type != "appliance"  # M18
        assert body.Items[0].is_a("IfcMappedItem" if has_shape else "IfcExtrudedAreaSolid")
        assert [r.RelatingStructure.GlobalId for r in element.ContainedInStructure] == [GROUND]
        ports = [p for rel in element.IsNestedBy for p in rel.RelatedObjects]
        assert [p.is_a() for p in ports] == ["IfcDistributionPort"]
        link = ifcopenshell.util.element.get_pset(element, "Pset_MVP_Link")
        assert link["HostGlobalId"] == device.host_id and link["SpaceGlobalId"] == HALL
        design = ifcopenshell.util.element.get_pset(element, "Pset_MVP_Design")
        assert design["DeviceId"] == device.device_id
        # Tọa độ trong file theo đơn vị dự án (mm) = mét × 1000.
        location = element.ObjectPlacement.RelativePlacement.Location.Coordinates
        assert location[2] == pytest.approx(device.position_m.z * 1000)


def test_unknown_storey_is_rejected(tmp_path):
    bad = DEVICES[0].model_copy(update={"storey_id": "X" * 22})
    with pytest.raises(ValueError, match="Tầng"):
        build_layer(
            Stage.DEVICES, PlacementPayload(devices=[bad]), SIZES, FIXTURE, tmp_path / "x.ifc", "p"
        )
