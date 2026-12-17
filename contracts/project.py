"""Contract Phase 0 — project, upload IFC, đọc IFC (docs/architecture.md §9.2, §9.3).

Tọa độ là mét trong hệ tọa độ thế giới của model (đã quy đổi đơn vị IFC).
"""

from __future__ import annotations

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


class SpaceGeometry(Contract):
    space_id: GlobalId
    footprint: list[Point3]  # đa giác sàn, z = cao độ sàn
    floor_z_m: float
    ceiling_z_m: float | None  # từ IfcCovering(CEILING) nếu có
    slab_above_bottom_z_m: float | None
    walls: list[WallFace]


class Opening(Contract):
    element_id: GlobalId
    kind: Literal["door", "window"]
    host_wall_id: GlobalId | None
    bbox: BBox3
    # M15: vector đơn vị mặt bằng từ bản lề tới tay nắm (cửa đi một cánh); None khi IFC không ghi
    handle_dir: list[float] | None = None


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
