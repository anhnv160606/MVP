"""Chia mặt bằng phòng theo mặt che phía trên: trần của tầng, thông tầng, hở trời (§9.3, M19).

Thuần hình học trên lưới tam giác (tọa độ thế giới, mét), không đọc IFC. Tại mỗi điểm, mặt che là phần tử
(trần, sàn, mái) có đáy thấp nhất phía trên sàn phòng; lỗ khoét trong sàn đã có sẵn trong lưới nên vùng
dưới lỗ nhận mặt che cao hơn.

Phần tử nghiêng (mái dốc, mái cong) lấy điểm thấp nhất của phần nằm trên phòng làm cao độ cho cả vùng.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy
import shapely
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from contracts.common import Point3
from contracts.project import CeilingKind, CeilingZone

# Dung sai hình học khi đọc model (mét), không phải giá trị kỹ thuật điện.
SLIVER_M = 0.1  # mảnh hẹp hơn 2 lần mức này là khe mép tường/khe ghép trần
GAP_M = 0.002  # nối hai mảnh chung cạnh
LEVEL_TOL_M = 0.05  # sai lệch cao độ sàn giữa các tầng
FLAT_TOL_M = 0.001  # đáy phẳng: đỉnh lệch nhau ít hơn mức này
FLAT_SHARE_TOL = 0.01
MIN_AREA_M2 = 1e-4
# Lưới làm tròn khi ghép tam giác: mặt trên và mặt dưới của tấm sàn chiếu trùng khít nhau, ghép bằng
# số thực thuần cho kết quả khác nhau giữa bản GEOS trên Windows và Linux (mất cả mảng sàn).
GRID_M = 1e-6
ROUND_M = 4


@dataclass(frozen=True)
class Cover:
    """Phần tử che phía trên một phòng: hình chiếu mặt bằng và cao độ đáy."""

    host_id: str
    bottom_z_m: float
    shape: BaseGeometry


class CoverMesh:
    """Lưới của một trần/sàn/mái, dùng chung cho mọi phòng."""

    def __init__(self, host_id: str, vertices: Any, faces: Any):
        self.host_id = host_id
        corners = vertices[faces]
        shapes = shapely.polygons(corners[:, :, :2])
        keep = shapely.area(shapes) > 1e-9  # bỏ mặt đứng
        self.corners, self.shapes = corners[keep], shapes[keep]
        self.shape = shapely.union_all(self.shapes, grid_size=GRID_M).buffer(0)
        self.bottom_z_m = float(vertices[:, 2].min())
        low = self.corners[:, :, 2].max(axis=1) <= self.bottom_z_m + FLAT_TOL_M
        self.flat = bool(self.shapes[low].size) and (
            shapely.union_all(self.shapes[low], grid_size=GRID_M).area
            >= self.shape.area * (1 - FLAT_SHARE_TOL)
        )

    def above(self, room: BaseGeometry, floor_z_m: float) -> Cover | None:
        """Phần che phòng ở phía trên sàn; None khi không có."""
        if self.flat:
            if self.bottom_z_m <= floor_z_m + LEVEL_TOL_M or not self.shape.intersects(room):
                return None
            return Cover(self.host_id, self.bottom_z_m, self.shape)
        parts, levels = [], []
        for index in numpy.flatnonzero(shapely.intersects(self.shapes, room)):
            part = shapely.intersection(self.shapes[index], room)
            if part.area <= 1e-9:
                continue
            a, b, c = self.corners[index]
            normal = numpy.cross(b - a, c - a)
            xy = shapely.get_coordinates(part)
            z = a[2] - ((xy - a[:2]) @ normal[:2]) / normal[2]
            if z.min() > floor_z_m + LEVEL_TOL_M:
                parts.append(part)
                levels.append(float(z.min()))
        if not parts:
            return None
        return Cover(
            self.host_id, min(levels), shapely.union_all(parts, grid_size=GRID_M).buffer(0)
        )


@dataclass
class _Piece:
    shape: Polygon
    cover: Cover | None
    kind: CeilingKind = "tran"


def _polygons(shape: BaseGeometry) -> list[Polygon]:
    parts = shapely.get_parts(shape)
    return [p for p in parts if isinstance(p, Polygon) and p.area > MIN_AREA_M2]


def _narrow(shape: BaseGeometry) -> bool:
    return bool(shape.buffer(-SLIVER_M).is_empty)


def _split(room: Polygon, covers: Iterable[Cover]) -> list[_Piece]:
    pieces: list[_Piece] = []
    rest: BaseGeometry = room
    for cover in sorted(covers, key=lambda c: (round(c.bottom_z_m, 3), c.host_id)):
        if rest.is_empty:
            break
        pieces += [_Piece(p, cover) for p in _polygons(rest.intersection(cover.shape))]
        rest = rest.difference(cover.shape)
    return pieces + [_Piece(p, None) for p in _polygons(rest)]


def _classify(pieces: Sequence[_Piece], space_top_m: float, floor_levels: Sequence[float]) -> None:
    """Thông tầng: giữa trần của phòng và mặt che có sàn của một phòng khác ở tầng trên."""
    lowest = [p.cover.bottom_z_m for p in pieces if p.cover is not None and not _narrow(p.shape)]
    own_top = min([space_top_m, *lowest]) - LEVEL_TOL_M
    for piece in pieces:
        if piece.cover is None:
            piece.kind = "ho_troi"
        elif any(own_top <= z < piece.cover.bottom_z_m - LEVEL_TOL_M for z in floor_levels):
            piece.kind = "thong_tang"
        else:
            piece.kind = "tran"


def _absorb(pieces: list[_Piece], min_void_area_m2: float) -> list[_Piece]:
    """Nhập khe hẹp và lỗ nhỏ (ống kỹ thuật) vào vùng trần kề có biên chung dài nhất."""
    voids = shapely.union_all([p.shape.buffer(GAP_M) for p in pieces if p.kind != "tran"])
    small_voids = [v for v in shapely.get_parts(voids) if v.area < min_void_area_m2]

    def small(piece: _Piece) -> bool:
        if _narrow(piece.shape):
            return True
        inside = piece.shape.representative_point()
        return piece.kind != "tran" and any(v.contains(inside) for v in small_voids)

    kept = [p for p in pieces if not small(p)]
    targets = [p for p in kept if p.kind == "tran"]
    for piece in sorted(
        (p for p in pieces if small(p)), key=lambda p: (-p.shape.area, p.shape.wkt)
    ):
        near = piece.shape.buffer(GAP_M)
        shared = [(near.intersection(t.shape).area, -i) for i, t in enumerate(targets)]
        best = max(shared, default=(0.0, 0))
        if best[0] <= 0:
            # Không kề vùng trần nào: khe nằm giữa các vùng thông tầng, giữ nguyên.
            kept.append(piece)
            continue
        target = targets[-best[1]]
        joined = _polygons(target.shape.union(near))
        target.shape = max(joined, key=lambda p: p.area)
    return kept


def _ring(coords: Any, z: float) -> list[Point3]:
    points = [
        Point3(x=round(x, ROUND_M), y=round(y, ROUND_M), z=round(z, ROUND_M)) for x, y in coords
    ]
    return points[:-1]


def ceiling_zones(
    footprint: Sequence[tuple[float, float]],
    floor_z_m: float,
    space_top_m: float,
    meshes: Iterable[CoverMesh],
    floor_levels: Sequence[float],
    min_void_area_m2: float = 0.0,
) -> list[CeilingZone]:
    """Các vùng trần của phòng, sắp tất định. ``floor_levels``: cao độ sàn của mọi phòng trong nhà;
    ``min_void_area_m2``: lỗ nhỏ hơn mức này coi như có trần."""
    room = Polygon(footprint).buffer(0)
    covers = [c for m in meshes if (c := m.above(room, floor_z_m)) is not None]
    pieces = _split(room, covers)
    _classify(pieces, space_top_m, floor_levels)
    zones = []
    for piece in _absorb(pieces, min_void_area_m2):
        shape = shapely.normalize(piece.shape.intersection(room).simplify(GAP_M))
        for part in _polygons(shape):
            z = piece.cover.bottom_z_m if piece.cover is not None else floor_z_m
            zones.append(
                CeilingZone(
                    kind=piece.kind,
                    outline=_ring(part.exterior.coords, z),
                    holes=[_ring(r.coords, z) for r in part.interiors],
                    area_m2=round(part.area, 3),
                    bottom_z_m=piece.cover.bottom_z_m if piece.cover is not None else None,
                    host_id=piece.cover.host_id if piece.cover is not None else None,
                )
            )
    order = {"tran": 0, "thong_tang": 1, "ho_troi": 2}
    return sorted(zones, key=lambda z: (order[z.kind], -z.area_m2, z.outline[0].x, z.outline[0].y))
