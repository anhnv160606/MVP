"""Vùng đặt được thiết bị gắn trần trong phòng (docs/architecture.md §9.3, §10.5, M19). Thuần, tất định."""

from __future__ import annotations

from collections.abc import Iterable

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from contracts.project import CeilingZone, SpaceGeometry


def _polygon(zone: CeilingZone) -> Polygon:
    return Polygon(
        [(p.x, p.y) for p in zone.outline], [[(p.x, p.y) for p in h] for h in zone.holes]
    )


def void_shape(geometry: SpaceGeometry) -> BaseGeometry:
    """Phần thông tầng và hở trời của phòng; rỗng khi cả phòng có trần hoặc không có dữ liệu vùng trần."""
    return unary_union([_polygon(z) for z in geometry.ceiling_zones if z.kind != "tran"])


def through_voids(geometry: SpaceGeometry) -> list[tuple[Polygon, float]]:
    """Từng vùng thông tầng của phòng và cao độ mặt che thật của nó (sàn/mái của tầng cao hơn)."""
    return [
        (_polygon(z), z.bottom_z_m)
        for z in geometry.ceiling_zones
        if z.kind == "thong_tang" and z.bottom_z_m is not None
    ]


def void_area_m2(geometry: SpaceGeometry) -> float:
    return sum(z.area_m2 for z in geometry.ceiling_zones if z.kind != "tran")


def mounting_area(geometry: SpaceGeometry, room: BaseGeometry, edge_m: float) -> BaseGeometry:
    """Phần phòng nằm dưới trần của tầng. Dải hẹp hơn hai lần ``edge_m`` cạnh thông tầng bị bỏ vì không
    đủ chỗ đặt thiết bị cách mép."""
    void = void_shape(geometry)
    if void.is_empty:
        return room
    rest = room.difference(void)
    if edge_m <= 0:
        return rest
    opened = rest.buffer(-edge_m, join_style="mitre").buffer(edge_m, join_style="mitre")
    return opened.intersection(rest)


def main_ceiling_z(geometry: SpaceGeometry) -> float | None:
    """Cao độ trần chính: vùng trần rộng nhất; không có dữ liệu vùng trần → cao độ chung của phòng."""
    if not geometry.ceiling_zones:
        return geometry.ceiling_z_m or geometry.slab_above_bottom_z_m
    zones = [z for z in geometry.ceiling_zones if z.kind == "tran"]
    return max(zones, key=lambda z: z.area_m2).bottom_z_m if zones else None


def ceiling_host(geometry: SpaceGeometry, hosts: Iterable[str], x: float, y: float) -> str | None:
    """GlobalId trần/sàn ngay phía trên điểm (x, y)."""
    if geometry.ceiling_zones:
        zone = geometry.ceiling_at(x, y)
        return zone.host_id if zone is not None else None
    return min(hosts, default=None)
