"""Tool ngữ cảnh đặt thiết bị (docs/architecture.md §10.3): ``ifc_get_placement_context``,
``ifc_list_placed_devices``. Đọc model đã ghim + draft/approved ``devices`` trên ``design_revisions``."""

from __future__ import annotations

from typing import Any

from contracts.common import Page, ToolResult
from contracts.placement import ListedDevice, PlacementContext
from ifc_engine.geometry import point_in_polygon
from tools.phase1.placement_drafts import PlacementService


class PlacementContextTools:
    def __init__(self, service: PlacementService):
        self.service = service
        self.reader = service.reader

    def _devices(self) -> tuple[str, list[Any]]:
        latest = self.service.latest()
        source = "approved" if latest and latest["review_status"] == "approved" else "draft"
        return source, self.service.payload_of(latest).devices

    def ifc_get_placement_context(self, space_id: str) -> ToolResult[PlacementContext]:
        """Everything needed to place devices in one room (world metres): space, floor footprint, floor/ceiling heights, bounding walls usable as hosts, ceiling/slab host GlobalIds, doors/windows to avoid, devices already in the draft and furniture hints."""
        space = next((s for s in self.reader.spaces() if s.space_id == space_id), None)
        if space is None:
            raise ValueError(f"space_id không phải IfcSpace của model: {space_id}")
        geometry = self.service.geometry(space_id)
        polygon = [(p.x, p.y) for p in geometry.footprint]
        furniture, _ = self.reader.search("IfcFurniture", space.storey_id, None, 0, 200)
        hints = [
            item
            for item in furniture
            if item.bbox is not None
            and point_in_polygon(
                ((item.bbox.min.x + item.bbox.max.x) / 2, (item.bbox.min.y + item.bbox.max.y) / 2),
                polygon,
            )
        ]
        _source, devices = self._devices()
        return ToolResult[PlacementContext](
            status="ok",
            data=PlacementContext(
                space=space,
                geometry=geometry,
                openings=self.reader.openings(space_id),
                candidate_hosts=geometry.walls,
                ceiling_host_ids=self.reader.ceiling_host_ids(space_id),
                existing_devices=[d for d in devices if d.space_id == space_id],
                furniture_hints=hints,
            ),
        )

    def ifc_list_placed_devices(
        self,
        storey_id: str | None = None,
        space_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> ToolResult[list[ListedDevice]]:
        """Page devices of the current devices plan (draft, or approved when the stage is approved), optionally filtered by storey or space GlobalId."""
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("offset ≥ 0; limit 1..200")
        source, devices = self._devices()
        selected = [
            d
            for d in devices
            if (storey_id is None or d.storey_id == storey_id)
            and (space_id is None or d.space_id == space_id)
        ]
        return ToolResult[list[ListedDevice]](
            status="ok",
            data=[ListedDevice(source=source, device=d) for d in selected[offset : offset + limit]],  # type: ignore[arg-type]
            page=Page(
                offset=offset,
                limit=limit,
                total=len(selected),
                next_offset=offset + limit if offset + limit < len(selected) else None,
            ),
        )

    def tools(self) -> list[Any]:
        return [self.ifc_get_placement_context, self.ifc_list_placed_devices]
