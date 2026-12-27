"""Contract Phase 0 — project, upload IFC, đọc IFC (docs/architecture.md §9.2, §9.3).

Tọa độ là mét trong hệ tọa độ thế giới của model (đã quy đổi đơn vị IFC).
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import Field

from contracts.common import BBox3, Contract, GlobalId, Issue, Point3, Sha256


class ProjectCreateInput(Contract):
    name: str = Field(min_length=1, max_length=200)


class ProjectCreateOutput(Contract):
    project_id: str
    name: str
    created_at: str


class IfcUploadInput(Contract):
    project_id: str
    local_path: str  # file tạm API đã nhận (multipart)
    original_name: str


class IfcUploadOutput(Contract):
    file_id: str
    ifc_schema: Literal["IFC4"]
    sha256: Sha256
    size_bytes: int
    model_revision: str
    storey_count: int
    space_count: int
    issues: list[Issue]


class Storey(Contract):
    storey_id: GlobalId
    name: str
    elevation_m: float
    height_m: float | None  # tới tầng trên; None với tầng trên cùng nếu không xác định


class Space(Contract):
    space_id: GlobalId
    storey_id: GlobalId
    name: str
    long_name: str | None
    # Nhãn chuẩn hóa ("hop_ky_thuat", "cau_thang", ...) suy từ quy tắc nhận diện playbook;
    # None khi playbook không có quy tắc khớp (không đoán theo tên phòng trong code).
    space_type: str | None
    area_m2: float | None
    bbox: BBox3


class WallFace(Contract):
    wall_id: GlobalId
    start: Point3
    end: Point3
    thickness_m: float
    height_m: float
    is_external: bool | None
    openings: list[GlobalId]


CeilingKind = Literal["tran", "thong_tang", "ho_troi"]


class CeilingZone(Contract):
    """Phần mặt bằng phòng có cùng mặt che phía trên (M19). ``tran``: trần/đáy sàn của chính tầng đó;
    ``thong_tang``: mặt che nằm trên sàn một tầng cao hơn; ``ho_troi``: không có gì che."""

    kind: CeilingKind
    outline: list[Point3]  # biên ngoài; z = mặt che, hoặc cao độ sàn phòng khi hở trời
    holes: list[list[Point3]] = Field(default_factory=list)
    area_m2: float
    bottom_z_m: float | None  # mặt che; None khi hở trời
    host_id: GlobalId | None  # IfcCovering/IfcSlab/IfcRoof che vùng này

    def contains(self, x: float, y: float) -> bool:
        return _in_ring(self.outline, x, y) and not any(_in_ring(h, x, y) for h in self.holes)


def _in_ring(ring: list[Point3], x: float, y: float) -> bool:
    inside = False
    for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
        if (a.y > y) != (b.y > y) and x < (b.x - a.x) * (y - a.y) / (b.y - a.y) + a.x:
            inside = not inside
    return inside


def _ring_distance(ring: list[Point3], x: float, y: float) -> float:
    best = math.inf
    for a, b in zip(ring, [*ring[1:], ring[0]], strict=True):
        dx, dy = b.x - a.x, b.y - a.y
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 == 0 else ((x - a.x) * dx + (y - a.y) * dy) / length2
        t = max(0.0, min(1.0, t))
        best = min(best, math.hypot(x - a.x - t * dx, y - a.y - t * dy))
    return best


class SpaceGeometry(Contract):
    space_id: GlobalId
    footprint: list[Point3]  # đa giác sàn, z = cao độ sàn
    floor_z_m: float
    ceiling_z_m: float | None  # từ IfcCovering(CEILING) nếu có
    slab_above_bottom_z_m: float | None
    walls: list[WallFace]
    # M19: mặt bằng phòng chia theo mặt che phía trên; rỗng khi không tính được (dùng hai cao độ trên)
    ceiling_zones: list[CeilingZone] = Field(default_factory=list)

    def ceiling_at(self, x: float, y: float) -> CeilingZone | None:
        """Vùng trần phía trên điểm (x, y); điểm nằm ngoài mọi vùng → vùng gần nhất."""
        for zone in self.ceiling_zones:
            if zone.contains(x, y):
                return zone
        return min(self.ceiling_zones, key=lambda z: _ring_distance(z.outline, x, y), default=None)

    def ceiling_z_at(self, x: float, y: float) -> float | None:
        """Cao độ mặt che phía trên điểm (x, y)."""
        zone = self.ceiling_at(x, y)
        if zone is not None:
            return zone.bottom_z_m
        return self.ceiling_z_m or self.slab_above_bottom_z_m


class Opening(Contract):
    element_id: GlobalId
    kind: Literal["door", "window"]
    host_wall_id: GlobalId | None
    bbox: BBox3
    # M15: vector đơn vị mặt bằng từ bản lề tới tay nắm (cửa đi một cánh); None khi IFC không ghi
    handle_dir: list[float] | None = None
    # M59: vector đơn vị mặt bằng về phía cánh cửa mở ra (trục +Y của IfcDoor); None như trên
    open_dir: list[float] | None = None


class Adjacency(Contract):
    space_id: GlobalId
    shared_wall_ids: list[GlobalId]
    door_ids: list[GlobalId]


class ElementRef(Contract):
    element_id: GlobalId
    ifc_class: str
    name: str | None
    storey_id: GlobalId | None
    bbox: BBox3 | None


class BuildingSummary(Contract):
    model_revision: str
    storeys: list[Storey]
    space_count_by_type: dict[str, int]
    has_ceilings: bool
    shaft_space_ids: list[GlobalId]
    total_floor_area_m2: float | None
