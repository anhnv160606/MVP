"""Contract playbook (docs/architecture.md §8.6, §10.3, §11.2, §14.7).

Snapshot playbook là bản đọc toàn bộ bảng lớp tính toán tại một thời điểm, sắp xếp theo khóa chính,
cộng thiết bị tùy chỉnh của project (tiền tố ``CUSTOM-``). ``playbook_revision`` là
``canonical_hash`` của nội dung snapshot (không gồm ``playbook_revision`` và ``created_at``).

Mọi dòng mang ``verification_status`` (giá trị domain ``trang_thai_kiem_chung`` hoặc trạng thái do
người dùng khai báo) và ``assumption_note`` (cột ``ghi_chu_gia_dinh``, §14.2.7).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import Contract, Dimensions, Sha256

APPROVED_STATUS = "Đã phê duyệt"

CatalogCategory = Literal["cable", "protective_device", "cabinet", "conduit", "tray", "fitting"]
Curve = Literal["B", "C", "D"]


class SupplyProfile(Contract):
    """Nguồn cấp (bảng ``nguon_cap``). Mở rộng §11.2 với dữ liệu ngắn mạch và trạng thái."""

    supply_profile_id: str  # nguon_cap.ma_nguon
    name: str
    phases: Literal[1, 3]
    u0_v: float  # điện áp pha-trung tính
    un_v: float  # điện áp dây (= u0_v với 1 pha)
    frequency_hz: float
    earthing_system: Literal["TT", "TN-C-S", "TN-S"]
    ik3_ka: float | None = None
    transformer_kva: float | None = None
    uk_pct: float | None = None
    r_source_mohm: float | None = None
    x_source_mohm: float | None = None
    earth_resistance_ohm: float | None = None
    max_demand_kw: float | None = None
    entry_point_hint: str | None = None
    verification_status: str
    assumption_note: str | None = None


class DesignParameter(Contract):
    """Tham số thiết kế (bảng ``tham_so_thiet_ke``), §8.6."""

    code: str
    group: str
    value_num: float | None
    value_text: str | None
    unit: str | None
    description: str
    standard_ref: str | None
    verification_status: str
    assumption_note: str | None = None


class LoadClass(Contract):
    """Lớp phụ tải (``lop_phu_tai`` hoặc thiết bị tùy chỉnh ``CUSTOM-*``), §10.3."""

    load_class_id: str  # lop_phu_tai.ma_lop_phu_tai
    name: str
    load_group: str
    p_min_w: float | None
    p_max_w: float | None
    demand_factor: float | None  # None → phải lấy từ quy_tac_phan_mach / kỹ sư
    power_factor: float | None
    phases: Literal[1, 3] | None = None
    source: str | None
    verification_status: str
    assumption_note: str | None = None


class TerminalClass(Contract):
    """Lớp đầu cuối (``lop_dau_cuoi``), §10.3."""

    terminal_class_id: str  # lop_dau_cuoi.ma_lop_dau_cuoi
    name: str
    load_class_id: str
    supply_type: str
    circuit_group: str  # khóa nối sang quy_tac_phan_mach
    connection_point: str
    applicable_spaces: str | None
    voltage_drop_limit_pct: float | None
    verification_status: str
    assumption_note: str | None = None


class ObjectRule(Contract):
    """Quy tắc nhận diện đối tượng IFC (``quy_tac_doi_tuong``), §10.3.

    ``terminal_class_id = None`` với dòng nhận diện không gian; ``common_spaces`` cho biết loại
    không gian (ví dụ ``'Hộp kỹ thuật'``, ``'Cầu thang'``).
    """

    rule_id: str
    name: str
    ifc_field: str
    keywords: list[str]
    match_method: str
    terminal_class_id: str | None
    common_spaces: str | None = None
    extra_condition: str | None
    warning_action: str | None
    verification_status: str
    assumption_note: str | None = None


class RoomRule(Contract):
    """Quy tắc phòng (``quy_tac_phong``)."""

    space_type: str  # quy_tac_phong.loai_khong_gian
    typical_devices: str
    placement_principle: str
    mounting_height_text: str
    mounting_height_m: float | None
    extra_checks: str
    warning_limits: str
    verification_status: str
    assumption_note: str | None = None


class CircuitRule(Contract):
    """Quy tắc phân mạch (``quy_tac_phan_mach``), §14.7."""

    circuit_group: str
    kind: Literal["lighting", "socket", "dedicated"]
    dedicated: bool
    max_points: int | None
    max_p_w: float | None
    demand_factor: float | None
    default_power_factor: float | None
    min_phase_mm2: float
    min_in_a: float | None
    default_curve: Curve | None
    allowed_curves: list[Curve]
    voltage_drop_limit_pct: float | None
    mixable_with: list[str]
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None


class RcdRule(Contract):
    """Quy tắc chống dòng rò (``quy_tac_bao_ve_dong_ro``), §14.7."""

    rule_id: str
    circuit_group: str | None
    space_type: str | None
    requirement: Literal["bat_buoc", "khuyen_nghi", "khong"]
    idn_ma: int | None
    rcd_type: Literal["AC", "A", "F", "B"] | None
    implementation: Literal["shared_rccb", "per_circuit_rcbo"]
    priority: int
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None
    # Chỉ áp dụng cho hệ nối đất này (``he_noi_dat``); None = mọi hệ. Nhà TT cần RCD cho mọi mạch
    # vì CB không bảo đảm tự cắt khi chạm vỏ (lỗi N3).
    earthing_system: Literal["TT", "TN-C-S", "TN-S"] | None = None


class PanelLocationRule(Contract):
    """Quy tắc vị trí tủ (``quy_tac_vi_tri_tu``), §14.7."""

    rule_id: str
    panel_role: Literal["main", "storey", "sub", "all"]
    space_type: str
    allowed: bool
    penalty: float
    min_door_clearance_m: float | None
    notes: str | None = None
    verification_status: str
    assumption_note: str | None = None


class PanelEnvelope(Contract):
    """Kích thước tủ dự kiến (``kich_thuoc_tu_du_kien``), §14.7."""

    panel_role: Literal["main", "storey", "sub"]
    phases: Literal[1, 3]
    mounting: Literal["recessed", "surface"]
    dimensions_m: Dimensions
    verification_status: str
    assumption_note: str | None = None


DeviceType = Literal["outlet", "light", "switch", "junction_box", "appliance", "isolator"]


class MountingHeightRule(Contract):
    """Cao độ lắp đặt theo loại thiết bị (``quy_tac_cao_do_lap_dat``, F010).

    ``terminal_class_id``/``space_type`` ``None`` = áp dụng mọi lớp/mọi phòng. ``mounting="tran"``:
    cao độ = trần (hoặc đáy sàn trên), ``height_m = None``.
    """

    rule_id: str
    device_type: DeviceType
    terminal_class_id: str | None
    space_type: str | None
    mounting: Literal["tuong", "tran", "san"]
    height_m: float | None
    tolerance_m: float
    size_m: Dimensions  # khối biểu diễn trong layer IFC
    verification_status: str
    assumption_note: str | None = None


class DeviceSuggestion(Contract):
    """Gợi ý thiết bị cho phòng (§10.3 ``playbook_query_devices``)."""

    load_class_id: str
    name: str
    terminal_class_ids: list[str]
    device_type: DeviceType | None
    typical_count_rule: str | None
    placement_rule: str | None
    mounting_height_m: float | None
    verification_status: str


class CatalogItem(Contract):
    """Mục catalog thống nhất cho ``playbook_query_catalog`` và engine, §14.6."""

    catalog_id: str
    category: CatalogCategory
    display_name: str
    specs: dict[str, JsonValue]  # cột kỹ thuật của bảng nguồn, tên cột tiếng Anh
    manufacturer: str | None
    product_code: str | None
    verification_status: str
    assumption_note: str | None = None


SurveyScope = Literal["header", "building", "room"]
SurveyAnswerType = Literal[
    "choice", "multi_choice", "integer", "count_by_option", "text", "date", "space"
]


class SurveyItem(Contract):
    """Mục phiếu khảo sát (``muc_khao_sat``, sheet 1), §9.4."""

    item_no: str  # "1.1" … "7.2"
    section: str  # "I. THÔNG TIN CHUNG & NGUỒN ĐIỆN CẤP"
    section_order: int
    title: str  # hạng mục
    question: str  # câu hỏi chi tiết (nguyên văn phiếu)
    purpose: str  # mục đích thiết kế kỹ thuật
    order: int
    verification_status: str
    assumption_note: str | None = None


class SurveyShowIf(Contract):
    """Điều kiện hiển thị: câu ``question_id`` (cùng phạm vi) có một trong ``any_of`` hoặc > ``greater_than``."""

    question_id: str
    any_of: list[str] = Field(default_factory=list)
    greater_than: int | None = None


class SurveyQuestion(Contract):
    """Câu hỏi con của phiếu (``cau_hoi_khao_sat``), §9.4."""

    question_id: str
    item_no: str | None  # None: phần đầu phiếu hoặc cột riêng của bảng kê theo phòng
    scope: SurveyScope
    label: str
    column: str | None  # cột bảng kê theo phòng (sheet 2)
    answer_type: SurveyAnswerType
    min_value: int | None
    max_value: int | None
    unit: str | None
    required: bool
    order: int
    load_class_id: str | None  # câu số lượng → yêu cầu tải lớp này
    power_from: str | None  # câu (cùng phòng) có lựa chọn mang công suất
    overrides: str | None  # "<question_id>:<option>" bị ghi đè công suất / số pha
    show_if: SurveyShowIf | None
    verification_status: str
    assumption_note: str | None = None


class SurveyOption(Contract):
    """Lựa chọn của câu hỏi khảo sát (``lua_chon_khao_sat``)."""

    question_id: str
    value: str
    label: str
    order: int
    item_no: str | None
    load_class_id: str | None
    p_w: float | None
    phases: Literal[1, 3] | None
    max_area_m2: float | None
    room_keywords: list[str]
    verification_status: str
    assumption_note: str | None = None


PrefillTarget = Literal["element", "space", "both", "model"]
PrefillMode = Literal[
    "set",
    "add",
    "count",
    "by_room",
    "by_area",
    "containing_space",
    "storey_count",
    "floor_area",
    "project_name",
]


class PrefillRule(Contract):
    """Quy tắc điền sẵn câu trả lời từ IFC (``quy_tac_dien_san``), §9.4."""

    rule_id: str
    name: str
    target: PrefillTarget
    ifc_classes: list[str]
    keyword_groups: list[list[str]]  # mọi nhóm phải khớp ít nhất một đối tượng trong phạm vi
    exclude_keywords: list[str]
    question_id: str
    mode: PrefillMode
    value: str | None
    confidence: Literal["ifc", "inferred"]
    order: int
    note: str
    verification_status: str
    assumption_note: str | None = None


class LightingStandard(Contract):
    """``tieu_chuan_chieu_sang`` (F038): độ rọi yêu cầu theo loại không gian."""

    standard_id: str
    space_label: str
    keywords: list[str]  # không dấu, khớp theo từ trên Name/LongName của IfcSpace
    priority: int
    is_default: bool
    required_lux: float  # 0 → không bố trí chiếu sáng chung
    work_plane_height_m: float
    maintenance_factor: float
    lpd_max_w_m2: float | None
    luminaire_id: str
    standard_ref: str | None
    verification_status: str
    assumption_note: str | None = None


class Luminaire(Contract):
    """``den_chieu_sang`` (F038)."""

    luminaire_id: str
    name: str
    distribution: str  # khóa sang UtilizationFactor
    power_w: float
    flux_lm: float
    max_spacing_ratio: float  # khoảng cách đèn / độ cao treo trên mặt làm việc tối đa
    standard_ref: str | None
    verification_status: str
    assumption_note: str | None = None
    terminal_class_id: str | None = (
        None  # den_chieu_sang.ma_lop_dau_cuoi (F041): lớp đầu cuối của đèn
    )
    # M18: hình 3D của đèn; None → kích thước của quy tắc lắp đặt
    mounting: Literal["am_tran", "op_tran"] | None = None
    diameter_m: float | None = None
    depth_m: float | None = None  # chiều cao đèn, gồm phần âm trần


class UtilizationFactor(Contract):
    """``he_so_su_dung_den`` (F038): U theo kiểu phân bố và chỉ số phòng K."""

    distribution: str
    room_index: float
    factor: float
    verification_status: str
    assumption_note: str | None = None


class FurnitureRule(Contract):
    """``nhan_dien_noi_that`` (F045): nhận diện nội thất/thiết bị vệ sinh IFC theo từ khóa."""

    rule_id: str
    furniture_kind: str  # giuong, ke_tivi, bep_nau, lavabo... khóa sang OutletRule
    name: str
    keywords: list[str]  # không dấu, khớp theo từ trên Name/ObjectType/tên kiểu
    priority: int
    clearance_parameter: str | None = None  # mã tham số: ổ cắm cách nội thất tối thiểu
    wet_zone: Literal["bon_tam", "sen_khong_khay"] | None = None  # vùng khu tắm
    tall: bool = False  # nội thất cao che kín tường: không đặt ổ phía sau ở mọi cao độ
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None


class OutletRoomRule(Contract):
    """``quy_tac_o_cam_phong`` (F045): số vị trí ổ cắm và lớp đầu cuối theo loại phòng."""

    rule_id: str
    space_label: str
    keywords: list[str]  # không dấu, khớp theo từ trên Name/LongName của IfcSpace
    priority: int
    is_default: bool
    min_count: int
    target_count: int
    terminal_class_id: str | None
    waterproof: bool
    fill_height_m: float | None = None  # cao độ ổ bổ sung; None = quy tắc cao độ lắp đặt
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None


class OutletRule(Contract):
    """``quy_tac_o_cam`` (F045): điểm ổ cắm sinh theo một loại nội thất."""

    rule_id: str
    furniture_kind: str
    room_rule_id: str | None  # None = mọi phòng
    purpose: str
    arrangement: Literal["hai_ben", "mot_ben", "giua"]
    wall_side: Literal["ngan", "dai", "gan_nhat"]  # cạnh nội thất tựa tường
    offset_m: float
    height_m: float
    socket: Literal["don", "doi"]
    waterproof: bool
    dedicated_circuit: bool
    skip_clearance: bool  # không xét khoảng cách chậu rửa/bếp nấu
    terminal_class_id: str | None
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None


class ApplianceRule(Contract):
    """``quy_tac_dat_thiet_bi`` (F051): cách engine đặt điều hòa, bình nóng lạnh, quạt hút.

    Một lớp đầu cuối có thể có nhiều quy tắc, thử theo ``priority`` (ví dụ bình nóng lạnh thấp, rồi cao
    trên vùng khu tắm). ``question_id``/``allowed_answers``: chỉ áp dụng khi phiếu khảo sát chọn kiểu
    máy này; chưa trả lời thì theo ``when_unanswered``."""

    rule_id: str
    kind: Literal["dieu_hoa", "binh_nong_lanh", "quat_hut", "den_suoi", "dan_nong"]
    device_name: str
    terminal_class_id: str
    priority: int
    mounting: Literal["tuong", "tran"]
    height_m: float | None  # tâm máy so với sàn; None khi gắn trần
    side_clearance_m: float  # khoảng trống mỗi bên thân máy
    ceiling_clearance_m: float  # khoảng trống trên đỉnh máy
    front_clearance_m: float  # khoảng trống phía trước (gió, bảo trì)
    spacing_m: float  # cách máy cùng loại (gắn trần: cả đèn)
    terminal_gap_m: float  # từ mép máy tới tâm điểm chờ đặt bên cạnh
    avoid_above_door: bool
    avoid_wet_zone: bool
    exterior_only: bool
    near_kinds: list[str] = Field(default_factory=list)  # loại nội thất mốc, theo ưu tiên
    avoid_kinds: list[str] = Field(default_factory=list)  # không thổi vào / không treo phía trên
    question_id: str | None = None
    allowed_answers: list[str] = Field(default_factory=list)
    when_unanswered: bool = True
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None


class SupplyRule(Contract):
    """``thiet_bi_cap_dien`` (M13): một điểm cấp điện của một loại thiết bị (TV có hai dòng).

    Playbook quyết định kiểu đấu nối (``o_cam`` → outlet, ``dau_cho`` → junction_box) và cách tìm vị trí.
    Thiết bị "có sẵn trong IFC" khi khớp ``ifc_keywords`` hoặc nội thất thuộc ``ifc_kinds``."""

    rule_id: str
    device_code: str
    device_name: str
    purpose: str
    connection: Literal["o_cam", "dau_cho"]
    method: Literal["canh_moc", "do_tuong", "canh_cua", "chi_ifc"]
    terminal_class_id: str | None  # None = lớp ổ cắm của phòng (quy_tac_o_cam_phong)
    anchor_kinds: list[str] = Field(default_factory=list)
    arrangement: Literal["mot_ben", "giua"]
    wall_side: Literal["ngan", "dai", "gan_nhat"]
    opening_kind: Literal["door", "window"] | None = None  # với canh_cua
    offset_m: float
    height_m: float | None  # None: mép trên cửa (canh_cua)
    socket: Literal["don", "doi"]
    waterproof: bool
    dedicated_circuit: bool
    skip_clearance: bool
    ifc_keywords: list[str] = Field(default_factory=list)
    ifc_kinds: list[str] = Field(default_factory=list)
    requirement_refs: list[str] = Field(
        default_factory=list
    )  # LoadRequirement.source_ref / câu hỏi
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None


class CeilingLuminaireRule(Contract):
    """``den_theo_loai_tran`` (M14): đèn theo câu trả lời loại trần."""

    ceiling_type: str  # P.loai_tran
    luminaire_id: str
    accepted_ids: list[str] = Field(default_factory=list)  # đèn mặc định của phòng được giữ nguyên
    verification_status: str
    assumption_note: str | None = None


class SwitchType(Contract):
    """``loai_cong_tac`` (M15)."""

    type_id: str
    name: str
    kind: Literal["thuong", "dao_chieu", "binh_nong_lanh"]
    terminal_class_id: str | None
    poles: int
    indicator: bool
    rated_current_a: float
    max_gangs: int = Field(ge=1)
    height_m: float
    standard_ref: str | None = None
    verification_status: str
    assumption_note: str | None = None


class SwitchRoomRule(Contract):
    """``quy_tac_cong_tac_phong`` (M15): vai trò phòng khi chọn cửa và chỗ đặt công tắc."""

    rule_id: str
    space_label: str
    keywords: list[str]
    priority: int
    is_default: bool
    role: Literal["o", "loi_di", "ve_sinh", "phu", "cau_thang"]
    outside_door: bool  # đặt ở phòng bên ngoài cửa
    verification_status: str
    assumption_note: str | None = None


class PlaybookSnapshot(Contract):
    """Snapshot playbook đã ghim (§14.2.4, §14.7). Lưu ở ``playbook-snapshots/{revision}.json``."""

    playbook_revision: Sha256
    created_at: str
    supply_profiles: list[SupplyProfile]
    parameters: dict[str, DesignParameter]
    load_classes: list[LoadClass]
    terminal_classes: list[TerminalClass]
    object_rules: list[ObjectRule]
    room_rules: list[RoomRule]
    circuit_rules: list[CircuitRule]
    rcd_rules: list[RcdRule]
    panel_location_rules: list[PanelLocationRule]
    panel_envelopes: list[PanelEnvelope]
    install_methods: list[dict[str, JsonValue]]
    ampacity: list[dict[str, JsonValue]]
    temperature_factors: list[dict[str, JsonValue]]
    grouping_factors: list[dict[str, JsonValue]]
    routing_rules: list[dict[str, JsonValue]]
    catalog: list[CatalogItem]
    mounting_rules: list[MountingHeightRule] = Field(default_factory=list)
    # Phiếu khảo sát (§9.4). Snapshot cũ không có → bảng hỏi dạng cũ (``load.*``).
    survey_items: list[SurveyItem] = Field(default_factory=list)
    survey_questions: list[SurveyQuestion] = Field(default_factory=list)
    survey_options: list[SurveyOption] = Field(default_factory=list)
    prefill_rules: list[PrefillRule] = Field(default_factory=list)
    # Tính toán chiếu sáng (F038). Snapshot cũ không có → PLAYBOOK_MISSING_DATA khi tính.
    lighting_standards: list[LightingStandard] = Field(default_factory=list)
    luminaires: list[Luminaire] = Field(default_factory=list)
    utilization_factors: list[UtilizationFactor] = Field(default_factory=list)
    # Ổ cắm theo nội thất (F045). Snapshot cũ không có → không sinh ổ tự động (PLAYBOOK_MISSING_DATA).
    furniture_rules: list[FurnitureRule] = Field(default_factory=list)
    outlet_room_rules: list[OutletRoomRule] = Field(default_factory=list)
    outlet_rules: list[OutletRule] = Field(default_factory=list)
    # Điều hòa, bình nóng lạnh, quạt hút (F051). Rỗng → Agent đặt như trước.
    appliance_rules: list[ApplianceRule] = Field(default_factory=list)
    # Bốn engine một lượt chạy (M13–M15). Rỗng → chạy theo quy tắc cũ, không có công tắc.
    supply_rules: list[SupplyRule] = Field(default_factory=list)
    ceiling_luminaires: list[CeilingLuminaireRule] = Field(default_factory=list)
    switch_types: list[SwitchType] = Field(default_factory=list)
    switch_room_rules: list[SwitchRoomRule] = Field(default_factory=list)


# --- tool §8.6 -------------------------------------------------------------------


class GetParametersInput(Contract):
    group: str | None = (
        None  # "sut_ap" | "ngan_mach" | "phan_mach" | "tuyen_day" | "du_phong" | ...
    )
    codes: list[str] | None = None


class GetParametersOutput(Contract):
    playbook_revision: Sha256
    parameters: list[DesignParameter]


class QueryCatalogInput(Contract):
    category: CatalogCategory
    filters: dict[str, JsonValue] = Field(
        default_factory=dict
    )  # ví dụ {"kind": "mcb", "in_a_min": 16}
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class QueryCatalogOutput(Contract):
    playbook_revision: Sha256
    items: list[CatalogItem]
