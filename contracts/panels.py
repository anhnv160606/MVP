"""Contract Phase 2 — tủ điện, cây cấp điện, tổng hợp tải (docs/architecture.md §11.2–§11.4).

``SupplyProfile`` và các quy tắc playbook (``CircuitRule``, ``RcdRule``…) nằm ở
``contracts/playbook.py`` (§14.7); module này chỉ dùng lại.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.common import (
    Contract,
    Dimensions,
    EntityMeta,
    ErrorCode,
    GlobalId,
    Issue,
    MissingData,
    PhaseName,
    Point3,
    Severity,
    SourceRefs,
)
from contracts.placement import Orientation
from contracts.playbook import (
    CircuitRule,
    DesignParameter,
    PanelEnvelope,
    PanelLocationRule,
    RcdRule,
    SupplyProfile,
)
from contracts.project import Storey

# --- §11.2 Ngữ cảnh thiết kế ---------------------------------------------------------------


class LoadDevice(Contract):
    device_id: str
    ifc_global_id: GlobalId
    space_id: GlobalId
    space_type: str | None
    storey_id: GlobalId
    position_m: Point3
    # Bổ sung so với §11.2 (ghi tại đó): context chứa cả công tắc "để biết điều khiển",
    # nên cần cờ phân biệt; công tắc không có lớp phụ tải/nhóm mạch.
    requires_supply: bool = True
    load_class_id: str | None
    terminal_class_id: str | None
    circuit_group: str | None  # từ lop_dau_cuoi.nhom_mach; None với công tắc
    p_w: float | None
    # M20: nguồn của p_w khi thiết bị không tự có ("lua_chon_khao_sat:…" | "tham_so_thiet_ke:…")
    p_w_source: str | None = None
    power_factor: float | None
    phases_required: Literal[1, 3] = 1
    dedicated_circuit: bool | None = None
    controls_device_ids: list[str] = Field(default_factory=list)
    circuit_with_device_id: str | None = None  # M13: đi chung mạch với thiết bị này (bộ điều hòa)


class PanelDesignContext(Contract):
    schema_version: Literal[3] = 3
    context_id: str
    source_refs: SourceRefs
    supply: SupplyProfile
    devices: list[LoadDevice]
    storeys: list[Storey]
    circuit_rules: list[CircuitRule]
    rcd_rules: list[RcdRule] = Field(default_factory=list)
    panel_location_rules: list[PanelLocationRule] = Field(default_factory=list)
    space_labels: dict[str, str] = Field(default_factory=dict)  # space_type → tên hiển thị (M20)
    panel_envelopes: list[PanelEnvelope] = Field(default_factory=list)
    parameters: list[DesignParameter] = Field(default_factory=list)
    missing_data: list[MissingData] = Field(default_factory=list)


# --- §11.3 Payload ---------------------------------------------------------------------------


class PanelLocation(Contract):
    space_id: GlobalId
    host_id: GlobalId  # tường gắn tủ
    position_m: Point3  # tâm mặt sau tủ
    orientation: Orientation
    mounting: Literal["recessed", "surface"]
    candidate_id: str | None = None
    score: float | None = None


class Panel(Contract):
    panel_id: str
    name: str  # ví dụ "TĐ-T1"
    role: Literal["main", "storey", "sub"]
    storey_id: GlobalId
    served_storey_ids: list[GlobalId]
    phases: list[PhaseName]
    envelope_m: Dimensions  # kích thước DỰ KIẾN (Phase 3 thay bằng tủ thật)
    location: PanelLocation | None
    meta: EntityMeta


class Feeder(Contract):
    feeder_id: str
    name: str
    upstream_panel_id: str | None  # None = từ điểm đấu nối nguồn tới tủ tổng
    downstream_panel_id: str
    phases: list[PhaseName]
    p_installed_w: float
    simultaneity_factor: float | None
    p_demand_w: float | None
    power_factor: float | None
    ib_a: float | None
    meta: EntityMeta


# --- §11.4 Tool ------------------------------------------------------------------------------

GroupBy = Literal["storey", "space", "circuit_group", "load_class"]


def _default_group_by() -> list[GroupBy]:
    return ["storey", "circuit_group"]


class LoadSummaryInput(Contract):
    group_by: list[GroupBy] = Field(default_factory=_default_group_by)


class LoadBucket(Contract):
    key: dict[str, str]  # ví dụ {"storey_id": "...", "circuit_group": "Chiếu sáng"}
    device_count: int
    p_installed_w: float | None
    p_demand_w: float | None  # dùng demand_factor của quy_tac_phan_mach
    s_demand_va: float | None
    unknown_device_ids: list[str]


class LoadCenter(Contract):
    scope: Literal["building", "storey"]
    scope_id: str | None
    point_m: Point3  # trọng tâm có trọng số Ptt (Pb nếu thiếu Ptt)
    weight_w: float


class LoadSummaryOutput(Contract):
    total_p_installed_w: float | None
    total_p_demand_w: float | None
    total_ib_a: float | None
    buckets: list[LoadBucket]
    load_centers: list[LoadCenter]
    exceeds_supply_max_demand: bool | None


class ServiceGroupSpec(Contract):
    name: str = Field(min_length=1, max_length=60)
    circuit_groups: list[str] = Field(min_length=1)  # ví dụ ["Bơm nước", "Thang máy"]


class SuggestTopologyInput(Contract):
    mode: Literal["centralized", "per_storey", "service_groups"]
    service_groups: list[ServiceGroupSpec] = Field(default_factory=list)  # chỉ mode service_groups


class TopologyOption(Contract):
    mode: str
    panels: list[Panel]  # location=None ở bước này
    feeders: list[Feeder]
    storey_to_panel: dict[str, str]
    rationale: list[str]
    metrics: dict[str, float]


class SuggestTopologyOutput(Contract):
    option: TopologyOption
    alternatives_hint: list[str]


# --- §11.3 Payload: mạch, nhóm RCD, tải pha (F013) ------------------------------------------

CircuitKind = Literal["lighting", "socket", "dedicated", "spare"]


class Circuit(Contract):
    circuit_id: str
    panel_id: str
    name: str  # ví dụ "C1 – Chiếu sáng T1"
    number: int  # số thứ tự trong tủ
    kind: CircuitKind
    circuit_group: str  # khóa quy_tac_phan_mach
    device_ids: list[str]  # thiết bị tiêu thụ + công tắc
    phases: list[PhaseName]  # 1 phần tử với mạch 1 pha
    p_installed_w: float | None
    demand_factor: float | None
    p_demand_w: float | None
    power_factor: float | None
    ib_a: float | None
    rcd_group_id: str | None
    dedicated: bool
    meta: EntityMeta


class RcdGroup(Contract):
    rcd_group_id: str
    panel_id: str
    name: str  # ví dụ "RCD1 – Ổ cắm khu ướt"
    circuit_ids: list[str] = Field(min_length=1)
    implementation: Literal["shared_rccb", "per_circuit_rcbo"]
    required_idn_ma: int | None  # từ quy tắc; Phase 3 chọn thiết bị
    required_type: Literal["AC", "A", "F", "B"] | None
    reason: str
    rule_ids: list[str]
    meta: EntityMeta


class PhaseLoad(Contract):
    panel_id: str
    l1_w: float
    l2_w: float
    l3_w: float
    unbalance_pct: float  # (max - min) / trung bình × 100


# --- §11.4 Tool phân mạch / dòng / cân pha / RCD (F013) -------------------------------------


class ProposeCircuitsInput(Contract):
    panels: list[Panel]  # từ topology đã chọn
    storey_to_panel: dict[str, str]
    # Bổ sung so với §11.4 (ghi tại đó): gán nhóm mạch → tủ dịch vụ (mode service_groups);
    # ưu tiên hơn storey_to_panel.
    circuit_group_to_panel: dict[str, str] = Field(default_factory=dict)
    device_ids: list[str] | None = None  # None = tất cả; dùng khi đối soát chỉ gán device mới


class ProposeCircuitsOutput(Contract):
    circuits: list[Circuit]
    unassigned_device_ids: list[str]
    applied_rules: list[str]


class CalcCurrentsInput(Contract):
    circuits: list[Circuit]
    feeders: list[Feeder]
    panels: list[Panel]


class CalcCurrentsOutput(Contract):
    circuits: list[Circuit]  # đã điền p_installed_w, p_demand_w, power_factor, ib_a
    feeders: list[Feeder]  # đã điền p_demand_w, ib_a (cộng dồn từ dưới lên)


class BalancePhasesInput(Contract):
    circuits: list[Circuit]
    panels: list[Panel]
    feeders: list[Feeder]


class BalancePhasesOutput(Contract):
    circuits: list[Circuit]  # phases đã gán
    feeders: list[Feeder]
    phase_loads: list[PhaseLoad]


class GroupRcdInput(Contract):
    circuits: list[Circuit]
    panels: list[Panel]


class GroupRcdOutput(Contract):
    rcd_groups: list[RcdGroup]
    circuits: list[Circuit]  # đã điền rcd_group_id


class SuggestLocationInput(Contract):
    panel_id: str
    panel_role: Literal["main", "storey", "sub"]
    storey_id: GlobalId
    load_center_m: Point3
    envelope_m: Dimensions
    # Bổ sung so với §11.4 (ghi tại đó): kiểu lắp quyết định kiểm tra độ dày tường.
    mounting: Literal["recessed", "surface"] = "recessed"
    max_candidates: int = Field(default=5, ge=1, le=20)
    preferred_space_ids: list[GlobalId] = Field(default_factory=list)


class LocationCandidate(Contract):
    candidate_id: str
    location: PanelLocation
    score: float  # nhỏ hơn là tốt hơn
    # distance_to_load_center, distance_to_riser, access, rule_penalty
    score_breakdown: dict[str, float]
    issues: list[Issue]


class SuggestLocationOutput(Contract):
    candidates: list[LocationCandidate]
    geometry_revision: str


# --- §11.3 Payload draft Phase 2 (F015) ------------------------------------------------------


PanelTreeMode = Literal["auto", "single", "per_storey"]  # kiểu tủ kỹ sư chọn trước khi chạy (M20)


class PanelEngineNote(Contract):
    """Việc engine không làm được hoặc phải giả định trong lượt chạy (M20); validator đổi thành issue."""

    code: ErrorCode
    severity: Severity = Severity.WARNING
    entity_type: str | None = None
    entity_id: str | None = None
    message: str


class PlanBasis(Contract):
    """Đầu vào của lượt chạy gần nhất. ``main_*`` khác tủ tổng hiện tại → bản nháp đã cũ."""

    tree_mode: PanelTreeMode
    main_storey_id: GlobalId
    main_location: PanelLocation


class PanelPlanPayload(Contract):
    schema_version: Literal[3] = 3
    context_id: str
    topology_mode: Literal["centralized", "per_storey", "service_groups"]
    supply_profile_id: str
    panels: list[Panel] = Field(min_length=1, max_length=50)
    feeders: list[Feeder] = Field(max_length=50)
    circuits: list[Circuit] = Field(max_length=500)
    rcd_groups: list[RcdGroup] = Field(max_length=200)
    phase_loads: list[PhaseLoad]
    unassigned_device_ids: list[str] = Field(default_factory=list)
    # M20. ``basis=None`` và chưa có mạch: kỹ sư mới đặt tủ tổng, engine chưa chạy.
    basis: PlanBasis | None = None
    rationale: list[str] = Field(default_factory=list)  # lý do chia tủ, kèm số
    engine_notes: list[PanelEngineNote] = Field(default_factory=list)


PANEL_DRAFT_SECTIONS = ("panels", "feeders", "circuits", "rcd_groups", "phase_loads")


# --- M20: kỹ sư đặt tủ tổng trên mặt bằng (docs/architecture.md §11.1) -------------------------


class PlaceMainPanelInput(Contract):
    storey_id: GlobalId
    x_m: float  # điểm kỹ sư bấm, tọa độ thế giới
    y_m: float
    mounting: Literal["recessed", "surface"]
    expected_version: int | None = Field(default=None, ge=1)  # None = chưa có bản nháp
    dry_run: bool = False  # True: chỉ kiểm tra, không lưu


class LocationProblem(Contract):
    reason: str  # mã, ví dụ "wall_too_thin"
    shortfall_m: float | None = None  # còn thiếu bao nhiêu mét để vừa; None khi không đo được
    message: str = ""


class MainPanelCheck(Contract):
    location: PanelLocation
    storey_id: GlobalId
    envelope_m: Dimensions  # cỡ tạm, chưa biết số mạch
    fits: bool
    problem: LocationProblem | None = None


class PlaceMainPanelOutput(Contract):
    check: MainPanelCheck
    saved: bool = False
    plan_id: str | None = None
    version: int | None = None
    needs_rerun: bool = False  # đã từng chạy engine với vị trí khác
