"""Kết quả tính toán chiếu sáng một phòng (docs/architecture.md §10.5, F038)."""

from __future__ import annotations

from pydantic import Field

from contracts.common import Contract, GlobalId, Issue, Point3


class RoomLighting(Contract):
    space_id: GlobalId
    standard_id: str | None
    space_label: str | None
    luminaire_id: str | None
    area_m2: float  # diện tích được tính chiếu sáng: phần mặt bằng dưới trần của tầng
    void_area_m2: float = 0.0  # M19: phần thông tầng/hở trời, engine không đặt đèn
    length_m: float  # cạnh dài hình chữ nhật bao nhỏ nhất của mặt bằng phòng
    width_m: float
    mounting_height_m: float | None  # độ cao đèn trên mặt làm việc (h trong K)
    room_index: float | None  # K = a·b / (h·(a+b))
    utilization_factor: float | None
    maintenance_factor: float | None
    required_lux: float | None
    luminaire_count: int = 0
    achieved_lux: float | None = None
    power_w: float = 0.0
    lpd_w_m2: float | None = None
    lpd_max_w_m2: float | None = None
    grid: list[int] = Field(default_factory=list)  # [số đèn theo cạnh dài, theo cạnh ngắn]
    spacing_m: float | None = None  # khoảng cách lớn nhất giữa hai đèn liền kề
    points: list[Point3] = Field(default_factory=list)  # tâm đèn trên trần, tọa độ thế giới
    # M14: nhóm đèn cho công tắc; mỗi nhóm là chỉ số trong ``points``
    groups: list[list[int]] = Field(default_factory=list)
    rule_ids: list[str] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
