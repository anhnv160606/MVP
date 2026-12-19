"""Tool đọc IFC cho Agent (docs/architecture.md §9.3), bind theo working model của lượt chạy.

Mọi tool trả ``ToolResult`` với contract ``contracts/project.py``; tọa độ thế giới, đơn vị mét.
Thiếu hình học → issue ``GEOMETRY_MISSING`` (warning), không suy đoán.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from contracts.common import ErrorCode, Issue, Page, Severity, ToolResult
from contracts.playbook import ObjectRule
from contracts.project import (
    Adjacency,
    BuildingSummary,
    ElementRef,
    Opening,
    Space,
    SpaceGeometry,
    Storey,
)
from ifc_engine.reader import BuildingReader


def geometry_missing(message: str, entity_id: str | None = None, **data: Any) -> Issue:
    return Issue(
        code=ErrorCode.GEOMETRY_MISSING,
        severity=Severity.WARNING,
        message=message,
        entity_type="space" if entity_id else "model",
        entity_id=entity_id,
        data=data,
    )


def summary_issues(summary: BuildingSummary) -> list[Issue]:
    """Cảnh báo §9.2: không có trần, không nhận diện được hộp kỹ thuật."""
    issues = []
    if not summary.has_ceilings:
        issues.append(
            geometry_missing(
                "Model không có IfcCovering(CEILING); tuyến trên trần dùng cao độ dự phòng.",
                missing="ceiling",
            )
        )
    if not summary.shaft_space_ids:
        issues.append(
            geometry_missing(
                "Không nhận diện được hộp kỹ thuật theo quy tắc playbook; trục đứng dùng phương án dự phòng.",
                missing="shaft",
            )
        )
    return issues


class IfcInspection:
    """Tool đọc IFC của một working model (một ``model_revision``)."""

    def __init__(
        self, path: str | Path, model_revision: str, object_rules: Iterable[ObjectRule] = ()
    ):
        self.path = Path(path)
        self.reader = BuildingReader(self.path, model_revision, object_rules)

    @property
    def model(self) -> Any:
        """Model ifcopenshell đang mở (cho writer Phase 1 cũ)."""
        return self.reader.model

    def ifc_get_building_summary(self) -> ToolResult[BuildingSummary]:
        """Summarise the pinned IFC: storeys (metres), room counts by normalised space type, whether ceilings exist, technical shaft spaces recognised by playbook rules and total floor area."""
        summary = self.reader.summary()
        return ToolResult[BuildingSummary](
            status="ok", data=summary, issues=summary_issues(summary)
        )

    def ifc_get_storeys(self) -> ToolResult[list[Storey]]:
        """List storeys sorted by elevation with GlobalId, name, elevation_m and height_m to the storey above (None for the top storey)."""
        return ToolResult[list[Storey]](status="ok", data=self.reader.storeys())

    def ifc_get_spaces(self, storey_id: str | None = None) -> ToolResult[list[Space]]:
        """List rooms (IfcSpace) with storey, names, normalised space_type from playbook rules (None when no rule matches), area_m2 and world bbox in metres; optionally only one storey GlobalId."""
        return ToolResult[list[Space]](status="ok", data=self.reader.spaces(storey_id))

    def ifc_get_space_geometry(self, space_id: str) -> ToolResult[SpaceGeometry]:
        """Room geometry in world metres: floor footprint polygon, floor_z_m, ceiling_z_m from IfcCovering(CEILING), bottom of the slab above, ceiling_zones (tran = ceiling of this storey, thong_tang = open to the storey above, ho_troi = open to the sky), and bounding walls with thickness, external flag and door/window GlobalIds."""
        geometry = self.reader.space_geometry(space_id)
        issues = []
        if geometry.ceiling_z_m is None:
            issues.append(
                geometry_missing(
                    "Phòng không có trần (IfcCovering CEILING).", space_id, missing="ceiling"
                )
            )
        if not geometry.walls:
            issues.append(
                geometry_missing("Không xác định được tường bao phòng.", space_id, missing="walls")
            )
        return ToolResult[SpaceGeometry](status="ok", data=geometry, issues=issues)

    def ifc_get_doors_windows(self, space_id: str) -> ToolResult[list[Opening]]:
        """List doors and windows on the walls bounding a room, with host wall GlobalId and world bbox in metres. Use them to keep devices clear of openings."""
        return ToolResult[list[Opening]](status="ok", data=self.reader.openings(space_id))

    def ifc_get_space_adjacency(self, space_id: str) -> ToolResult[list[Adjacency]]:
        """List rooms on the same storey separated from this room by a shared wall, with the shared wall GlobalIds and connecting door GlobalIds (geometric evidence)."""
        return ToolResult[list[Adjacency]](status="ok", data=self.reader.adjacency(space_id))

    def ifc_search_elements(
        self,
        ifc_class: str,
        storey_id: str | None = None,
        name_contains: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> ToolResult[list[ElementRef]]:
        """Page IFC products by class (e.g. IfcWall, IfcDoor, IfcStair), optional storey GlobalId and case-insensitive name substring; returns GlobalId, class, name, storey and world bbox. limit 1..200."""
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("offset phải ≥ 0; limit trong 1..200")
        items, total = self.reader.search(ifc_class, storey_id, name_contains, offset, limit)
        return ToolResult[list[ElementRef]](
            status="ok",
            data=items,
            page=Page(
                offset=offset,
                limit=limit,
                total=total,
                next_offset=offset + limit if offset + limit < total else None,
            ),
        )

    def tools(self) -> list[Any]:
        """Phương thức tool (đăng ký vào ``ToolRegistry``)."""
        return [
            self.ifc_get_building_summary,
            self.ifc_get_storeys,
            self.ifc_get_spaces,
            self.ifc_get_space_geometry,
            self.ifc_get_doors_windows,
            self.ifc_get_space_adjacency,
            self.ifc_search_elements,
        ]
