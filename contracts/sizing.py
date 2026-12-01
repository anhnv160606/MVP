"""Contract Phase 3 — payload và tool sizing (docs/architecture.md §12.5, §12.6).

Đơn vị SI theo hậu tố tên trường; tiết diện tính bằng mm² (`_mm2`), dòng bằng A (`_a`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import Contract, Dimensions, EntityMeta, Issue, PhaseName, RevisionRef
from contracts.panels import PanelPlanPayload
from contracts.playbook import DesignParameter, PlaybookSnapshot
from contracts.routing import RoutingPayload

InstallMethod = Literal["A1", "A2", "B1", "B2", "C", "D1", "D2", "E", "F"]  # TCVN 7447-5-52
INSTALL_METHODS: tuple[InstallMethod, ...] = ("A1", "A2", "B1", "B2", "C", "D1", "D2", "E", "F")


class InstallationCondition(Contract):
    route_id: str
    governing_segment_id: str  # đoạn có điều kiện xấu nhất
    method: InstallMethod
    ambient_c: float
    k_temperature: float
    grouped_circuits: int  # số mạch mang tải đi chung tại đoạn xấu nhất
    k_grouping: float
    k_other: float = 1.0
    k_total: float
    # F024: cách điện dùng để tra k_temperature; 3.4 chỉ chọn cáp cùng cách điện.
    insulation: Literal["PVC", "XLPE"] | None = None


class CableSpec(Contract):
    catalog_id: str
    material: Literal["Cu", "Al"]
    insulation: Literal["PVC", "XLPE"]
    cores: int
    phase_mm2: float
    neutral_mm2: float | None
    pe_mm2: float | None
    outer_diameter_mm: float
    r20_ohm_per_km: float
    x_ohm_per_km: float
    k_thermal: float  # hệ số k cho k²S² (ví dụ 115 Cu/PVC, 143 Cu/XLPE)
    designation: str  # ví dụ "Cu/PVC/PVC 3×2,5 mm²"


class ProtectionSpec(Contract):
    protective_device_id: str
    catalog_id: str
    kind: Literal["mcb", "mccb", "rccb", "rcbo", "isolator"]
    in_a: float
    poles: int
    curve: Literal["B", "C", "D"] | None
    breaking_capacity_ka: float | None  # Icn (MCB) hoặc Icu (MCCB)
    idn_ma: int | None
    rcd_type: Literal["AC", "A", "F", "B"] | None
    modules: float  # bề rộng tính theo module 17,5 mm
    i2t_a2s: float | None  # năng lượng cho qua (nếu catalog có)


class OverloadCheck(Contract):
    ib_a: float
    in_a: float
    iz_a: float
    i2_a: float
    ok: bool  # ib ≤ in ≤ iz và i2 ≤ 1,45 iz


class VoltageDropCheck(Contract):
    du_own_pct: float  # sụt áp riêng của tuyến này
    du_upstream_pct: float  # cộng dồn từ nguồn tới đầu tuyến
    du_total_pct: float
    limit_pct: float
    ok: bool


class ShortCircuitCheck(Contract):
    ik_max_origin_ka: float  # tại điểm đặt thiết bị bảo vệ (thanh cái)
    ik_min_end_ka: float  # cuối tuyến
    breaking_ok: bool  # Icn/Icu ≥ Ik max
    disconnection_ok: bool  # Ik min ≥ dòng cắt tức thời (TN) hoặc RA·IΔn ≤ 50 V (TT)
    thermal_ok: bool | None  # None khi thiếu i2t → warning
    loop_impedance_ohm: float


class LineSizing(Contract):
    sizing_id: str
    owner_type: Literal["circuit", "feeder"]
    owner_id: str
    route_id: str
    phases: list[PhaseName]
    length_m: float
    ib_a: float
    installation: InstallationCondition
    protection: ProtectionSpec
    cable: CableSpec
    overload: OverloadCheck
    voltage_drop: VoltageDropCheck
    short_circuit: ShortCircuitCheck
    iterations: int  # số lần tăng tiết diện/In
    meta: EntityMeta


class RcdSelection(Contract):
    rcd_group_id: str
    protection: ProtectionSpec | None  # RCCB; None khi implementation="per_circuit_rcbo"
    upstream_in_a: float
    sum_downstream_in_a: float
    ok: bool
    meta: EntityMeta


class PanelSelection(Contract):
    panel_id: str
    main_protection: ProtectionSpec  # CB tổng của tủ (hoặc isolator)
    cabinet_catalog_id: str
    cabinet_dimensions_m: Dimensions
    modules_used: float
    modules_available: int
    spare_pct: float
    busbar_ik_max_ka: float
    meta: EntityMeta


class ContainmentSizing(Contract):
    containment_id: str
    catalog_id: str
    kind: Literal["conduit", "tray", "trunking"]
    size_label: str  # ví dụ "D20", "100×50"
    fill_pct: float
    fill_limit_pct: float
    cable_sizing_ids: list[str]
    meta: EntityMeta


class SizingPayload(Contract):
    schema_version: Literal[1] = 1
    routing_ref: RevisionRef
    panels_ref: RevisionRef
    supply_profile_id: str
    lines: list[LineSizing]  # feeder + mạch nhánh
    rcd_selections: list[RcdSelection]
    panel_selections: list[PanelSelection]
    containment_sizings: list[ContainmentSizing]
    unresolved: list[Issue] = Field(default_factory=list)  # lỗi engine không tự giải được


class SizingWorkspace(Contract):
    """Dữ liệu làm việc của engine sizing (§12.6), backend bind; Agent chỉ truyền id."""

    project_id: str
    panels: PanelPlanPayload  # bản panels đã duyệt
    routing: RoutingPayload  # bản routing đã duyệt
    playbook: PlaybookSnapshot  # snapshot đã ghim (tham số + catalog)


# --- §12.6 Tool sizing (3.3, 3.4) --------------------------------------------------------------


class AssignInstallationInput(Contract):
    route_ids: list[str] | None = None


class AssignInstallationOutput(Contract):
    conditions: list[InstallationCondition]


class SelectCableProtectionInput(Contract):
    owner_ids: list[str] | None = None
    min_phase_mm2_override: dict[str, float] = Field(default_factory=dict)  # do vòng lặp 3.5/3.6


class SelectCableProtectionOutput(Contract):
    lines: list[LineSizing]  # voltage_drop/short_circuit chưa tính (ok=False, giá trị 0)


# --- §12.6 Tool sizing (3.5, 3.6) --------------------------------------------------------------


class VoltageDropResult(Contract):
    owner_id: str
    check: VoltageDropCheck
    suggested_phase_mm2: float | None  # tiết diện nhỏ nhất đạt, None nếu không có


class CheckVoltageDropInput(Contract):
    owner_ids: list[str] | None = None


class CheckVoltageDropOutput(Contract):
    results: list[VoltageDropResult]


ShortCircuitAction = Literal[
    "none", "increase_section", "change_curve", "increase_breaking_capacity", "add_rcd"
]


class ShortCircuitResult(Contract):
    owner_id: str
    check: ShortCircuitCheck
    suggested_action: ShortCircuitAction | None


class BusbarFault(Contract):
    panel_id: str
    ik_max_ka: float
    ik_min_ka: float


class CheckShortCircuitInput(Contract):
    owner_ids: list[str] | None = None


class CheckShortCircuitOutput(Contract):
    results: list[ShortCircuitResult]
    busbars: list[BusbarFault]


# --- §12.6 Tool sizing (3.7, 3.8) --------------------------------------------------------------


class SelectRcdCabinetsInput(Contract):
    panel_ids: list[str] | None = None


class SelectRcdCabinetsOutput(Contract):
    rcd_selections: list[RcdSelection]
    panel_selections: list[PanelSelection]
    feeder_protection_updates: list[LineSizing]  # CB đầu feeder cập nhật theo chọn lọc


class SizeContainmentInput(Contract):
    containment_ids: list[str] | None = None


class SizeContainmentOutput(Contract):
    sizings: list[ContainmentSizing]


# --- §12.6 sizing_run, sizing_explain_entity, draft ---------------------------------------------

# Mục đọc được qua sizing_get_draft (§12.6).
SIZING_DRAFT_SECTIONS: tuple[str, ...] = (
    "lines",
    "rcd_selections",
    "panel_selections",
    "containment_sizings",
    "unresolved",
)


class SizingRunInput(Contract):
    mode: Literal["full", "affected_only"] = "full"
    affected_owner_ids: list[str] = Field(default_factory=list)


class SizingRunOutput(Contract):
    payload: SizingPayload
    iterations_total: int
    unresolved: list[Issue]


class ExplainEntityInput(Contract):
    entity_type: Literal["line", "rcd_group", "panel", "containment"]
    entity_id: str


class ExplainEntityOutput(Contract):
    entity: dict[str, JsonValue]
    calculation_steps: list[str]  # các bước, công thức đã thế số
    parameters_used: list[DesignParameter]
    catalog_items_used: list[str]
