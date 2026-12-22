"""Contract Phase 1 — đặt thiết bị (docs/architecture.md §10.2, §10.3)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import (
    Contract,
    EntityMeta,
    ErrorCode,
    GlobalId,
    Issue,
    MissingData,
    Point3,
    Stage,
)
from contracts.playbook import DeviceType
from contracts.project import ElementRef, Opening, Space, SpaceGeometry, WallFace

# Ánh xạ loại thiết bị → lớp IFC4 (§6.2).
DEVICE_IFC_CLASS: dict[str, str] = {
    "outlet": "IfcOutlet",
    "light": "IfcLightFixture",
    "switch": "IfcSwitchingDevice",
    "junction_box": "IfcJunctionBox",
    "appliance": "IfcElectricAppliance",
    "isolator": "IfcSwitchingDevice",
}
# Trường của PlacedDevice mà kỹ sư sửa được qua placement_modify_draft (khóa khi sửa).
EDITABLE_DEVICE_FIELDS: frozenset[str] = frozenset(
    {
        "name",
        "device_type",
        "space_id",
        "host_id",
        "position_m",
        "orientation",
        "requirement_id",
        "load_class_id",
        "terminal_class_id",
        "p_w",
        "power_factor",
        "phases_required",
        "controls_device_ids",
        "linked_device_ids",
        "dedicated_circuit",
        "rule_ids",
        "properties",
    }
)


class Orientation(Contract):
    yaw_deg: float = 0.0  # quay quanh trục Z thế giới


class PlacedDevice(Contract):
    device_id: str  # UUID ổn định
    proposed_id: str  # id Agent đặt trong một plan, giữ ổn định giữa các lần lưu
    ifc_global_id: GlobalId  # tất định từ device_id
    name: str | None = None  # tên hiển thị/IFC Name (F042), backend gán khi lưu; None ở draft cũ
    device_type: DeviceType
    ifc_class: str  # IfcOutlet | IfcLightFixture | IfcSwitchingDevice | ...
    space_id: GlobalId
    storey_id: GlobalId
    host_id: GlobalId  # tường/sàn/trần gắn thiết bị
    position_m: Point3
    orientation: Orientation
    mounting_height_m: float  # so với sàn hoàn thiện
    requirement_id: str | None  # liên kết yêu cầu questionnaire
    load_class_id: str | None  # None với thiết bị không tiêu thụ (công tắc)
    terminal_class_id: str | None
    p_w: float | None  # công suất đặt
    power_factor: float | None
    phases_required: Literal[1, 3] = 1
    requires_supply: bool  # False với công tắc
    controls_device_ids: list[str] = Field(default_factory=list)  # công tắc → đèn/quạt hút/bình
    # M13: dàn nóng ↔ dàn lạnh (hai chiều): device_id, hoặc GlobalId nếu máy có sẵn trong IFC
    linked_device_ids: list[str] = Field(default_factory=list)
    dedicated_circuit: bool | None = None
    rule_ids: list[str] = Field(default_factory=list)
    properties: dict[str, JsonValue] = Field(default_factory=dict)
    meta: EntityMeta


class EngineNote(Contract):
    """Việc engine không làm được hoặc phải giả định trong lượt chạy (M12); validator đổi thành cảnh báo."""

    code: ErrorCode
    engine: Literal["chieu_sang", "thiet_bi", "o_cam", "cong_tac"]
    space_id: GlobalId | None = None
    entity_id: str | None = None
    message: str


class PlacementPayload(Contract):
    schema_version: Literal[2] = 2
    devices: list[PlacedDevice] = Field(max_length=2000)
    # F047: proposed_id thiết bị engine/Agent đặt mà kỹ sư đã xóa → lần chạy lại không đặt lại.
    removed_ids: list[str] = Field(default_factory=list)
    # F051: yêu cầu bảng hỏi engine không đặt được → lý do hiển thị cho kỹ sư.
    unplaced: dict[str, str] = Field(default_factory=dict)
    engine_notes: list[EngineNote] = Field(default_factory=list)  # M12


class PlacementProposal(Contract):
    proposed_id: str = Field(min_length=1, max_length=100)
    name: str | None = Field(
        default=None, max_length=120
    )  # tên gốc (F042); số thứ tự do backend thêm
    device_type: DeviceType
    space_id: GlobalId
    host_id: GlobalId
    position: Point3
    orientation: Orientation | None = None
    load_class_id: str | None = None
    terminal_class_id: str | None = None
    requirement_id: str | None = None
    controls: list[str] = Field(default_factory=list)  # proposed_id thiết bị mà công tắc điều khiển
    dedicated_circuit: bool | None = None  # M13: mạch riêng theo playbook; None = theo yêu cầu
    rule_ids: list[str] = Field(default_factory=list)
    properties: dict[str, JsonValue] = Field(default_factory=dict)


class Equipment(Contract):
    """Thiết bị dùng điện cố định cần điểm chờ (F039): phần tử IFC kiến trúc khớp quy tắc nhận diện
    (``source="ifc"``, id = GlobalId) hoặc thiết bị ``appliance`` Agent đặt (``source="agent"``,
    id = device_id)."""

    equipment_id: str
    source: Literal["ifc", "agent"]
    name: str | None
    space_id: GlobalId
    position: Point3
    terminal_class_id: str
    requirement_id: str | None = None
    rule_ids: list[str] = Field(default_factory=list)
    host_id: GlobalId | None = None
    # F051: thiết bị engine đặt → điểm chờ nằm cạnh máy, cùng cao độ, theo quy tắc này.
    placement_rule_id: str | None = None
    terminal_offset_m: float | None = None
    terminal_direction: list[float] | None = None
    outside: bool = False  # M13: máy gắn mặt ngoài tường → điểm chờ cũng ở mặt ngoài
    linked_ids: list[str] = Field(default_factory=list)  # M13: dàn nóng ↔ dàn lạnh


class TerminalPointSpec(Contract):
    """Điểm chờ engine sinh cho một ``Equipment``; tool dựng thành ``PlacedDevice`` junction_box."""

    key: str  # proposed_id tất định: "tp-<equipment_id>"
    serves: str  # equipment_id
    source: Literal["ifc", "agent"]
    space_id: GlobalId
    host_id: GlobalId
    position: Point3
    yaw_deg: float
    terminal_class_id: str
    load_class_id: str | None
    requirement_id: str | None
    rule_ids: list[str]
    placement_rule_id: str | None = None  # F051
    outside: bool = False  # M13


class OutletCandidate(Contract):
    """Vị trí ổ cắm hợp lệ do engine sinh (F044, §10.9); LLM chọn theo ``tags``."""

    label: str  # O1..
    wall_ref: str  # "W2@1.20" (m từ đầu tường)
    x_m: float
    y_m: float
    anchor: bool  # điểm neo (góc, giữa tường, cạnh cửa/thiết bị) hay điểm lưới
    tags: list[str] = Field(default_factory=list)


class RejectedCandidate(Contract):
    wall_ref: str
    x_m: float
    y_m: float
    reason: str  # goc, cua_di, canh_cua, cua_so, gan_thiet_bi, vuot_so_luong


class OutletCandidates(Contract):
    kept: list[OutletCandidate] = Field(default_factory=list)
    rejected: list[RejectedCandidate] = Field(default_factory=list)


class FurnitureItem(Contract):
    """Nội thất / thiết bị vệ sinh đọc từ IFC kiến trúc (F045, ``ifc_engine/furniture.py``)."""

    element_id: GlobalId
    ifc_class: str
    name: str | None
    type_name: str | None = None
    object_type: str | None = None
    storey_id: GlobalId | None
    space_id: GlobalId | None
    outline: list[Point3]  # hình chữ nhật xoay nhỏ nhất bao dấu chân (4 đỉnh), z = cao độ đặt


class PlannedOutlet(Contract):
    """Ổ cắm engine đặt cho một phòng (F045, §10.10)."""

    label: str  # A1..
    purpose: str  # dau_giuong, tivi, mat_bep... ; "chung" = ổ bổ sung từ ứng viên F044
    rule_id: str | None  # quy_tac_o_cam.ma_quy_tac; None với ổ bổ sung
    furniture_id: GlobalId | None
    wall_ref: str  # "W2@1.20"
    x_m: float
    y_m: float
    height_m: float  # tâm ổ so với sàn hoàn thiện
    terminal_class_id: str | None
    socket: Literal["don", "doi"]
    waterproof: bool
    shutter: bool  # thấp hơn BO_TRI_O_CAM_MAN_CHE_DUOI_M → ổ có màn che
    dedicated_circuit: bool


class UnplacedOutlet(Contract):
    purpose: str
    rule_id: str | None
    furniture_id: GlobalId | None
    reason: str  # khong_sat_tuong, bi_chan, ...


class OutletPlan(Contract):
    space_id: GlobalId
    room_rule_id: str | None
    min_count: int
    target_count: int
    outlets: list[PlannedOutlet] = Field(default_factory=list)
    unplaced: list[UnplacedOutlet] = Field(default_factory=list)
    furniture: dict[str, str] = Field(default_factory=dict)  # GlobalId → loại nội thất nhận diện
    notes: list[str] = Field(default_factory=list)


class PlannedAppliance(Contract):
    """Điều hòa / bình nóng lạnh / quạt hút engine đặt (F051, §10.13)."""

    label: str  # DH1, NL1, QH1
    kind: str
    name: str
    rule_id: str  # quy_tac_dat_thiet_bi.ma_quy_tac
    requirement_id: str | None
    terminal_class_id: str
    mounting: Literal["tuong", "tran"]
    wall_ref: str | None  # "W2@1.20"; None khi gắn trần
    host_id: GlobalId | None  # tường; None khi gắn trần (tool chọn trần của phòng)
    x_m: float
    y_m: float
    height_m: float  # tâm máy so với sàn hoàn thiện
    yaw_deg: float
    terminal_offset_m: float  # tâm máy → tâm điểm chờ
    terminal_direction: list[float] = Field(min_length=2, max_length=2)  # vector đơn vị mặt bằng
    assumed: str | None = None  # N4: engine giả định (hạ cao độ vì trần thấp…), kỹ sư xem lại


class UnplacedAppliance(Contract):
    label: str
    terminal_class_id: str
    requirement_id: str | None
    reasons: list[str]  # mã lý do, một mã mỗi quy tắc đã thử
    message: str  # lý do cho kỹ sư


class AppliancePlan(Contract):
    space_id: GlobalId
    appliances: list[PlannedAppliance] = Field(default_factory=list)
    unplaced: list[UnplacedAppliance] = Field(default_factory=list)


class PlannedSupply(Contract):
    """Ổ cắm/đầu chờ engine đặt cho một thiết bị điện (M13, ``thiet_bi_cap_dien``)."""

    key: str  # phần cuối proposed_id, ổn định giữa các lượt chạy
    rule_id: str
    device_code: str
    requirement_id: str | None
    element_id: GlobalId | None  # thiết bị/nội thất IFC được cấp điện hoặc làm mốc
    in_ifc: bool  # thiết bị có sẵn trong IFC (False: bổ sung từ bảng hỏi)
    wall_ref: str
    x_m: float
    y_m: float
    height_m: float
    assumed: str | None = None  # N4: IFC không có vị trí thiết bị, engine đặt tạm


class UnplacedSupply(Contract):
    key: str
    rule_id: str
    device_code: str
    requirement_id: str | None
    element_id: GlobalId | None
    reason: str
    message: str


class SupplyPlan(Contract):
    space_id: GlobalId
    points: list[PlannedSupply] = Field(default_factory=list)
    unplaced: list[UnplacedSupply] = Field(default_factory=list)


class PlannedOutdoor(Contract):
    """Dàn nóng engine đặt (M13), nối với một hay nhiều dàn lạnh."""

    key: str
    rule_id: str
    space_id: GlobalId
    host_id: GlobalId
    outside: bool  # gắn mặt ngoài tường, nằm ngoài mặt bằng phòng
    wall_ref: str
    x_m: float
    y_m: float
    height_m: float
    yaw_deg: float
    terminal_offset_m: float
    terminal_direction: list[float] = Field(min_length=2, max_length=2)


class OutdoorPlan(Contract):
    units: list[PlannedOutdoor] = Field(default_factory=list)
    links: dict[str, list[str]] = Field(default_factory=dict)  # dàn nóng → các dàn lạnh
    unplaced: dict[str, str] = Field(default_factory=dict)  # khóa dàn nóng → lý do


class PlannedSwitch(Contract):
    """Một mặt công tắc (M15)."""

    key: str  # CT1.., CTNL1..
    controls_space_id: GlobalId  # phòng có thiết bị được điều khiển
    space_id: GlobalId  # phòng đặt công tắc
    type_id: str
    two_way: bool
    gangs: list[tuple[str, list[str]]]  # (tên nút, proposed_id được điều khiển)
    wall_ref: str
    x_m: float
    y_m: float
    height_m: float
    side: Literal["tay_nam", "khong_ro", "loi_mo"]


class SwitchPlan(Contract):
    switches: list[PlannedSwitch] = Field(default_factory=list)
    unplaced: dict[str, str] = Field(default_factory=dict)  # "<space_id>:<nhóm>" → lý do


class PlacementValidateInput(Contract):
    proposals: list[PlacementProposal] = Field(max_length=2000)
    rules: dict[str, JsonValue] = Field(default_factory=dict)  # ví dụ {"min_separation_m": 0.15}


class PlacementContext(Contract):
    space: Space
    geometry: SpaceGeometry
    openings: list[Opening]
    candidate_hosts: list[WallFace]
    ceiling_host_ids: list[GlobalId] = Field(default_factory=list)  # IfcCovering/IfcSlab trên phòng
    existing_devices: list[PlacedDevice]  # đã có trong draft/approved
    furniture_hints: list[ElementRef]  # IfcFurniture nếu có


class ListedDevice(Contract):
    source: Literal["draft", "approved"]
    device: PlacedDevice


class PreliminaryLoadInput(Contract):
    scope_type: Literal["room", "floor", "zone", "building"]
    scope_id: str | None = None


class PreliminaryLoadOutput(Contract):
    scope_type: str
    scope_id: str | None
    p_installed_w: float | None
    p_demand_w: float | None
    s_demand_va: float | None
    by_load_class: list[dict[str, JsonValue]]
    unknown_loads: list[MissingData]


class ApplyOutput(Contract):
    stage: Stage
    plan_id: str
    version: int
    layer_file_id: str | None
    working_model_file_id: str | None
    created: int
    updated: int
    removed: int
    issues: list[Issue]
