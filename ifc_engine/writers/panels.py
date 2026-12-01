"""Layer ``panels`` (docs/architecture.md §6.2, §11.4 ``panel_apply``): tủ điện sơ bộ.

Mỗi tủ một ``IfcElectricDistributionBoard`` (``SWITCHBOARD`` cho tủ tổng, ``DISTRIBUTIONBOARD``
cho tủ tầng/phụ) hình hộp theo ``envelope_m`` tại ``location``: ``position_m`` là tâm mặt sau tủ,
``orientation.yaw_deg`` là pháp tuyến hướng ra phòng; hộp chạy từ mặt sau theo pháp tuyến một
đoạn bằng chiều sâu. ``Pset_MVP_Design.Status = "preliminary"``; chưa có ``IfcProtectiveDevice``.
Chứa trong ``IfcBuildingStorey`` của tủ; ``Pset_MVP_Link`` cho phòng/tường. GlobalId tất định.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from contracts.panels import Panel
from ifc_engine.writers.common import LayerFile, property_set

PREDEFINED_TYPE: dict[str, str] = {
    "main": "SWITCHBOARD",
    "storey": "DISTRIBUTIONBOARD",
    "sub": "DISTRIBUTIONBOARD",
}
PRELIMINARY = "preliminary"


def _point(model: Any, coords: Sequence[float]) -> Any:
    return model.create_entity("IfcCartesianPoint", Coordinates=[float(c) for c in coords])


def _direction(model: Any, ratios: Sequence[float]) -> Any:
    return model.create_entity("IfcDirection", DirectionRatios=[float(r) for r in ratios])


def _placement(layer: LayerFile, panel: Panel) -> Any:
    assert panel.location is not None
    model, k = layer.file, 1.0 / layer.scale
    p = panel.location.position_m
    yaw = math.radians(panel.location.orientation.yaw_deg)
    return model.create_entity(
        "IfcLocalPlacement",
        PlacementRelTo=None,
        RelativePlacement=model.create_entity(
            "IfcAxis2Placement3D",
            Location=_point(model, (p.x * k, p.y * k, p.z * k)),
            Axis=_direction(model, (0.0, 0.0, 1.0)),
            RefDirection=_direction(
                model, (round(math.cos(yaw), 12), round(math.sin(yaw), 12), 0.0)
            ),
        ),
    )


def _body(layer: LayerFile, panel: Panel) -> Any:
    """Hộp: trục X cục bộ = pháp tuyến (chiều sâu), Y = chiều rộng, Z = chiều cao (tâm ở z=0)."""
    model, k = layer.file, 1.0 / layer.scale
    env = panel.envelope_m
    profile = model.create_entity(
        "IfcRectangleProfileDef",
        ProfileType="AREA",
        Position=model.create_entity(
            "IfcAxis2Placement2D", Location=_point(model, (env.depth_m * k / 2, 0.0))
        ),
        XDim=env.depth_m * k,
        YDim=env.width_m * k,
    )
    solid = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=model.create_entity(
            "IfcAxis2Placement3D", Location=_point(model, (0.0, 0.0, -env.height_m * k / 2))
        ),
        ExtrudedDirection=_direction(model, (0.0, 0.0, 1.0)),
        Depth=env.height_m * k,
    )
    representation = model.create_entity(
        "IfcShapeRepresentation",
        ContextOfItems=layer.body_context,
        RepresentationIdentifier="Body",
        RepresentationType="SweptSolid",
        Items=[solid],
    )
    return model.create_entity("IfcProductDefinitionShape", Representations=[representation])


def write_panels(layer: LayerFile, panels: Sequence[Panel]) -> list[str]:
    """Ghi tủ vào layer; trả GlobalId đã sinh. Tủ chưa có vị trí → ``ValueError``."""
    model = layer.file
    written: list[str] = []
    by_storey: dict[str, list[Any]] = {}
    for panel in sorted(panels, key=lambda p: p.panel_id):
        if panel.location is None:
            raise ValueError(f"Tủ {panel.name} chưa có vị trí")
        storey = layer.storeys.get(panel.storey_id)
        if storey is None:
            raise ValueError(f"Tầng {panel.storey_id} của tủ {panel.name} không có trong base")
        element = model.create_entity(
            "IfcElectricDistributionBoard",
            GlobalId=layer.gid(panel.panel_id, "element"),
            Name=panel.name,
            ObjectType=panel.role,
            ObjectPlacement=_placement(layer, panel),
            Representation=_body(layer, panel),
            PredefinedType=PREDEFINED_TYPE[panel.role],
        )
        property_set(
            layer,
            element,
            "Pset_MVP_Link",
            {
                "HostGlobalId": panel.location.host_id,
                "SpaceGlobalId": panel.location.space_id,
            },
        )
        property_set(
            layer,
            element,
            "Pset_MVP_Design",
            {
                "PanelId": panel.panel_id,
                "PanelRole": panel.role,
                "Phases": ",".join(panel.phases),
                "Mounting": panel.location.mounting,
                "WidthM": round(panel.envelope_m.width_m, 6),
                "HeightM": round(panel.envelope_m.height_m, 6),
                "DepthM": round(panel.envelope_m.depth_m, 6),
                "Status": PRELIMINARY,
            },
        )
        by_storey.setdefault(panel.storey_id, []).append(element)
        written.append(element.GlobalId)
    for storey_id, elements in sorted(by_storey.items()):
        model.create_entity(
            "IfcRelContainedInSpatialStructure",
            GlobalId=layer.gid(storey_id, "contained"),
            RelatedElements=elements,
            RelatingStructure=layer.storeys[storey_id],
        )
    return written
