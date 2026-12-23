"""Contract Phase 3 — payload đi tuyến (docs/architecture.md §12.2).

Tọa độ là mét trong hệ tọa độ thế giới của model. Mọi đoạn tuyến song song một trục X/Y/Z.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.common import (
    Contract,
    EntityMeta,
    GlobalId,
    Issue,
    Point3,
    Sha256,
    ValidationReport,
)

SegmentZone = Literal[
    "ceiling",  # đi ngang trong không gian trần / dưới sàn trên
    "wall_chase",  # đi dọc âm tường (xuống/lên thiết bị)
    "wall_horizontal",  # đi ngang âm tường (khi không có trần)
    "floor_screed",  # đi trong lớp vữa sàn (dự phòng)
    "shaft",  # trong hộp kỹ thuật / trục đứng
    "panel_entry",  # đoạn vào tủ
    "device_entry",  # đoạn vào thiết bị
]


class RouteSegment(Contract):
    segment_id: str
    start: Point3
    end: Point3  # đoạn thẳng; luôn song song một trục X/Y/Z
    zone: SegmentZone
    storey_id: GlobalId
    space_id: GlobalId | None
    host_ids: list[GlobalId]  # tường/sàn/trần mà đoạn nằm trong hoặc xuyên qua
    containment_id: str | None
    length_m: float


class Route(Contract):
    route_id: str
    owner_type: Literal["circuit", "feeder"]
    owner_id: str  # circuit_id hoặc feeder_id
    from_panel_id: str | None  # None với feeder từ điểm đấu nối nguồn
    stops: list[str]  # thứ tự device_id (mạch nhánh) hoặc [downstream_panel_id]
    segments: list[RouteSegment]
    length_geometric_m: float
    length_allowance_m: float  # dự phòng đầu tủ + đầu thiết bị + % (từ playbook)
    length_total_m: float
    riser_id: str | None = None
    # Điểm bắt buộc đi qua (§12.4 routing_modify_draft), đã bắt vào nút đồ thị gần nhất.
    via_points: list[Point3] = Field(default_factory=list)
    meta: EntityMeta


class RiserCandidate(Contract):
    riser_id: str
    kind: Literal["shaft_space", "wall_chase", "stair_wall", "engineer"]  # engineer: M24
    space_id: GlobalId | None  # chỉ có khi trục nằm trong hộp kỹ thuật
    host_id: GlobalId | None
    axis_point_m: Point3  # điểm trên mặt phẳng XY của trục đứng
    storey_ids: list[GlobalId]  # các tầng trục đi qua
    capacity_hint: str | None
    score: float
    score_breakdown: dict[str, float]


class ContainmentRun(Contract):
    containment_id: str
    kind: Literal["conduit", "tray", "trunking"]
    install: Literal[
        "embedded_wall",
        "embedded_ceiling",
        "embedded_floor",
        "surface",
        "in_shaft",
        "above_ceiling",
    ]
    path: list[Point3]  # polyline trục ống/máng
    storey_id: GlobalId
    route_ids: list[str]
    meta: EntityMeta


# section của routing_get_draft / routing_modify_draft (§12.4)
ROUTING_DRAFT_SECTIONS = ("routes", "containments", "risers", "riser_candidates")


class RoutingPayload(Contract):
    schema_version: Literal[1] = 1
    routing_graph_revision: Sha256
    risers: list[RiserCandidate]  # trục đã chọn
    routes: list[Route]
    containments: list[ContainmentRun]
    # M23: mọi ứng viên trục engine gợi ý (xếp hạng tốt → kém) để kỹ sư chọn và khóa trên mặt bằng
    riser_candidates: list[RiserCandidate] = Field(default_factory=list)


# --- §12.4 Tool routing ----------------------------------------------------------------------


class ListRiserInput(Contract):
    max_candidates: int = Field(default=5, ge=1, le=20)


class ListRiserOutput(Contract):
    candidates: list[RiserCandidate]


class RouteFeedersInput(Contract):
    riser_id: str  # Agent chọn từ candidates
    feeder_ids: list[str] | None = None  # None = tất cả


class RouteFeedersOutput(Contract):
    routes: list[Route]
    # F023: máng/trunking chung trong trục + ống riêng từng đoạn (mỗi containment_id có một run).
    containments: list[ContainmentRun] = Field(default_factory=list)
    issues: list[Issue]


class RoutingRunOutput(Contract):
    """M22: kết quả một lượt engine đi tuyến (``RoutingDraftService.routing_run``)."""

    plan_id: str | None
    version: int | None
    saved: bool  # False: kết quả trùng bản nháp mới nhất, không tạo version mới
    riser_ids: list[str]  # trục đã dùng
    routes: int
    containments: int
    length_total_m: float
    validation: ValidationReport


class PlaceRiserInput(Contract):
    """M24: kỹ sư bấm một điểm trên mặt bằng để tự đặt trục đứng."""

    x_m: float  # điểm bấm, tọa độ thế giới
    y_m: float
    expected_version: int = Field(ge=1)
    dry_run: bool = False  # True: chỉ kiểm tra, không lưu


class RiserProblem(Contract):
    reason: Literal["single_storey", "no_floor", "blocked", "no_route"]
    message: str
    storey_id: GlobalId | None = None


class RiserCheck(Contract):
    fits: bool
    riser: RiserCandidate | None = None  # trục sẽ lưu; None khi điểm không dùng được
    moved_m: float = 0.0  # đã dời khỏi điểm bấm (tránh tường, dầm, cột)
    problem: RiserProblem | None = None
    warnings: list[str] = Field(default_factory=list)
    feeder_length_m: float | None = None  # tổng cáp trục nối các tầng nếu dùng trục này
    current_feeder_length_m: float | None = None  # trong bản nháp hiện tại; None: chưa có tuyến


class PlaceRiserOutput(Contract):
    check: RiserCheck
    saved: bool = False
    plan_id: str | None = None
    version: int | None = None


class RouteCircuitsInput(Contract):
    circuit_ids: list[str] | None = None  # None = tất cả mạch chưa khóa


class RouteCircuitsOutput(Contract):
    routes: list[Route]
    containments: list[ContainmentRun]
    issues: list[Issue]
