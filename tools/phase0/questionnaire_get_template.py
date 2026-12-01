"""``questionnaire_get_template`` — system (docs/architecture.md §9.4).

Câu hỏi sinh từ snapshot playbook đã ghim (lớp phụ tải ``lop_phu_tai`` + thiết bị ``CUSTOM-*``) và
phòng của model IFC. Không đọc Excel, không có danh mục thiết bị trong code.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from pydantic import JsonValue

from contracts.common import ErrorCode, ToolResult
from contracts.playbook import PlaybookSnapshot
from contracts.project import Space
from contracts.questionnaire import (
    LOAD_QUESTION_PREFIX,
    SUPPLY_EARTHING_QUESTION,
    SUPPLY_PHASES_QUESTION,
    Question,
    QuestionnaireTemplate,
    QuestionnaireTemplateInput,
    RoomGroup,
)
from database.errors import StoreConflict
from ifc_engine.reader import space_type_label

EARTHING_UNKNOWN = "unknown"


def space_label(space: Space) -> str:
    """Nhãn nhóm phòng: ``space_type`` từ playbook, nếu không có thì tên phòng IFC chuẩn hóa
    (bỏ số thứ tự đầu, ví dụ '1 - Living room' → 'living_room')."""
    if space.space_type:
        return space.space_type
    text = re.sub(r"^\s*\d+\s*[-.:]\s*", "", space.long_name or space.name)
    return space_type_label(text) or "khong_ten"


def room_groups(spaces: Iterable[Space], options: list[str]) -> list[RoomGroup]:
    grouped: dict[str, list[str]] = {}
    for space in spaces:
        grouped.setdefault(space_label(space), []).append(space.space_id)
    return [
        RoomGroup(
            group_id=f"group:{label}",
            space_type=label,
            space_ids=sorted(ids),
            suggested_device_options=options,
        )
        for label, ids in sorted(grouped.items())
    ]


def load_question_id(load_class_id: str) -> str:
    return LOAD_QUESTION_PREFIX + load_class_id


def build_questions(snapshot: PlaybookSnapshot) -> list[Question]:
    questions = [
        Question(
            question_id=SUPPLY_PHASES_QUESTION,
            scope="building",
            text="Nguồn cấp điện của công trình là 1 pha hay 3 pha?",
            answer_type="choice",
            options=["1", "3"],
            required=True,
        ),
        Question(
            question_id=SUPPLY_EARTHING_QUESTION,
            scope="building",
            text="Hệ thống nối đất (nếu biết)?",
            answer_type="choice",
            options=sorted({p.earthing_system for p in snapshot.supply_profiles})
            + [EARTHING_UNKNOWN],
            required=False,
        ),
    ]
    for load in snapshot.load_classes:
        questions.append(
            Question(
                question_id=load_question_id(load.load_class_id),
                scope="room",
                text=f"Số lượng '{load.name}' ({load.load_group}) cần cấp điện",
                answer_type="integer",
                required=False,
            )
        )
    return questions


def load_groups(snapshot: PlaybookSnapshot) -> list[dict[str, JsonValue]]:
    """Nhóm phụ tải của playbook (dùng khi khai báo thiết bị tùy chỉnh theo nhóm)."""
    groups: dict[str, list] = {}
    for load in snapshot.load_classes:
        if load.source != "user_declared":
            groups.setdefault(load.load_group, []).append(load)
    result: list[dict[str, JsonValue]] = []
    for name, members in sorted(groups.items()):
        lows = [m.p_min_w for m in members if m.p_min_w is not None]
        highs = [m.p_max_w for m in members if m.p_max_w is not None]
        result.append(
            {
                "group_name": name,
                "load_class_ids": [m.load_class_id for m in members],
                "p_min_w": min(lows) if len(lows) == len(members) else None,
                "p_max_w": max(highs) if len(highs) == len(members) else None,
            }
        )
    return result


def questionnaire_get_template(
    data: QuestionnaireTemplateInput,
    *,
    spaces: list[Space],
    model_revision: str,
    snapshot: PlaybookSnapshot,
    current_revision: int,
) -> ToolResult[QuestionnaireTemplate]:
    """Mẫu bảng hỏi cho model đang ghim của project. Sai ``model_revision`` → ``STALE_SOURCE``."""
    if data.model_revision != model_revision:
        raise StoreConflict(
            ErrorCode.STALE_SOURCE,
            "model_revision không khớp IFC hiện tại của project",
            {"model_revision": model_revision},
        )
    options = [load.load_class_id for load in snapshot.load_classes]
    return ToolResult[QuestionnaireTemplate](
        status="ok",
        data=QuestionnaireTemplate(
            model_revision=model_revision,
            playbook_revision=snapshot.playbook_revision,
            current_revision=current_revision,
            room_groups=room_groups(spaces, options),
            questions=build_questions(snapshot),
            load_groups=load_groups(snapshot),
        ),
    )
