"""Khung xem chỉ đọc trong chat (M09, docs/mcp-architecture.md §3): mặt bằng theo tầng, SLD, lỗi.

Dữ liệu gọn cho MCP App ``ui://electrical-design/viewer.html`` vẽ; host không có UI vẫn đọc được
``summary`` và ``review_url``. Tọa độ là mét, mặt bằng XY của hệ tọa độ thế giới.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.common import Contract

ViewStage = Literal["devices", "panels", "routing", "sizing"]


class ViewStorey(Contract):
    storey_id: str
    name: str
    elevation_m: float


class ViewRoom(Contract):
    space_id: str
    name: str
    outline_m: list[tuple[float, float]]  # đa giác sàn (hoặc hộp bao khi không đọc được hình)


class ViewItem(Contract):
    """Một ký hiệu trên mặt bằng: thiết bị hoặc tủ."""

    kind: Literal["device", "panel"]
    entity_id: str
    type: str  # device_type, hoặc vai trò tủ (main/storey/sub)
    name: str
    x_m: float
    y_m: float
    circuit_id: str | None = None
    locked: bool = False  # kỹ sư đã khóa trường nào đó


class ViewRoute(Contract):
    route_id: str
    owner_type: Literal["circuit", "feeder"]
    owner_id: str
    points_m: list[tuple[float, float]]  # đường gấp khúc trên tầng (bỏ đoạn đứng)


class ViewIssue(Contract):
    code: str
    severity: str
    message: str
    entity_id: str | None = None


class DesignView(Contract):
    project_id: str
    project_name: str
    stage: ViewStage
    stage_status: str
    version: int | None
    review_url: str
    storeys: list[ViewStorey]
    storey_id: str | None
    rooms: list[ViewRoom] = Field(default_factory=list)
    items: list[ViewItem] = Field(default_factory=list)
    routes: list[ViewRoute] = Field(default_factory=list)
    issues: list[ViewIssue] = Field(default_factory=list)
    issue_count: int = 0
    sld_svg: str | None = None  # SVG cây tủ (panels/sizing), đã có sẵn trong artifact
    summary: str  # vài dòng chữ cho host không hiện được UI
