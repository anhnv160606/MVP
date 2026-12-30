"""Tool ngữ cảnh đặt thiết bị (docs/architecture.md §10.3): ``ifc_get_placement_context``,
``ifc_list_placed_devices``. Đọc model đã ghim + draft/approved ``devices`` trên ``design_revisions``."""

from __future__ import annotations

from typing import Any

from contracts.common import Page, ToolResult
from contracts.placement import ListedDevice, PlacementContext
from contracts.project import BBox3, ElementRef, Opening, Space, SpaceGeometry, WallFace
from ifc_engine.geometry import point_in_polygon
from tools.phase1.placement_drafts import PlacementService


def _xy(point: Any) -> list[float]:
    return [round(point.x, 3), round(point.y, 3)]


def _box(box: BBox3) -> dict[str, list[float]]:
    return {
        "min_m": [*_xy(box.min), round(box.min.z, 3)],
        "max_m": [*_xy(box.max), round(box.max.z, 3)],
    }


def compact_wall(wall: WallFace) -> dict[str, Any]:
    return {
        "wall_id": wall.wall_id,
        "start_m": _xy(wall.start),
        "end_m": _xy(wall.end),
        "thickness_m": round(wall.thickness_m, 3),
        "height_m": round(wall.height_m, 3),
    }


def compact_opening(opening: Opening) -> dict[str, Any]:
    row: dict[str, Any] = {
        "element_id": opening.element_id,
        "kind": opening.kind,
        "host_wall_id": opening.host_wall_id,
        **_box(opening.bbox),
    }
    if opening.handle_dir is not None:
        row["handle_dir"] = [round(v, 3) for v in opening.handle_dir]
    return row


def compact_furniture(item: ElementRef) -> dict[str, Any]:
    row: dict[str, Any] = {"element_id": item.element_id, "name": item.name}
    return row if item.bbox is None else {**row, **_box(item.bbox)}


MAX_LISTED = 40  # số phòng kể ra khi space_id sai, để bên gọi chọn lại được ngay


class PlacementContextTools:
    def __init__(self, service: PlacementService):
        self.service = service
        self.reader = service.reader

    def _devices(self) -> tuple[str, list[Any]]:
        latest = self.service.latest()
        source = "approved" if latest and latest["review_status"] == "approved" else "draft"
        return source, self.service.payload_of(latest).devices

    def _space(self, space_id: str) -> Space:
        spaces = self.reader.spaces()
        space = next((s for s in spaces if s.space_id == space_id), None)
        if space is None:
            known = "; ".join(
                f"{s.space_id} = {s.long_name or s.name}" for s in spaces[:MAX_LISTED]
            )
            more = f"; và {len(spaces) - MAX_LISTED} phòng nữa" if len(spaces) > MAX_LISTED else ""
            raise ValueError(
                f"space_id không phải IfcSpace của model: {space_id}. Các phòng có thật: {known}{more}"
            )
        return space

    def _furniture(self, space: Space, geometry: SpaceGeometry) -> list[ElementRef]:
        """``IfcFurniture`` cùng tầng có tâm nằm trong mặt bằng phòng."""
        polygon = [(p.x, p.y) for p in geometry.footprint]
        furniture, _ = self.reader.search("IfcFurniture", space.storey_id, None, 0, 200)
        return [
            item
            for item in furniture
            if item.bbox is not None
            and point_in_polygon(
                ((item.bbox.min.x + item.bbox.max.x) / 2, (item.bbox.min.y + item.bbox.max.y) / 2),
                polygon,
            )
        ]

    def compact_context(self, space_id: str) -> ToolResult[dict[str, Any]]:
        """Bản rút gọn cho host: chỉ tường, cửa, nội thất của phòng (mét, làm tròn mm)."""
        space = self._space(space_id)
        geometry = self.service.geometry(space_id)
        return ToolResult[dict[str, Any]](
            status="ok",
            data={
                "space_id": space_id,
                "walls": [compact_wall(w) for w in geometry.walls],
                "openings": [compact_opening(o) for o in self.service.openings(space_id)],
                "furniture": [compact_furniture(f) for f in self._furniture(space, geometry)],
            },
        )

    def ifc_get_placement_context(self, space_id: str) -> ToolResult[PlacementContext]:
        """Everything needed to place devices in one room (world metres): space, floor footprint, floor/ceiling heights, bounding walls usable as hosts, ceiling/slab host GlobalIds, doors/windows to avoid, devices already in the draft and furniture hints."""
        space = self._space(space_id)
        geometry = self.service.geometry(space_id)
        _source, devices = self._devices()
        return ToolResult[PlacementContext](
            status="ok",
            data=PlacementContext(
                space=space,
                geometry=geometry,
                openings=self.service.openings(space_id),
                candidate_hosts=geometry.walls,
                ceiling_host_ids=self.reader.ceiling_host_ids(space_id),
                existing_devices=[d for d in devices if d.space_id == space_id],
                furniture_hints=self._furniture(space, geometry),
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
