"""Bảng hỏi qua chat (M04, docs/mcp-architecture.md §3, §5): host AI hỏi, điền nháp; kỹ sư nộp.

- ``host_view()``: chỗ host cần hỏi = câu phiếu đang hiện **chưa** được điền sẵn từ IFC
  (``Prefill.source == "ifc"``), theo trang. Gợi ý suy ra (``inferred``) vẫn hiện, kèm giá trị gợi ý để
  host hỏi kỹ sư xác nhận. Câu đã có trong nháp/bản đã nộp bị bỏ, trừ khi ``include_answered``.
- ``check_answer()``: kiểm từng câu trả lời bằng đúng ``normalize_answer()`` của đường nộp
  (``engines/questionnaire/survey.py``) → câu sai bị từ chối riêng, câu đúng vẫn được lưu.
- ``save_answers()``: kiểm rồi lưu, dùng chung cho AI (``source="agent"``) và kỹ sư tick (``"engineer"``, M46).
- ``merge_answers()``: ghép câu trả lời mới vào nháp theo ``(question_id, scope_id)``; ``value=None`` xóa.

Không có hàm nộp: chỉ Workbench (``POST /questionnaire/submit``) tạo ``questionnaire_revisions``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Issue, Page, Severity
from contracts.playbook import PlaybookSnapshot, SurveyQuestion
from contracts.questionnaire import (
    NOTE_QUESTION_PREFIX,
    STATUS_QUESTION_PREFIX,
    Answer,
    DraftAnswer,
    DraftSource,
    HostQuestion,
    HostQuestionEntry,
    QuestionnaireDraft,
    QuestionnaireHostView,
    QuestionnaireTemplate,
    QuestionOption,
)
from database.errors import VersionConflict
from database.questionnaire_store import QuestionnaireStore
from engines.questionnaire.survey import AnswerKey, normalize_answer, visible

MAX_PAGE = 200
MAX_NOTE = 300  # ghi chú gợi ý gửi host (cắt ngắn)


def parse_draft(row: dict[str, Any] | None) -> QuestionnaireDraft | None:
    """Dòng ``questionnaire_drafts`` → contract (bỏ cột ngoài contract)."""
    if row is None:
        return None
    return QuestionnaireDraft.model_validate(
        {k: v for k, v in row.items() if k in QuestionnaireDraft.model_fields}
    )


def draft_is_current(
    draft: QuestionnaireDraft | None, current_revision: int, model_revision: str
) -> bool:
    """Nháp còn dùng được: lưu sau lần nộp mới nhất và trên đúng IFC hiện tại."""
    return (
        draft is not None
        and draft.base_revision == current_revision
        and draft.model_revision == model_revision
    )


def answer_map(answers: Iterable[Any]) -> dict[AnswerKey, JsonValue]:
    """``{(question_id, scope_id): value}`` từ ``DraftAnswer``/dict ``{question_id, scope_id, value}``."""
    result: dict[AnswerKey, JsonValue] = {}
    for answer in answers:
        row = answer if isinstance(answer, dict) else answer.model_dump(mode="json")
        result[(row["question_id"], row.get("scope_id"))] = row["value"]
    return result


def _room_label(template: QuestionnaireTemplate) -> dict[str, str]:
    return {
        r.space_id: " · ".join(p for p in (r.storey_name, r.long_name or r.name) if p)
        for r in template.rooms
    }


def _item_titles(template: QuestionnaireTemplate) -> dict[str, str]:
    return {item.item_no: item.title for s in template.sections for item in s.items}


def host_view(
    template: QuestionnaireTemplate,
    snapshot: PlaybookSnapshot,
    *,
    draft: dict[AnswerKey, JsonValue],
    submitted: dict[AnswerKey, JsonValue],
    draft_version: int | None,
    offset: int = 0,
    limit: int = 50,
    include_answered: bool = False,
) -> tuple[QuestionnaireHostView, Page]:
    """Trang các chỗ cần hỏi. Thứ tự: đầu phiếu, câu cấp công trình, rồi từng phòng (theo bảng kê)."""
    if offset < 0 or not 1 <= limit <= MAX_PAGE:
        raise ValueError(f"offset ≥ 0; limit 1..{MAX_PAGE}")
    survey = {q.question_id: q for q in snapshot.survey_questions}
    prefill = {(p.question_id, p.scope_id): p for p in template.prefill}
    # Giá trị đã biết để xét show_if: điền sẵn < bản đã nộp < nháp (giống thứ tự Workbench nạp).
    known: dict[AnswerKey, JsonValue] = {key: p.value for key, p in prefill.items()}
    known.update(submitted)
    known.update(draft)
    rooms = _room_label(template)
    ordered = sorted(template.questions, key=lambda q: (q.order, q.question_id))
    scopes: list[tuple[Any, str | None]] = [
        (q, None) for q in ordered if q.scope in ("header", "building")
    ]
    scopes += [(q, room.space_id) for room in template.rooms for q in ordered if q.scope == "room"]

    counts = {"visible": 0, "prefilled_from_ifc": 0, "suggested": 0, "answered": 0, "pending": 0}
    entries: list[HostQuestionEntry] = []
    for question, scope_id in scopes:
        source = survey.get(question.question_id)
        if source is None or not visible(source, known, scope_id):
            continue
        counts["visible"] += 1
        key = (question.question_id, scope_id)
        found = prefill.get(key)
        if found is not None and found.source == "ifc":
            counts["prefilled_from_ifc"] += 1
            continue
        answered_from = "draft" if key in draft else "submitted" if key in submitted else None
        if answered_from is not None:
            counts["answered"] += 1
            if not include_answered:
                continue
        else:
            counts["pending"] += 1
        entry = HostQuestionEntry(
            question_id=question.question_id,
            scope_id=scope_id,
            room=rooms.get(scope_id) if scope_id else None,
            required=question.required,
        )
        if found is not None:  # gợi ý suy ra từ IFC: kỹ sư phải xác nhận
            counts["suggested"] += 1
            entry.suggested_value = found.value
            note = "; ".join(found.notes)
            entry.suggestion_note = note[:MAX_NOTE] or None
        if answered_from is not None:
            entry.answered_value = (draft if answered_from == "draft" else submitted)[key]
            entry.answered_from = answered_from  # type: ignore[assignment]
        entries.append(entry)

    page = entries[offset : offset + limit]
    titles = _item_titles(template)
    by_id = {q.question_id: q for q in template.questions}
    questions = [
        HostQuestion(
            question_id=q.question_id,
            scope=q.scope,
            text=q.text,
            answer_type=q.answer_type,
            item_no=q.item_no,
            item_title=titles.get(q.item_no) if q.item_no else None,
            unit=q.unit,
            min_value=q.min_value,
            max_value=q.max_value,
            choices=[QuestionOption(value=c.value, label=c.label) for c in q.choices],
        )
        for q in (by_id[qid] for qid in dict.fromkeys(e.question_id for e in page))
    ]
    view = QuestionnaireHostView(
        model_revision=template.model_revision,
        current_revision=template.current_revision,
        draft_version=draft_version,
        counts=counts,
        questions=questions,
        entries=page,
    )
    return view, Page(
        offset=offset,
        limit=limit,
        total=len(entries),
        next_offset=offset + limit if offset + limit < len(entries) else None,
    )


def check_answer(answer: Answer, snapshot: PlaybookSnapshot, space_ids: set[str]) -> JsonValue:
    """Giá trị chuẩn hóa của một câu trả lời (``None`` = xóa khỏi nháp). Sai → ``ValueError``."""
    qid = answer.question_id
    if qid.startswith((STATUS_QUESTION_PREFIX, NOTE_QUESTION_PREFIX)):
        raise ValueError(
            f"{qid}: trạng thái và ghi chú của mục do kỹ sư chốt trên Workbench, không lưu qua chat"
        )
    question: SurveyQuestion | None = next(
        (q for q in snapshot.survey_questions if q.question_id == qid), None
    )
    if question is None:
        raise ValueError(f"Câu hỏi không tồn tại: {qid}. Chỉ dùng question_id từ template")
    if question.scope == "room":
        if answer.scope_id not in space_ids:
            raise ValueError(f"{qid}: scope_id phải là space_id một phòng của model")
    elif answer.scope_id is not None:
        raise ValueError(f"{qid} là câu cấp công trình (scope_id = null)")
    if answer.value is None:
        return None
    options = [o for o in snapshot.survey_options if o.question_id == qid]
    return normalize_answer(question, options, answer.value, space_ids)


def merge_answers(
    existing: list[DraftAnswer],
    accepted: list[tuple[Answer, JsonValue]],
    source: DraftSource = "agent",
) -> tuple[list[dict[str, Any]], int, int]:
    """Ghép vào nháp theo ``(question_id, scope_id)``; trả (answers, số ghi, số xóa)."""
    rows: dict[AnswerKey, dict[str, Any]] = {
        (a.question_id, a.scope_id): a.model_dump(mode="json") for a in existing
    }
    stamp = datetime.now(UTC).isoformat()
    saved = removed = 0
    for answer, value in accepted:
        key = (answer.question_id, answer.scope_id)
        if value is None:
            removed += int(rows.pop(key, None) is not None)
            continue
        rows[key] = DraftAnswer(
            question_id=answer.question_id,
            scope_id=answer.scope_id,
            value=value,
            source=source,
            updated_at=stamp,
        ).model_dump(mode="json")
        saved += 1
    ordered = [rows[k] for k in sorted(rows, key=lambda k: (k[0], k[1] or ""))]
    return ordered, saved, removed


@dataclass(frozen=True)
class DraftSave:
    row: dict[str, Any] | None  # ``None``: không câu nào hợp lệ, không ghi gì
    saved: int
    removed: int
    rejected: list[Issue]


def save_answers(
    store: QuestionnaireStore,
    project_id: str,
    answers: list[Answer],
    *,
    source: DraftSource,
    snapshot: PlaybookSnapshot,
    space_ids: set[str],
    current_revision: int,
    model_revision: str,
) -> DraftSave:
    """Kiểm từng câu, ghép vào nháp còn hiện hành rồi lưu. Câu sai bị từ chối riêng, câu đúng vẫn lưu."""
    accepted: list[tuple[Answer, JsonValue]] = []
    rejected: list[Issue] = []
    seen: set[AnswerKey] = set()
    for answer in answers:
        key = (answer.question_id, answer.scope_id)
        try:
            if key in seen:
                raise ValueError(f"{answer.question_id}: trả lời trùng trong cùng lần gọi")
            seen.add(key)
            accepted.append((answer, check_answer(answer, snapshot, space_ids)))
        except ValueError as error:
            rejected.append(
                Issue(
                    code=ErrorCode.INVALID_TOOL_CALL,
                    severity=Severity.ERROR,
                    message=str(error),
                    entity_type="question",
                    entity_id=answer.question_id,
                    data={"scope_id": answer.scope_id},
                )
            )
    if not accepted:
        return DraftSave(None, 0, 0, rejected)
    for attempt in range(2):
        draft = parse_draft(store.read_draft(project_id))
        existing = (
            draft.answers
            if draft is not None and draft_is_current(draft, current_revision, model_revision)
            else []
        )
        merged, saved, removed = merge_answers(existing, accepted, source)
        try:
            row = store.save_draft(
                project_id,
                expected_version=draft.version if draft is not None else 0,
                base_revision=current_revision,
                model_revision=model_revision,
                answers=merged,
            )
        except VersionConflict:  # một lần ghi khác vừa xen vào: đọc lại rồi ghép
            if attempt:
                raise
            continue
        return DraftSave(row, saved, removed, rejected)
    raise AssertionError("unreachable")  # pragma: no cover
