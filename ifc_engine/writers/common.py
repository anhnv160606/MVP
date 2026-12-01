"""Khung chung của layer IFC (docs/architecture.md §6.1, §6.3).

Layer là file IFC4 độc lập: ``IfcProject/IfcSite/IfcBuilding/IfcBuildingStorey`` sao chép từ base
với **cùng GlobalId**, cùng đơn vị, context ``Model``/``Body``; header ReferenceView. Mọi GlobalId
hệ thống sinh và header là tất định → cùng đầu vào cho cùng file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import ifcopenshell
import ifcopenshell.util.placement
import ifcopenshell.util.unit

from ifc_engine.ids import deterministic_global_id

REFERENCE_VIEW = "ViewDefinition [ReferenceView_V1.2]"
FIXED_TIMESTAMP = "2000-01-01T00:00:00"  # header tất định (không phụ thuộc giờ hệ thống)


@dataclass
class LayerFile:
    file: Any  # ifcopenshell.file
    scale: float  # mét / đơn vị dự án
    body_context: Any
    storeys: dict[str, Any]  # GlobalId → IfcBuildingStorey của layer
    key: str  # tiền tố định danh tất định (project_id + stage)

    def gid(self, *parts: str) -> str:
        return deterministic_global_id(self.key, *parts)


def set_header(model: Any, name: str) -> None:
    model.header.file_description.description = (REFERENCE_VIEW,)
    model.header.file_name.name = name
    model.header.file_name.time_stamp = FIXED_TIMESTAMP


def _placement(layer: Any, matrix: Any, scale_to_units: float = 1.0) -> Any:
    origin = [float(v) * scale_to_units for v in matrix[:3, 3]]
    axis = [float(v) for v in matrix[:3, 2]]
    ref = [float(v) for v in matrix[:3, 0]]
    return layer.create_entity(
        "IfcLocalPlacement",
        PlacementRelTo=None,
        RelativePlacement=layer.create_entity(
            "IfcAxis2Placement3D",
            Location=layer.create_entity("IfcCartesianPoint", Coordinates=origin),
            Axis=layer.create_entity("IfcDirection", DirectionRatios=axis),
            RefDirection=layer.create_entity("IfcDirection", DirectionRatios=ref),
        ),
    )


def new_layer(base: Any, key: str, name: str) -> LayerFile:
    """Tạo layer rỗng có khung không gian của ``base`` (đặt tuyệt đối theo tọa độ thế giới)."""
    layer = ifcopenshell.file(schema="IFC4")
    set_header(layer, name)
    gid = lambda *parts: deterministic_global_id(key, *parts)  # noqa: E731
    project_base = base.by_type("IfcProject")[0]
    units = layer.add(project_base.UnitsInContext) if project_base.UnitsInContext else None
    origin = layer.create_entity(
        "IfcAxis2Placement3D",
        Location=layer.create_entity("IfcCartesianPoint", Coordinates=(0.0, 0.0, 0.0)),
    )
    model_context = layer.create_entity(
        "IfcGeometricRepresentationContext",
        ContextIdentifier=None,
        ContextType="Model",
        CoordinateSpaceDimension=3,
        Precision=1.0e-5,
        WorldCoordinateSystem=origin,
    )
    body = layer.create_entity(
        "IfcGeometricRepresentationSubContext",
        ContextIdentifier="Body",
        ContextType="Model",
        ParentContext=model_context,
        TargetView="MODEL_VIEW",
    )
    project = layer.create_entity(
        "IfcProject",
        GlobalId=project_base.GlobalId,
        Name=project_base.Name,
        RepresentationContexts=[model_context],
        UnitsInContext=units,
    )

    def copy_spatial(element: Any, extra: dict[str, Any]) -> Any:
        matrix = ifcopenshell.util.placement.get_local_placement(element.ObjectPlacement)
        return layer.create_entity(
            element.is_a(),
            GlobalId=element.GlobalId,
            Name=element.Name,
            ObjectPlacement=_placement(layer, matrix),
            CompositionType="ELEMENT",
            **extra,
        )

    site_base = base.by_type("IfcSite")[0]
    building_base = base.by_type("IfcBuilding")[0]
    site = copy_spatial(site_base, {})
    building = copy_spatial(building_base, {})
    storeys = {
        s.GlobalId: copy_spatial(s, {"Elevation": s.Elevation})
        for s in sorted(base.by_type("IfcBuildingStorey"), key=lambda s: s.GlobalId)
    }
    for parent, children, role in (
        (project, [site], "project"),
        (site, [building], "site"),
        (building, list(storeys.values()), "building"),
    ):
        layer.create_entity(
            "IfcRelAggregates",
            GlobalId=gid("aggregates", role),
            RelatingObject=parent,
            RelatedObjects=children,
        )
    scale = ifcopenshell.util.unit.calculate_unit_scale(base)
    return LayerFile(layer, scale, body, storeys, key)


def property_set(layer: LayerFile, element: Any, name: str, values: dict[str, Any]) -> None:
    """Pset với ``IfcLabel`` (chuỗi) / ``IfcReal`` (số); bỏ giá trị None. GlobalId tất định."""
    model = layer.file
    properties = []
    for key, value in values.items():
        if value is None:
            continue
        if isinstance(value, bool):
            nominal = model.create_entity("IfcBoolean", value)
        elif isinstance(value, int | float):
            nominal = model.create_entity("IfcReal", float(value))
        else:
            nominal = model.create_entity("IfcLabel", str(value))
        properties.append(
            model.create_entity("IfcPropertySingleValue", Name=key, NominalValue=nominal)
        )
    pset = model.create_entity(
        "IfcPropertySet",
        GlobalId=layer.gid(element.GlobalId, "pset", name),
        Name=name,
        HasProperties=properties,
    )
    model.create_entity(
        "IfcRelDefinesByProperties",
        GlobalId=layer.gid(element.GlobalId, "defines", name),
        RelatedObjects=[element],
        RelatingPropertyDefinition=pset,
    )
