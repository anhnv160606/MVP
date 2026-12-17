"""Đọc nội thất / thiết bị vệ sinh từ IFC kiến trúc để đặt ổ cắm theo nội thất (F045, §10.10).

Dấu chân lấy nhanh từ lưới (``floor_plan.fast_footprint``), không qua kernel hình học khi được; rồi
lấy hình chữ nhật xoay nhỏ nhất (giữ hướng nội thất: cạnh dài/ngắn, cạnh tựa tường). Phòng chứa: quan
hệ chứa trực tiếp ``IfcSpace``, nếu không có thì tâm dấu chân nằm trong mặt bằng phòng cùng tầng.
Chỉ đọc; phân loại nội thất theo playbook nằm ở ``engines/devices/furniture.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

import ifcopenshell.util.element
import ifcopenshell.util.placement
import shapely

from contracts.common import Point3
from contracts.placement import FurnitureItem
from contracts.project import Space
from ifc_engine.floor_plan import fast_footprint
from ifc_engine.geometry import Point2, point_in_polygon
from ifc_engine.reader import BuildingReader

log = logging.getLogger(__name__)

# Lớp IFC4 chứa nội thất và thiết bị vệ sinh/gia dụng (IfcFurniture ⊂ IfcFurnishingElement,
# IfcSanitaryTerminal/IfcElectricAppliance ⊂ IfcFlowTerminal); proxy cho họ Revit chung chung.
FURNITURE_CLASSES = ("IfcFurnishingElement", "IfcFlowTerminal", "IfcBuildingElementProxy")
# Thiết bị điện có thể có sẵn trong IFC (M13): thêm bơm, thang máy.
EQUIPMENT_CLASSES = (*FURNITURE_CLASSES, "IfcFlowMovingDevice", "IfcTransportElement")
Z_TOLERANCE_M = (
    0.5  # sai lệch cao độ cho phép khi xét phần tử thuộc phòng (hình học, không phải giá trị điện)
)

# (lớp IFC, Name, ObjectType, tên kiểu) → có đọc phần tử không
Accept = Callable[[str, str | None, str | None, str | None], bool]


def _text(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


def _rooms(reader: BuildingReader, spaces: Sequence[Space]) -> list[tuple[Space, list[Point2]]]:
    rooms = []
    for space in spaces:
        found = reader.footprint(reader.element(space.space_id, "IfcSpace"))
        if found and len(found[0]) >= 3:
            rooms.append((space, found[0]))
    return rooms


def _outline(reader: BuildingReader, item: Any) -> list[tuple[float, float]] | None:
    polygons = fast_footprint(item, reader.scale)
    if polygons:
        shape = shapely.union_all(polygons)
    else:
        box = reader.bbox(item)
        if box is None:
            return None
        shape = shapely.box(box.min.x, box.min.y, box.max.x, box.max.y)
    rect = shape.minimum_rotated_rectangle
    if rect.geom_type != "Polygon" or rect.area <= 0:
        return None
    coords = list(rect.exterior.coords)[:4]
    return [(float(x), float(y)) for x, y in coords]


def _placement_z(reader: BuildingReader, item: Any) -> float:
    if item.ObjectPlacement is None:
        return 0.0
    matrix = ifcopenshell.util.placement.get_local_placement(item.ObjectPlacement)
    return float(matrix[2][3]) * reader.scale


def read_furniture(
    reader: BuildingReader,
    spaces: Sequence[Space],
    accept: Accept | None = None,
    classes: Sequence[str] = FURNITURE_CLASSES,
) -> list[FurnitureItem]:
    """Nội thất có dấu chân, sắp theo GlobalId. ``accept(ifc_class, name, object_type, type_name)``:
    chỉ dựng hình học cho phần tử được nhận (lọc theo playbook trước khi đọc lưới)."""
    rooms = _rooms(reader, spaces)
    space_ids = {s.space_id for s in spaces}
    seen: set[str] = set()
    items: list[FurnitureItem] = []
    elements = [e for cls in classes for e in reader.model.by_type(cls)]
    for element in sorted(elements, key=lambda e: e.GlobalId):
        if element.GlobalId in seen:
            continue
        seen.add(element.GlobalId)
        element_type = ifcopenshell.util.element.get_type(element)
        name = _text(element.Name)
        object_type = _text(getattr(element, "ObjectType", None))
        type_name = _text(element_type.Name) if element_type is not None else None
        if accept is not None and not accept(element.is_a(), name, object_type, type_name):
            continue
        outline = _outline(reader, element)
        if outline is None:
            log.warning(
                "Nội thất không có dấu chân, bỏ qua khi đặt ổ cắm",
                extra={"global_id": element.GlobalId, "ifc_class": element.is_a()},
            )
            continue
        z = _placement_z(reader, element)
        storey_id = reader.storey_of(element)
        items.append(
            FurnitureItem(
                element_id=element.GlobalId,
                ifc_class=element.is_a(),
                name=name,
                type_name=type_name,
                object_type=object_type,
                storey_id=storey_id,
                space_id=_locate(element, outline, z, storey_id, rooms, space_ids),
                outline=[Point3(x=x, y=y, z=z) for x, y in outline],
            )
        )
    return items


def _locate(
    element: Any,
    outline: list[tuple[float, float]],
    z: float,
    storey_id: str | None,
    rooms: list[tuple[Space, list[Point2]]],
    space_ids: set[str],
) -> str | None:
    container = ifcopenshell.util.element.get_container(element)
    if container is not None and container.is_a("IfcSpace"):
        return container.GlobalId if container.GlobalId in space_ids else None
    cx = sum(p[0] for p in outline) / len(outline)
    cy = sum(p[1] for p in outline) / len(outline)
    for space, polygon in rooms:
        if storey_id is not None and space.storey_id != storey_id:
            continue
        box = space.bbox
        if not (box.min.z - Z_TOLERANCE_M <= z <= box.max.z + Z_TOLERANCE_M):
            continue
        if point_in_polygon((cx, cy), polygon):
            return space.space_id
    return None
