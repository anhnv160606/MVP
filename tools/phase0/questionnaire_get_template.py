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
    SURVEY_STATUSES,
    ModelInventory,
    Question,
    QuestionnaireTemplate,
    QuestionnaireTemplateInput,
    QuestionOption,
    RoomGroup,
    RoomRow,
    SurveyItemView,
    SurveySection,
)
from database.errors import StoreConflict
from engines.questionnaire.prefill import compute_prefill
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


def survey_questions(snapshot: PlaybookSnapshot) -> list[Question]:
    """Câu hỏi phiếu khảo sát (§9.4) theo thứ tự playbook."""
    options: dict[str, list[QuestionOption]] = {}
    for option in sorted(snapshot.survey_options, key=lambda o: (o.question_id, o.order)):
        options.setdefault(option.question_id, []).append(
            QuestionOption(value=option.value, label=option.label, item_no=option.item_no)
        )
    return [
        Question(
            question_id=q.question_id,
            scope=q.scope,
            text=q.label,
            answer_type=q.answer_type,
            options=[o.value for o in options.get(q.question_id, [])],
            required=q.required,
            item_no=q.item_no,
            column=q.column,
            unit=q.unit,
            min_value=q.min_value,
            max_value=q.max_value,
            choices=options.get(q.question_id, []),
            show_if=q.show_if,
            order=q.order,
        )
        for q in sorted(snapshot.survey_questions, key=lambda q: (q.order, q.question_id))
    ]


def survey_sections(snapshot: PlaybookSnapshot) -> list[SurveySection]:
    """Phần I–VII, mỗi mục kèm câu cấp công trình, cột bảng kê và lựa chọn bảng kê thuộc mục."""
    questions = sorted(snapshot.survey_questions, key=lambda q: (q.order, q.question_id))
    room_questions = {q.question_id for q in questions if q.scope == "room"}
    sections: dict[tuple[int, str], list[SurveyItemView]] = {}
    for item in sorted(snapshot.survey_items, key=lambda i: (i.section_order, i.order)):
        mine = [q for q in questions if q.item_no == item.item_no]
        sections.setdefault((item.section_order, item.section), []).append(
            SurveyItemView(
                item_no=item.item_no,
                title=item.title,
                question=item.question,
                purpose=item.purpose,
                question_ids=[q.question_id for q in mine if q.scope != "room"],
                room_question_ids=[q.question_id for q in mine if q.scope == "room"],
                room_options=[
                    f"{o.question_id}:{o.value}"
                    for o in sorted(snapshot.survey_options, key=lambda o: (o.question_id, o.order))
                    if o.item_no == item.item_no and o.question_id in room_questions
                ],
            )
        )
    return [
        SurveySection(title=title, items=items) for (_, title), items in sorted(sections.items())
    ]


def room_rows(spaces: list[Space], inventory: ModelInventory | None) -> list[RoomRow]:
    """Dòng bảng kê theo phòng, sắp theo cao độ tầng rồi tên phòng."""
    storeys = {s.storey_id: s for s in inventory.storeys} if inventory else {}

    def key(space: Space) -> tuple[float, str, str]:
        storey = storeys.get(space.storey_id)
        return (storey.elevation_m if storey else 0.0, space.name, space.space_id)

    return [
        RoomRow(
            space_id=s.space_id,
            storey_id=s.storey_id,
            storey_name=storeys[s.storey_id].name if s.storey_id in storeys else None,
            name=s.name,
            long_name=s.long_name,
            area_m2=round(s.area_m2, 2) if s.area_m2 is not None else None,
        )
        for s in sorted(spaces, key=key)
    ]


def questionnaire_get_template(
    data: QuestionnaireTemplateInput,
    *,
    spaces: list[Space],
    model_revision: str,
    snapshot: PlaybookSnapshot,
    current_revision: int,
    inventory: ModelInventory | None = None,
) -> ToolResult[QuestionnaireTemplate]:
    """Mẫu bảng hỏi cho model đang ghim của project. Sai ``model_revision`` → ``STALE_SOURCE``.

    Snapshot có phiếu khảo sát → ``mode="survey"`` (câu hỏi theo phiếu, điền sẵn từ ``inventory``
    IFC nếu có); không có → bảng hỏi dạng cũ (``load.*``).
    """
    if data.model_revision != model_revision:
        raise StoreConflict(
            ErrorCode.STALE_SOURCE,
            "model_revision không khớp IFC hiện tại của project",
            {"model_revision": model_revision},
        )
    if snapshot.survey_questions:
        questions = survey_questions(snapshot)
        prefill = (
            compute_prefill(
                snapshot.prefill_rules,
                snapshot.survey_questions,
                snapshot.survey_options,
                spaces,
                inventory,
            )
            if inventory is not None
            else []
        )
        return ToolResult[QuestionnaireTemplate](
            status="ok",
            data=QuestionnaireTemplate(
                model_revision=model_revision,
                playbook_revision=snapshot.playbook_revision,
                current_revision=current_revision,
                room_groups=room_groups(spaces, []),
                questions=questions,
                load_groups=load_groups(snapshot),
                mode="survey",
                sections=survey_sections(snapshot),
                header_question_ids=[q.question_id for q in questions if q.scope == "header"],
                room_question_ids=[q.question_id for q in questions if q.scope == "room"],
                rooms=room_rows(spaces, inventory),
                prefill=prefill,
                statuses=list(SURVEY_STATUSES),
            ),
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
