"""Layer ``devices`` (docs/architecture.md §6.1–§6.3): thiết bị đầu cuối từ ``PlacementPayload``.

Mỗi thiết bị: lớp IFC theo ``device_type``, đặt tuyệt đối theo tọa độ thế giới, hình học
``IfcExtrudedAreaSolid`` (khối chữ nhật kích thước từ quy tắc playbook), ``IfcDistributionPort``
(``IfcRelNests``), ``Pset_MVP_Link`` (``HostGlobalId``, ``SpaceGlobalId``), ``Pset_MVP_Design``,
chứa trong đúng một ``IfcBuildingStorey``. GlobalId tất định.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from contracts.common import Dimensions
from contracts.placement import PlacedDevice
from ifc_engine.writers.common import LayerFile, property_set

PREDEFINED_TYPE: dict[str, str] = {
    "outlet": "POWEROUTLET",
    "light": "POINTSOURCE",
    "switch": "TOGGLESWITCH",
    "junction_box": "POWER",
    "appliance": "NOTDEFINED",
    "isolator": "SWITCHDISCONNECTOR",
}


def _point(model: Any, coords: Sequence[float]) -> Any:
    return model.create_entity("IfcCartesianPoint", Coordinates=[float(c) for c in coords])


def _direction(model: Any, ratios: Sequence[float]) -> Any:
    return model.create_entity("IfcDirection", DirectionRatios=[float(r) for r in ratios])


def _placement(layer: LayerFile, device: PlacedDevice, relative_to: Any = None) -> Any:
    model, k = layer.file, 1.0 / layer.scale
    yaw = math.radians(device.orientation.yaw_deg)
    location = (
        (0.0, 0.0, 0.0)
        if relative_to is not None
        else (
            device.position_m.x * k,
            device.position_m.y * k,
            device.position_m.z * k,
        )
    )
    return model.create_entity(
        "IfcLocalPlacement",
        PlacementRelTo=relative_to,
        RelativePlacement=model.create_entity(
            "IfcAxis2Placement3D",
            Location=_point(model, location),
            Axis=_direction(model, (0.0, 0.0, 1.0)),
            RefDirection=_direction(
                model, (round(math.cos(yaw), 12), round(math.sin(yaw), 12), 0.0)
            ),
        ),
    )


def _body(layer: LayerFile, size: Dimensions) -> Any:
    """Khối hộp tâm tại điểm đặt: profile chữ nhật rộng × sâu, đùn theo chiều cao."""
    model, k = layer.file, 1.0 / layer.scale
    profile = model.create_entity(
        "IfcRectangleProfileDef",
        ProfileType="AREA",
        Position=model.create_entity("IfcAxis2Placement2D", Location=_point(model, (0.0, 0.0))),
        XDim=size.width_m * k,
        YDim=size.depth_m * k,
    )
    solid = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=model.create_entity(
            "IfcAxis2Placement3D", Location=_point(model, (0.0, 0.0, -size.height_m * k / 2))
        ),
        ExtrudedDirection=_direction(model, (0.0, 0.0, 1.0)),
        Depth=size.height_m * k,
    )
    representation = model.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=layer.body_context,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[solid],
    )
    return model.create_entity("IfcProductDefinitionShape", Representations=[representation])


def write_devices(
    layer: LayerFile, devices: Sequence[PlacedDevice], sizes: Mapping[str, Dimensions]
) -> list[str]:
    """Ghi thiết bị vào layer; trả GlobalId các phần tử đã sinh (thiết bị + port)."""
    model = layer.file
    written: list[str] = []
    by_storey: dict[str, list[Any]] = {}
    for device in sorted(devices, key=lambda d: d.device_id):
        storey = layer.storeys.get(device.storey_id)
        if storey is None:
            raise ValueError(
                f"Tầng {device.storey_id} của {device.proposed_id} không có trong base"
            )
        size = sizes.get(device.device_id)
        if size is None:
            raise ValueError(f"Thiếu kích thước biểu diễn cho {device.proposed_id}")
        placement = _placement(layer, device)
        element = model.create_entity(
            device.ifc_class,
            GlobalId=device.ifc_global_id,
            Name=device.name or f"{device.device_type} {device.proposed_id}",
            ObjectType=device.device_type,
            ObjectPlacement=placement,
            Representation=_body(layer, size),
            PredefinedType=PREDEFINED_TYPE[device.device_type],
        )
        port = model.create_entity(
            "IfcDistributionPort",
            GlobalId=layer.gid(device.device_id, "port"),
            Name="Port",
            ObjectPlacement=_placement(layer, device, relative_to=placement),
            FlowDirection="SOURCEANDSINK" if device.device_type == "switch" else "SINK",
            PredefinedType="CABLE",
            SystemType="ELECTRICAL",
        )
        model.create_entity(
            "IfcRelNests",
            GlobalId=layer.gid(device.device_id, "nests"),
            RelatingObject=element,
            RelatedObjects=[port],
        )
        property_set(
            layer,
            element,
            "Pset_MVP_Link",
            {"HostGlobalId": device.host_id, "SpaceGlobalId": device.space_id},
        )
        property_set(
            layer,
            element,
            "Pset_MVP_Design",
            {
                "DeviceId": device.device_id,
                "ProposedId": device.proposed_id,
                "DeviceType": device.device_type,
                "LoadClassId": device.load_class_id,
                "TerminalClassId": device.terminal_class_id,
                "RequirementId": device.requirement_id,
                "PowerW": device.p_w,
                "PowerFactor": device.power_factor,
                "MountingHeightM": round(device.mounting_height_m, 6),
            },
        )
        by_storey.setdefault(device.storey_id, []).append(element)
        written += [element.GlobalId, port.GlobalId]
    for storey_id, elements in sorted(by_storey.items()):
        model.create_entity(
            "IfcRelContainedInSpatialStructure",
            GlobalId=layer.gid(storey_id, "contained"),
            RelatedElements=elements,
            RelatingStructure=layer.storeys[storey_id],
        )
    return written
