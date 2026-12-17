"""Ghi hình của thư viện ``ifc_engine/shapes`` vào layer IFC (docs/architecture.md §6.5).

Mỗi hình (biến thể + kích thước) một ``IfcRepresentationMap``; thiết bị dùng lại qua ``IfcMappedItem``. Mỗi màu
một ``IfcTriangulatedFaceSet`` gắn ``IfcStyledItem``. Phép quay và dời nằm ở ``MappingTarget``, nên
``ObjectPlacement`` và port của thiết bị không đổi.
"""

from __future__ import annotations

import math
from typing import Any

from ifc_engine.shapes import Color, Shape
from ifc_engine.writers.common import LayerFile, direction, point


def _style(layer: LayerFile, color: Color) -> Any:
    if color.name not in layer.styles:
        model = layer.file
        rgb = dict(zip(("Red", "Green", "Blue"), color.rgb, strict=True))
        layer.styles[color.name] = model.create_entity(
            "IfcSurfaceStyle",
            Name=color.name,
            Side="BOTH",
            Styles=[
                model.create_entity(
                    "IfcSurfaceStyleRendering",
                    SurfaceColour=model.create_entity("IfcColourRgb", **rgb),
                    Transparency=round(1.0 - color.opacity, 6),
                    ReflectanceMethod="NOTDEFINED",
                )
            ],
        )
    return layer.styles[color.name]


def _shape_map(layer: LayerFile, shape: Shape) -> Any:
    if shape.key in layer.shape_maps:
        return layer.shape_maps[shape.key]
    model, k = layer.file, 1.0 / layer.scale
    items = []
    for part in shape.parts:
        item = model.create_entity(
            "IfcTriangulatedFaceSet",
            Coordinates=model.create_entity(
                "IfcCartesianPointList3D",
                CoordList=[[round(c * k, 6) for c in v] for v in part.vertices],
            ),
            Closed=True,
            CoordIndex=[[i + 1 for i in t] for t in part.triangles],
        )
        model.create_entity("IfcStyledItem", Item=item, Styles=[_style(layer, part.color)])
        items.append(item)
    created = model.create_entity(
        "IfcRepresentationMap",
        MappingOrigin=model.create_entity(
            "IfcAxis2Placement3D", Location=point(model, (0.0, 0.0, 0.0))
        ),
        MappedRepresentation=model.create_entity(
            "IfcShapeRepresentation",
            ContextOfItems=layer.body_context,
            RepresentationIdentifier="Body",
            RepresentationType="Tessellation",
            Items=items,
        ),
    )
    layer.shape_maps[shape.key] = created
    return created


def mapped_body(
    layer: LayerFile,
    shape: Shape,
    turn_deg: float = 0.0,
    origin_m: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> Any:
    """Biểu diễn ``Body`` dùng chung hình: quay ``turn_deg`` quanh Z rồi đặt tại ``origin_m``, trong hệ tọa độ
    của phần tử."""
    model, k = layer.file, 1.0 / layer.scale
    cos, sin = (
        round(math.cos(math.radians(turn_deg)), 12),
        round(math.sin(math.radians(turn_deg)), 12),
    )
    item = model.create_entity(
        "IfcMappedItem",
        MappingSource=_shape_map(layer, shape),
        MappingTarget=model.create_entity(
            "IfcCartesianTransformationOperator3D",
            Axis1=direction(model, (cos, sin, 0.0)),
            Axis2=direction(model, (-sin, cos, 0.0)),
            LocalOrigin=point(model, [round(c * k, 6) for c in origin_m]),
            Scale=1.0,
            Axis3=direction(model, (0.0, 0.0, 1.0)),
        ),
    )
    return model.create_entity(
        "IfcProductDefinitionShape",
        Representations=[
            model.create_entity(
                "IfcShapeRepresentation",
                ContextOfItems=layer.body_context,
                RepresentationIdentifier="Body",
                RepresentationType="MappedRepresentation",
                Items=[item],
            )
        ],
    )
