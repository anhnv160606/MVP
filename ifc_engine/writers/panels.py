"""Layer ``panels`` (docs/architecture.md §6.2, §11.4 ``panel_apply``, §12.6 ``design_apply``): tủ điện.

Mỗi tủ một ``IfcElectricDistributionBoard`` (``SWITCHBOARD`` cho tủ tổng, ``DISTRIBUTIONBOARD``
cho tủ tầng/phụ) hình hộp tại ``location``: ``position_m`` là tâm mặt sau tủ,
``orientation.yaw_deg`` là pháp tuyến hướng ra phòng; hộp chạy từ mặt sau theo pháp tuyến một
đoạn bằng chiều sâu. Chứa trong ``IfcBuildingStorey`` của tủ; ``Pset_MVP_Link`` cho phòng/tường.

- Sơ bộ (Phase 2): kích thước ``envelope_m``, ``Pset_MVP_Design.Status = "preliminary"``, chưa có
  thiết bị bảo vệ.
- Cuối (duyệt sizing, F028): kích thước tủ thật ``PanelSelection.cabinet_dimensions_m``,
  ``Status = "final"``; mỗi CB/RCCB/RCBO một ``IfcProtectiveDevice`` aggregate vào tủ
  (``IfcRelAggregates``), cùng tầng với tủ, hai port ``in`` (SINK) / ``out`` (SOURCE). Hình học thiết
  bị: lát cắt của hộp tủ theo bề rộng, tỉ lệ số mô đun (không thêm kích thước nào ngoài tủ).

GlobalId tất định (``protective_device_global_id`` dùng được từ layer khác).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from contracts.common import Dimensions
from contracts.panels import Panel
from contracts.sizing import PanelSelection, ProtectionSpec
from ifc_engine.ids import deterministic_global_id
from ifc_engine.writers.common import (
    LayerFile,
    body_shape,
    direction,
    nest_ports,
    point,
    property_set,
)

PREDEFINED_TYPE: dict[str, str] = {
    "main": "SWITCHBOARD",
    "storey": "DISTRIBUTIONBOARD",
    "sub": "DISTRIBUTIONBOARD",
}
PROTECTIVE_TYPE: dict[str, str] = {
    "mcb": "CIRCUITBREAKER",
    "mccb": "CIRCUITBREAKER",
    "rccb": "RESIDUALCURRENTSWITCH",
    "rcbo": "RESIDUALCURRENTCIRCUITBREAKER",
    "isolator": "NOTDEFINED",
}
PRELIMINARY = "preliminary"
FINAL = "final"
PORT_IN, PORT_OUT = "in", "out"
# Thứ tự thiết bị trong tủ (trái → phải): CB tổng, CB đầu feeder ra, RCCB, CB mạch nhánh.
ROLE_ORDER = {"main": 0, "feeder": 1, "rcd": 2, "circuit": 3}


@dataclass(frozen=True)
class PanelDevice:
    """Một thiết bị bảo vệ đặt trong tủ ``panel_id`` (``role`` ∈ main/feeder/rcd/circuit)."""

    panel_id: str
    role: str
    owner_id: str  # panel_id (main), feeder_id, rcd_group_id, circuit_id
    name: str
    protection: ProtectionSpec
    order: int = 0  # số thứ tự mạch (sắp xếp trong tủ)


def protective_device_key(device_role: str, owner_id: str) -> str:
    return f"protection:{device_role}:{owner_id}"


def protective_device_global_id(project_key: str, device_role: str, owner_id: str) -> str:
    """GlobalId của CB trong layer ``panels`` (``project_key`` = project_id)."""
    return deterministic_global_id(
        f"{project_key}:panels", protective_device_key(device_role, owner_id), "element"
    )


def protective_port_global_id(project_key: str, device_role: str, owner_id: str, port: str) -> str:
    return deterministic_global_id(
        f"{project_key}:panels", protective_device_key(device_role, owner_id), "port", port
    )


def board_global_id(project_key: str, panel_id: str) -> str:
    return deterministic_global_id(f"{project_key}:panels", panel_id, "element")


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
            Location=point(model, (p.x * k, p.y * k, p.z * k)),
            Axis=direction(model, (0.0, 0.0, 1.0)),
            RefDirection=direction(
                model, (round(math.cos(yaw), 12), round(math.sin(yaw), 12), 0.0)
            ),
        ),
    )


def _box(layer: LayerFile, size: Dimensions, y_center_m: float = 0.0) -> Any:
    """Hộp: trục X cục bộ = pháp tuyến (chiều sâu), Y = chiều rộng, Z = chiều cao (tâm ở z=0)."""
    model, k = layer.file, 1.0 / layer.scale
    profile = model.create_entity(
        "IfcRectangleProfileDef",
        ProfileType="AREA",
        Position=model.create_entity(
            "IfcAxis2Placement2D",
            Location=point(model, (size.depth_m * k / 2, y_center_m * k)),
        ),
        XDim=size.depth_m * k,
        YDim=size.width_m * k,
    )
    solid = model.create_entity(
        "IfcExtrudedAreaSolid",
        SweptArea=profile,
        Position=model.create_entity(
            "IfcAxis2Placement3D", Location=point(model, (0.0, 0.0, -size.height_m * k / 2))
        ),
        ExtrudedDirection=direction(model, (0.0, 0.0, 1.0)),
        Depth=size.height_m * k,
    )
    return body_shape(layer, [solid], "SweptSolid")


def _write_devices(
    layer: LayerFile, board: Any, panel: Panel, size: Dimensions, devices: Sequence[PanelDevice]
) -> list[Any]:
    model = layer.file
    ordered = sorted(devices, key=lambda d: (ROLE_ORDER.get(d.role, 9), d.order, d.owner_id))
    total = sum(max(d.protection.modules, 0.0) for d in ordered)
    created: list[Any] = []
    left = -size.width_m / 2
    for device in ordered:
        share = device.protection.modules / total if total > 0 else 1.0 / len(ordered)
        width = size.width_m * share
        key = protective_device_key(device.role, device.owner_id)
        placement = model.create_entity(
            "IfcLocalPlacement",
            PlacementRelTo=board.ObjectPlacement,
            RelativePlacement=model.create_entity(
                "IfcAxis2Placement3D", Location=point(model, (0.0, 0.0, 0.0))
            ),
        )
        spec = device.protection
        element = model.create_entity(
            "IfcProtectiveDevice",
            GlobalId=layer.gid(key, "element"),
            Name=device.name,
            ObjectType=spec.kind,
            ObjectPlacement=placement,
            Representation=_box(
                layer,
                Dimensions(width_m=width, height_m=size.height_m, depth_m=size.depth_m),
                left + width / 2,
            ),
            PredefinedType=PROTECTIVE_TYPE[spec.kind],
        )
        left += width
        nest_ports(layer, element, key, [(PORT_IN, "SINK"), (PORT_OUT, "SOURCE")], placement)
        property_set(
            layer,
            element,
            "Pset_MVP_Design",
            {
                "PanelId": panel.panel_id,
                "Role": device.role,
                "OwnerId": device.owner_id,
                "ProtectiveDeviceId": spec.protective_device_id,
                "CatalogId": spec.catalog_id,
                "Kind": spec.kind,
                "InA": spec.in_a,
                "Poles": spec.poles,
                "Curve": spec.curve,
                "BreakingCapacityKA": spec.breaking_capacity_ka,
                "IdnMA": spec.idn_ma,
                "RcdType": spec.rcd_type,
                "Modules": spec.modules,
                "Status": FINAL,
            },
        )
        created.append(element)
    if created:
        model.create_entity(
            "IfcRelAggregates",
            GlobalId=layer.gid(panel.panel_id, "aggregates", "protection"),
            RelatingObject=board,
            RelatedObjects=created,
        )
    return created


def write_panels(
    layer: LayerFile,
    panels: Sequence[Panel],
    selections: Mapping[str, PanelSelection] | None = None,
    devices: Sequence[PanelDevice] = (),
) -> list[str]:
    """Ghi tủ vào layer; trả GlobalId đã sinh. Tủ chưa có vị trí → ``ValueError``.

    ``selections`` (``panel_id → PanelSelection``) có mặt → bản cuối (sau sizing): mọi tủ phải có
    lựa chọn vỏ tủ, ``Status="final"`` và ghi ``devices`` (thiết bị bảo vệ) vào tủ của chúng."""
    model = layer.file
    final = selections is not None
    written: list[str] = []
    by_storey: dict[str, list[Any]] = {}
    by_panel: dict[str, list[PanelDevice]] = {}
    for device in devices:
        by_panel.setdefault(device.panel_id, []).append(device)
    unknown = sorted(set(by_panel) - {p.panel_id for p in panels})
    if unknown:
        raise ValueError(f"Thiết bị bảo vệ thuộc tủ không có trong phương án: {unknown}")
    for panel in sorted(panels, key=lambda p: p.panel_id):
        if panel.location is None:
            raise ValueError(f"Tủ {panel.name} chưa có vị trí")
        storey = layer.storeys.get(panel.storey_id)
        if storey is None:
            raise ValueError(f"Tầng {panel.storey_id} của tủ {panel.name} không có trong base")
        selection = selections.get(panel.panel_id) if selections is not None else None
        if final and selection is None:
            raise ValueError(f"Tủ {panel.name} chưa có lựa chọn vỏ tủ (sizing)")
        size = selection.cabinet_dimensions_m if selection is not None else panel.envelope_m
        element = model.create_entity(
            "IfcElectricDistributionBoard",
            GlobalId=layer.gid(panel.panel_id, "element"),
            Name=panel.name,
            ObjectType=panel.role,
            ObjectPlacement=_placement(layer, panel),
            Representation=_box(layer, size),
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
        design: dict[str, Any] = {
            "PanelId": panel.panel_id,
            "PanelRole": panel.role,
            "Phases": ",".join(panel.phases),
            "Mounting": panel.location.mounting,
            "WidthM": round(size.width_m, 6),
            "HeightM": round(size.height_m, 6),
            "DepthM": round(size.depth_m, 6),
            "Status": FINAL if final else PRELIMINARY,
        }
        if selection is not None:
            design |= {
                "CabinetCatalogId": selection.cabinet_catalog_id,
                "ModulesUsed": selection.modules_used,
                "ModulesAvailable": selection.modules_available,
                "SparePct": selection.spare_pct,
                "BusbarIkMaxKA": selection.busbar_ik_max_ka,
            }
        property_set(layer, element, "Pset_MVP_Design", design)
        parts = _write_devices(layer, element, panel, size, by_panel.get(panel.panel_id, []))
        by_storey.setdefault(panel.storey_id, []).extend([element, *parts])
        written += [element.GlobalId, *(p.GlobalId for p in parts)]
    for storey_id, elements in sorted(by_storey.items()):
        model.create_entity(
            "IfcRelContainedInSpatialStructure",
            GlobalId=layer.gid(storey_id, "contained"),
            RelatedElements=elements,
            RelatingStructure=layer.storeys[storey_id],
        )
    return written
