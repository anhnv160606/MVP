"""Dựng ``RoutingModel`` từ working model IFC cho engine đồ thị đi tuyến (§12.3).

Đọc kiến trúc qua ``BuildingReader`` (phòng, hình học, cửa, dầm/cột); thiết bị, tủ và trục đứng
lấy từ layer devices/panels đã duyệt và ứng viên trục. Không ghi gì.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from contracts.panels import Panel
from contracts.placement import PlacedDevice
from contracts.playbook import PlaybookSnapshot
from contracts.project import ElementRef, Opening, SpaceGeometry
from contracts.routing import RiserCandidate
from engines.routing.graph import (
    OBSTACLE_CLASSES,
    GraphCache,
    RoutingGraph,
    RoutingModel,
    build_routing_graph,
)
from ifc_engine.reader import BuildingReader

PAGE = 200


def obstacles(reader: BuildingReader) -> list[ElementRef]:
    found: list[ElementRef] = []
    for ifc_class in OBSTACLE_CLASSES:
        offset = 0
        while True:
            page, total = reader.search(ifc_class, offset=offset, limit=PAGE)
            found.extend(page)
            offset += len(page)
            if not page or offset >= total:
                break
    return found


def routing_model(
    reader: BuildingReader,
    devices: Sequence[PlacedDevice] = (),
    panels: Sequence[Panel] = (),
    risers: Sequence[RiserCandidate] = (),
    layer_hashes: Mapping[str, str] | None = None,
) -> RoutingModel:
    spaces = reader.spaces()
    geometries: dict[str, SpaceGeometry] = {}
    openings: dict[str, list[Opening]] = {}
    for space in spaces:
        try:
            geometries[space.space_id] = reader.space_geometry(space.space_id)
        except ValueError:
            continue  # engine báo GEOMETRY_MISSING cho phòng không có hình học
        openings[space.space_id] = reader.openings(space.space_id)
    return RoutingModel(
        model_revision=reader.model_revision,
        storeys=reader.storeys(),
        spaces=spaces,
        geometries=geometries,
        openings=openings,
        obstacles=obstacles(reader),
        devices=list(devices),
        panels=list(panels),
        risers=list(risers),
        layer_hashes=dict(layer_hashes or {}),
    )


def build_graph(
    reader: BuildingReader,
    snapshot: PlaybookSnapshot,
    devices: Sequence[PlacedDevice] = (),
    panels: Sequence[Panel] = (),
    risers: Sequence[RiserCandidate] = (),
    layer_hashes: Mapping[str, str] | None = None,
    cache: GraphCache | None = None,
) -> RoutingGraph:
    """Đồ thị đi tuyến với tham số và ``quy_tac_tuyen_day`` của snapshot playbook đã ghim."""
    model = routing_model(reader, devices, panels, risers, layer_hashes)
    return build_routing_graph(
        model, list(snapshot.parameters.values()), snapshot.routing_rules, cache
    )
