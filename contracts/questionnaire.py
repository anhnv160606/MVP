"""Contract bảng hỏi Phase 0 (docs/architecture.md §9.4)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import Contract, GlobalId, Issue, MissingData, Positive, Sha256

EarthingSystem = Literal["TT", "TN-C-S", "TN-S"]

# Câu hỏi nguồn cấp bắt buộc (§9.1 bước 3, PR-04).
SUPPLY_PHASES_QUESTION = "supply.phases"
SUPPLY_EARTHING_QUESTION = "supply.earthing_system"
LOAD_QUESTION_PREFIX = "load."  # "load.<load_class_id>": số lượng thiết bị theo lớp phụ tải


class QuestionnaireTemplateInput(Contract):
    model_revision: str


class RoomGroup(Contract):
    group_id: str
    space_type: str
    space_ids: list[GlobalId]
    suggested_device_options: list[str]  # load_class_id


class Question(Contract):
    question_id: str
    scope: Literal["building", "room_group", "room"]
    text: str
    answer_type: Literal["boolean", "integer", "number", "choice", "multi_choice", "text"]
    options: list[str] = Field(default_factory=list)
    required: bool


class QuestionnaireTemplate(Contract):
    model_revision: str
    playbook_revision: Sha256
    current_revision: int  # revision bảng hỏi mới nhất (0 nếu chưa nộp) → expected_revision
    room_groups: list[RoomGroup]
    questions: list[Question]  # bắt buộc gồm "supply.phases", "supply.earthing_system"
    load_groups: list[dict[str, JsonValue]]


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
