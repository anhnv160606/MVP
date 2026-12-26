"""Tool Phase 2 ``panel_suggest_location`` (docs/architecture.md §11.4).

Bind với ``PanelDesignContext`` đã ghim, ``BuildingReader`` của working model (đã có thiết bị)
và danh sách thiết bị đã đặt; dựng ``StoreyGeometry`` rồi gọi engine thuần.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from contracts.common import Dimensions, ErrorCode, Issue, Point3, Severity, ToolResult
from contracts.panels import PanelDesignContext, SuggestLocationInput, SuggestLocationOutput
from contracts.placement import PlacedDevice
from contracts.project import Opening, Space, SpaceGeometry
from engines.circuits.common import PlaybookBlocked
from engines.devices.furniture import FURNISHING_CLASSES
from engines.location.panel_location import Furniture, StoreyGeometry, suggest_location
from engines.routing.graph import InferredArea, inferred_areas
from ifc_engine.floor_plan import fast_z_range
from ifc_engine.furniture import read_furniture
from ifc_engine.reader import SHAFT_SPACE_TYPE, BuildingReader
from tools.phase3.routing_graph import obstacles


def _furniture(reader: BuildingReader, spaces: Sequence[Space]) -> list[Furniture]:
    """Nội thất của các phòng, kèm khoảng cao độ lấy thẳng từ lưới (kernel mất hàng phút với họ Revit)."""
    return reader.cached(
        "panel_furniture",
        [s.space_id for s in spaces],
        list[Furniture],
        lambda: _read_furniture(reader, spaces),
    )


def _read_furniture(reader: BuildingReader, spaces: Sequence[Space]) -> list[Furniture]:
    found = []
    for item in read_furniture(reader, spaces, lambda cls, *_: cls in FURNISHING_CLASSES):
        element = reader.element(item.element_id, item.ifc_class)
        z_range = fast_z_range(element, reader.scale)
        if z_range is None:
            box = reader.bbox(element)
            if box is None:
                continue
            z_range = box.min.z, box.max.z
        found.append(
            Furniture(
                element_id=item.element_id,
                name=item.name,
                outline=tuple((p.x, p.y) for p in item.outline),
                z_min_m=z_range[0],
                z_max_m=z_range[1],
            )
        )
    return found


def spaces_near(
    reader: BuildingReader, storey_id: str, x_m: float, y_m: float, radius_m: float
) -> list[str]:
    """Phòng có hộp bao cách điểm không quá ``radius_m``: đủ để kiểm một vị trí tủ mà không đọc cả tầng."""
    return [
        s.space_id
        for s in reader.spaces(storey_id)
        if s.bbox is not None
        and s.bbox.min.x - radius_m <= x_m <= s.bbox.max.x + radius_m
        and s.bbox.min.y - radius_m <= y_m <= s.bbox.max.y + radius_m
    ]


def storey_geometry(
    reader: BuildingReader,
    storey_id: str,
    devices: Sequence[PlacedDevice] = (),
    space_ids: Sequence[str] | None = None,
) -> StoreyGeometry:
    """Phòng, mặt tường, cửa, nội thất của một tầng (hoặc chỉ các phòng ``space_ids``); tâm hộp kỹ thuật
    (``hop_ky_thuat``) làm điểm trục."""
    spaces = [s for s in reader.spaces(storey_id) if space_ids is None or s.space_id in space_ids]
    geometries: dict[str, SpaceGeometry] = {}
    openings: dict[str, list[Opening]] = {}
    missing: list[str] = []
    for space in spaces:
        try:
            geometries[space.space_id] = reader.space_geometry(space.space_id)
        except ValueError:
            missing.append(space.space_id)
            continue
        openings[space.space_id] = reader.openings(space.space_id)
    risers = []
    shaft_walls: set[str] = set()
    for space in spaces:
        geometry = geometries.get(space.space_id)
        if space.space_type != SHAFT_SPACE_TYPE or geometry is None:
            continue
        shaft_walls |= {w.wall_id for w in geometry.walls}
        points = geometry.footprint
        risers.append(
            Point3(
                x=sum(p.x for p in points) / len(points),
                y=sum(p.y for p in points) / len(points),
                z=geometry.floor_z_m,
            )
        )
    furniture = _furniture(reader, spaces)
    areas = _areas_beside_shaft(reader, storey_id, geometries, shaft_walls) if shaft_walls else []
    for area in areas:
        sid, floor = area.space.space_id, risers[0].z
        geometries[sid] = SpaceGeometry(
            space_id=sid,
            footprint=[Point3(x=x, y=y, z=floor) for x, y in area.polygon.exterior.coords[:-1]],
            floor_z_m=floor,
            ceiling_z_m=None,
            slab_above_bottom_z_m=None,
            walls=area.walls,
        )
        openings[sid] = reader.wall_openings(
            [w.wall_id for w in area.walls], floor, floor + max(w.height_m for w in area.walls)
        )
    return StoreyGeometry(
        spaces=[*spaces, *(a.space for a in areas)],
        geometries=geometries,
        openings=openings,
        devices=[d for d in devices if d.storey_id == storey_id],
        riser_points_m=risers,
        missing_space_ids=missing,
        furniture=furniture,
        structure=[o.bbox for o in obstacles(reader) if o.bbox is not None],
        shaft_wall_ids=frozenset(shaft_walls),
        inferred_space_ids=frozenset(a.space.space_id for a in areas),
    )


def _areas_beside_shaft(
    reader: BuildingReader,
    storey_id: str,
    known: Mapping[str, SpaceGeometry],
    shaft_walls: set[str],
) -> list[InferredArea]:
    """Vùng sàn không có IfcSpace (hành lang) giáp tường hộp kỹ thuật; cùng cách suy ra với đồ thị đi
    tuyến nên cần mọi phòng của tầng và của tầng ngay dưới."""
    storeys = reader.storeys()
    index = next(i for i, s in enumerate(storeys) if s.storey_id == storey_id)
    geometries = dict(known)
    rows: list[list[Space]] = []
    for storey in storeys[max(index - 1, 0) : index + 1]:
        row = []
        for space in reader.spaces(storey.storey_id):
            if space.space_id not in geometries:
                try:
                    geometries[space.space_id] = reader.space_geometry(space.space_id)
                except ValueError:
                    continue
            row.append(space)
        rows.append(row)
    here, below = rows[-1], rows[0] if len(rows) > 1 else []
    storey = storeys[index]
    return [
        area
        for area in inferred_areas(geometries, storey, here, below, storey.elevation_m)
        # Vùng bao quanh hộp (có lỗ) không diễn tả được bằng một đường bao phòng: bỏ qua.
        if not area.polygon.interiors and any(w.wall_id in shaft_walls for w in area.walls)
    ]


class PanelLocationTools:
    def __init__(
        self,
        context: PanelDesignContext,
        reader: BuildingReader,
        devices: Sequence[PlacedDevice] = (),
    ):
        self.context = context
        self.reader = reader
        self.devices = list(devices)

    def panel_suggest_location(
        self,
        panel_id: str,
        panel_role: str,
        storey_id: str,
        load_center_m: Point3,
        envelope_m: Dimensions,
        mounting: str = "recessed",
        max_candidates: int = 5,
        preferred_space_ids: list[str] | None = None,
    ) -> ToolResult[SuggestLocationOutput]:
        """Rank wall positions (world metres) for a panel on a storey: skips forbidden rooms (PanelLocationRule), positions colliding with doors/windows (incl. door swing and min door clearance) or placed devices, and walls too thin for a recessed panel (thickness < depth + LOP_TRAT_TOI_THIEU_M). Score = distance to load centre + distance to shaft + distance to room door + rule penalty (lower is better). Pick one candidate and assign it to panel.location."""
        request = SuggestLocationInput(
            panel_id=panel_id,
            panel_role=panel_role,  # type: ignore[arg-type]
            storey_id=storey_id,
            load_center_m=load_center_m,
            envelope_m=envelope_m,
            mounting=mounting,  # type: ignore[arg-type]
            max_candidates=max_candidates,
            preferred_space_ids=preferred_space_ids or [],
        )
        if self.reader.model_revision != self.context.source_refs.model_revision:
            return ToolResult[SuggestLocationOutput](
                status="error",
                issues=[
                    Issue(
                        code=ErrorCode.STALE_SOURCE,
                        severity=Severity.ERROR,
                        message="Working model khác model_revision đã ghim trong ngữ cảnh thiết kế",
                        data={
                            "reader": self.reader.model_revision,
                            "context": self.context.source_refs.model_revision,
                        },
                    )
                ],
            )
        geometry = storey_geometry(self.reader, storey_id, self.devices)
        try:
            output, issues, assumptions = suggest_location(self.context, request, geometry)
        except PlaybookBlocked as blocked:
            return ToolResult[SuggestLocationOutput](
                status="blocked",
                issues=[
                    Issue(
                        code=ErrorCode.PLAYBOOK_MISSING_DATA,
                        severity=Severity.ERROR,
                        message=f"Playbook thiếu dữ liệu: {item.reason}",
                        entity_type=item.entity_type,
                        entity_id=item.entity_id,
                    )
                    for item in blocked.missing
                ],
                missing_data=blocked.missing,
            )
        status = "partial" if any(i.severity == Severity.ERROR for i in issues) else "ok"
        return ToolResult[SuggestLocationOutput](
            status=status, data=output, issues=issues, assumptions=assumptions
        )

    def tools(self) -> list[Any]:
        return [self.panel_suggest_location]
