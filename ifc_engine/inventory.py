"""Kiểm kê phần tử IFC kiến trúc để điền sẵn phiếu khảo sát (docs/architecture.md §9.4).

Chỉ đọc thuộc tính và điểm đặt (``ObjectPlacement``), không dựng hình học phần tử (nhanh với
mô hình có nội thất lưới lớn). Phòng chứa: quan hệ chứa trực tiếp ``IfcSpace``, nếu không có thì
điểm đặt nằm trong đa giác mặt bằng của phòng cùng tầng (và trong khoảng cao độ của phòng).
"""

from __future__ import annotations

from typing import Any

import ifcopenshell.util.element
import ifcopenshell.util.placement

from contracts.project import Space
from contracts.questionnaire import InventoryElement, ModelInventory
from ifc_engine.geometry import Point2, point_in_polygon
from ifc_engine.reader import BuildingReader

# Lớp kết cấu / bao che / phần tử phụ: không mang thông tin thiết bị cho phiếu khảo sát.
SKIPPED_CLASSES = (
    "IfcWall",
    "IfcSlab",
    "IfcBeam",
    "IfcColumn",
    "IfcMember",
    "IfcPlate",
    "IfcFooting",
    "IfcPile",
    "IfcOpeningElement",
    "IfcVirtualElement",
    "IfcCurtainWall",
    "IfcRoof",
    "IfcWindow",
    "IfcRailing",
    "IfcBuildingElementPart",
    "IfcReinforcingElement",
    "IfcFeatureElement",
)
Z_TOLERANCE_M = 0.5


def _text(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None


def _predefined(item: Any) -> str | None:
    value = _text(getattr(item, "PredefinedType", None))
    return None if value in ("NOTDEFINED", "USERDEFINED") else value


class _Locator:
    def __init__(self, reader: BuildingReader, spaces: list[Space]):
        self.reader = reader
        self.rooms: list[tuple[Space, list[Point2]]] = []
        for space in spaces:
            entity = reader.element(space.space_id, "IfcSpace")
            found = reader.footprint(entity)
            if found and len(found[0]) >= 3:
                self.rooms.append((space, found[0]))
        self.space_ids = {s.space_id for s in spaces}

    def locate(self, item: Any, storey_id: str | None) -> str | None:
        container = ifcopenshell.util.element.get_container(item)
        if container is not None and container.is_a("IfcSpace"):
            return container.GlobalId if container.GlobalId in self.space_ids else None
        if item.ObjectPlacement is None:
            return None
        matrix = ifcopenshell.util.placement.get_local_placement(item.ObjectPlacement)
        scale = self.reader.scale
        x, y, z = (float(matrix[i][3]) * scale for i in range(3))
        for space, polygon in self.rooms:
            if storey_id is not None and space.storey_id != storey_id:
                continue
            box = space.bbox
            if not (box.min.z - Z_TOLERANCE_M <= z <= box.max.z + Z_TOLERANCE_M):
                continue
            if point_in_polygon((x, y), polygon):
                return space.space_id
        return None


def read_inventory(reader: BuildingReader, spaces: list[Space]) -> ModelInventory:
    """Phần tử (trừ ``SKIPPED_CLASSES``) kèm tầng và phòng chứa, sắp theo GlobalId."""
    locator = _Locator(reader, spaces)
    elements = []
    for item in sorted(reader.model.by_type("IfcElement"), key=lambda e: e.GlobalId):
        if any(item.is_a(cls) for cls in SKIPPED_CLASSES):
            continue
        storey_id = reader.storey_of(item)
        element_type = ifcopenshell.util.element.get_type(item)
        elements.append(
            InventoryElement(
                element_id=item.GlobalId,
                ifc_class=item.is_a(),
                name=_text(item.Name),
                object_type=_text(getattr(item, "ObjectType", None)),
                type_name=_text(element_type.Name) if element_type is not None else None,
                predefined_type=_predefined(item),
                storey_id=storey_id,
                space_id=locator.locate(item, storey_id),
            )
        )
    projects = reader.model.by_type("IfcProject")
    project_name = None
    if projects:
        project_name = _text(projects[0].Name) or _text(projects[0].LongName)
    return ModelInventory(
        model_revision=reader.model_revision,
        project_name=project_name,
        storeys=reader.storeys(),
        elements=elements,
    )
