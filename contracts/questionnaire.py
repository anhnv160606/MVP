"""Contract bảng hỏi Phase 0 (docs/architecture.md §9.4)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import Contract, GlobalId, Issue, MissingData, Positive, Sha256
from contracts.playbook import SurveyShowIf
from contracts.project import Storey

EarthingSystem = Literal["TT", "TN-C-S", "TN-S"]

# Câu hỏi nguồn cấp bắt buộc (§9.1 bước 3, PR-04).
SUPPLY_PHASES_QUESTION = "supply.phases"
SUPPLY_EARTHING_QUESTION = "supply.earthing_system"
LOAD_QUESTION_PREFIX = "load."  # "load.<load_class_id>": số lượng thiết bị theo lớp phụ tải

# Phiếu khảo sát (§9.4): trạng thái xác nhận mỗi mục (cột "Trạng thái xác nhận" của phiếu) và
# ghi chú kỹ thuật của kỹ sư. Câu trả lời: "status.<item_no>", "note.<item_no>" (cấp công trình).
SURVEY_STATUSES = ("Đã chốt", "Chưa rõ", "Không áp dụng")
STATUS_QUESTION_PREFIX = "status."
NOTE_QUESTION_PREFIX = "note."
PrefillSource = Literal["ifc", "inferred"]


class QuestionnaireTemplateInput(Contract):
    model_revision: str


class RoomGroup(Contract):
    group_id: str
    space_type: str
    space_ids: list[GlobalId]
    suggested_device_options: list[str]  # load_class_id


class QuestionOption(Contract):
    value: str
    label: str
    item_no: str | None = None  # mục phiếu của lựa chọn (bảng kê thiết bị theo phòng)


class Question(Contract):
    question_id: str
    scope: Literal["header", "building", "room_group", "room"]
    text: str
    answer_type: Literal[
        "boolean",
        "integer",
        "number",
        "choice",
        "multi_choice",
        "text",
        "count_by_option",  # {option: số nguyên ≥ 0}
        "date",  # "YYYY-MM-DD"
        "space",  # space_id của một phòng IFC
    ]
    options: list[str] = Field(default_factory=list)
    required: bool
    # Phiếu khảo sát (mode="survey"); mặc định rỗng với bảng hỏi dạng cũ.
    item_no: str | None = None
    column: str | None = None  # cột bảng kê theo phòng
    unit: str | None = None
    min_value: int | None = None
    max_value: int | None = None
    choices: list[QuestionOption] = Field(default_factory=list)
    show_if: SurveyShowIf | None = None
    order: int = 0


class SurveyItemView(Contract):
    """Một mục phiếu (1.1 … 7.2) với câu hỏi con."""

    item_no: str
    title: str
    question: str  # câu hỏi chi tiết (nguyên văn phiếu)
    purpose: str
    question_ids: list[str]  # câu cấp công trình
    room_question_ids: list[str]  # cột bảng kê theo phòng thuộc mục này
    room_options: list[str]  # "<question_id>:<option>" của bảng kê thuộc mục này


class SurveySection(Contract):
    title: str
    items: list[SurveyItemView]


class RoomRow(Contract):
    """Một dòng bảng kê theo phòng (sheet 2)."""

    space_id: GlobalId
    storey_id: GlobalId
    storey_name: str | None
    name: str
    long_name: str | None
    area_m2: float | None


class InventoryElement(Contract):
    """Phần tử IFC kiến trúc (không gồm kết cấu/bao che) dùng để điền sẵn phiếu khảo sát."""

    element_id: GlobalId
    ifc_class: str
    name: str | None
    object_type: str | None
    type_name: str | None
    predefined_type: str | None
    storey_id: GlobalId | None
    space_id: GlobalId | None  # phòng chứa (quan hệ IFC hoặc điểm đặt nằm trong phòng)


class ModelInventory(Contract):
    model_revision: str
    project_name: str | None
    storeys: list[Storey]
    elements: list[InventoryElement]


class PrefillEvidence(Contract):
    element_id: GlobalId
    ifc_class: str
    name: str | None
    space_id: GlobalId | None


class Prefill(Contract):
    """Câu trả lời điền sẵn từ IFC. ``source="inferred"``: gợi ý, người dùng phải xác nhận."""

    question_id: str
    scope_id: str | None
    value: JsonValue
    source: PrefillSource
    option_sources: dict[str, PrefillSource] = Field(default_factory=dict)
    evidence: list[PrefillEvidence]
    rule_ids: list[str]
    notes: list[str]


class QuestionnaireTemplate(Contract):
    model_revision: str
    playbook_revision: Sha256
    current_revision: int  # revision bảng hỏi mới nhất (0 nếu chưa nộp) → expected_revision
    room_groups: list[RoomGroup]
    questions: list[Question]  # bắt buộc gồm "supply.phases", "supply.earthing_system"
    load_groups: list[dict[str, JsonValue]]
    # Phiếu khảo sát (§9.4). mode="legacy": snapshot playbook chưa có phiếu → câu "load.*".
    mode: Literal["legacy", "survey"] = "legacy"
    sections: list[SurveySection] = Field(default_factory=list)
    header_question_ids: list[str] = Field(default_factory=list)
    room_question_ids: list[str] = Field(default_factory=list)  # cột bảng kê theo phòng
    rooms: list[RoomRow] = Field(default_factory=list)
    prefill: list[Prefill] = Field(default_factory=list)
    statuses: list[str] = Field(default_factory=list)


class CustomDeviceInput(Contract):
    request_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    load_group: str | None = None
    p_w: Positive | None = None
    power_factor: float | None = Field(default=None, gt=0, le=1)
    phases: Literal[1, 3] = 1
    dedicated_circuit: bool | None = None


class CustomDeviceOutput(Contract):
    load_class_id: str  # sinh dạng "CUSTOM-<project>-<n>"
    item: dict[str, JsonValue]


class Answer(Contract):
    question_id: str
    scope_id: str | None = None  # space_id hoặc group_id; None = cấp công trình
    # Câu "load.*": số nguyên ≥ 0 hoặc {"count", "p_w"?, "power_factor"?, "dedicated_circuit"?, "hint"?}
    value: JsonValue


class QuestionnaireSubmitInput(Contract):
    model_revision: str
    expected_revision: int | None  # None khi nộp lần đầu
    answers: list[Answer] = Field(max_length=2000)


class QuestionnaireSubmitOutput(Contract):
    revision: int
    supply_profile_id: str | None
    requirement_count: int
    issues: list[Issue]


class LoadContextInput(Contract):
    space_id: GlobalId | None = None


class LoadRequirement(Contract):
    requirement_id: str  # ổn định qua các revision
    space_id: GlobalId | None
    load_class_id: str
    count: int = Field(ge=1)
    p_w: float | None
    power_factor: float | None
    phases: Literal[1, 3]
    dedicated_circuit: bool | None
    hint: str | None
    # M13: câu hỏi/lựa chọn sinh ra yêu cầu ("P.thiet_bi_khac:tu_lanh"): nhiều thiết bị chung lớp tải
    source_ref: str | None = None


class SupplyAnswer(Contract):
    phases: Literal[1, 3] | None
    earthing_system: EarthingSystem | None
    supply_profile_id: str | None


class LoadContext(Contract):
    status: Literal["ok", "partial", "missing"]
    questionnaire_revision: int
    model_revision: str
    playbook_revision: Sha256 | None = None
    supply: SupplyAnswer
    requirements: list[LoadRequirement]
    unknowns: list[MissingData]
    unallocated: list[LoadRequirement]  # yêu cầu cấp công trình chưa gắn phòng
    # Phiếu khảo sát đã nộp: {"answers": [...], "item_status": {...}, "summary": {...}}
    survey: dict[str, JsonValue] | None = None


# --- M04: bảng hỏi qua chat (docs/mcp-architecture.md §5) -----------------------------------

DraftSource = Literal["agent", "engineer"]  # M46: kỹ sư tick trong Workbench cũng lưu nháp


class DraftAnswer(Contract):
    """Một câu trả lời trong ``questionnaire_drafts.answers``."""

    question_id: str
    scope_id: str | None = None
    value: JsonValue
    source: DraftSource = "agent"
    updated_at: str | None = None


class DraftAnswersInput(Contract):
    """Câu trả lời kỹ sư tick trong chat hoặc trên phiếu (``value=None`` = xóa khỏi nháp)."""

    model_revision: str
    answers: list[Answer] = Field(min_length=1, max_length=200)


class QuestionnaireDraft(Contract):
    project_id: str
    version: int = Field(ge=1)
    base_revision: int = Field(
        ge=0
    )  # revision đã nộp khi lưu nháp; khác revision hiện tại → nháp cũ
    model_revision: str
    answers: list[DraftAnswer]
    updated_at: str | None = None


class HostQuestion(Contract):
    """Định nghĩa câu hỏi gọn cho host (một lần mỗi trang, các dòng ``entries`` tham chiếu)."""

    question_id: str
    scope: Literal["header", "building", "room_group", "room"]
    text: str
    answer_type: str
    item_no: str | None = None
    item_title: str | None = None
    unit: str | None = None
    min_value: int | None = None
    max_value: int | None = None
    choices: list[QuestionOption] = Field(default_factory=list)


class HostQuestionEntry(Contract):
    """Một chỗ cần hỏi kỹ sư: câu hỏi + phạm vi (phòng hoặc cấp công trình)."""

    question_id: str
    scope_id: str | None = None
    room: str | None = None  # "<tầng> · <tên phòng>" khi scope_id là phòng
    required: bool = False
    suggested_value: JsonValue = None  # gợi ý suy ra từ IFC (``inferred``): hỏi kỹ sư xác nhận
    suggestion_note: str | None = None
    answered_value: JsonValue = None  # giá trị đã có trong nháp/bản đã nộp (khi include_answered)
    answered_from: Literal["draft", "submitted"] | None = None


class QuestionnaireHostView(Contract):
    """Kết quả ``questionnaire_get_template`` cho host: chỉ chỗ chưa điền sẵn từ IFC, theo trang."""

    model_revision: str
    current_revision: int  # revision đã nộp mới nhất (0 nếu chưa nộp)
    draft_version: int | None
    counts: dict[str, int]
    questions: list[HostQuestion]
    entries: list[HostQuestionEntry]


class QuestionnaireDraftSaveOutput(Contract):
    draft_version: int
    saved: int  # số câu ghi hoặc thay
    removed: int  # số câu xóa khỏi nháp (value = null)
    rejected: int  # số câu bị từ chối (chi tiết trong issues)
    answers_in_draft: int
    review_url: str
    next_step: str
