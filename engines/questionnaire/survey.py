"""Phiếu khảo sát: kiểm tra câu trả lời và ánh xạ thành yêu cầu tải (docs/architecture.md §9.4).

Hàm thuần (contracts + thư viện chuẩn). Công suất, số pha, lớp phụ tải đều lấy từ lựa chọn/câu hỏi
của playbook (``lua_chon_khao_sat``, ``cau_hoi_khao_sat``, ``lop_phu_tai``).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import JsonValue

from contracts.common import ErrorCode, Issue, MissingData, Severity
from contracts.playbook import LoadClass, SurveyItem, SurveyOption, SurveyQuestion
from contracts.questionnaire import SURVEY_STATUSES, LoadRequirement

STATUS_DONE, STATUS_UNKNOWN, STATUS_NOT_APPLICABLE = SURVEY_STATUSES
MAX_TEXT = 500
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Hệ số đổi đơn vị công suất của câu số nguyên ghi đè (đơn vị hiển thị → W).
_POWER_UNITS = {"W": 1.0, "kW": 1000.0}

AnswerKey = tuple[str, str | None]  # (question_id, scope_id)


def requirement_id(space_id: str | None, load_class_id: str) -> str:
    """Định danh yêu cầu tất định theo nội dung (không UUID ngẫu nhiên)."""
    key = f"{space_id or 'building'}|{load_class_id}"
    return "REQ-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_range(question: SurveyQuestion, value: int, what: str) -> None:
    low = question.min_value if question.min_value is not None else 0
    if value < low:
        raise ValueError(f"{what} phải ≥ {low}")
    if question.max_value is not None and value > question.max_value:
        raise ValueError(f"{what} phải ≤ {question.max_value}")


def normalize_answer(
    question: SurveyQuestion,
    options: Sequence[SurveyOption],
    value: JsonValue,
    space_ids: set[str],
) -> JsonValue:
    """Kiểm tra kiểu/giá trị theo câu hỏi; trả giá trị chuẩn hóa. Sai → ``ValueError``."""
    qid = question.question_id
    valid = [o.value for o in sorted(options, key=lambda o: o.order)]
    kind = question.answer_type
    if kind == "choice":
        text = str(value) if _is_int(value) or isinstance(value, str) else None
        if text not in valid:
            raise ValueError(f"{qid}: lựa chọn không hợp lệ (cho phép {valid})")
        return text
    if kind == "multi_choice":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(f"{qid}: cần danh sách lựa chọn")
        if len(set(value)) != len(value) or not set(value) <= set(valid):
            raise ValueError(f"{qid}: lựa chọn không hợp lệ hoặc trùng (cho phép {valid})")
        return [v for v in valid if v in value]
    if kind == "integer":
        if not _is_int(value):
            raise ValueError(f"{qid}: cần số nguyên")
        _check_range(question, value, qid)  # type: ignore[arg-type]
        return value
    if kind == "count_by_option":
        if not isinstance(value, dict):
            raise ValueError(f"{qid}: cần {{lựa chọn: số nguyên}}")
        counts: dict[str, JsonValue] = {}
        for key in valid:
            if key in value:
                n = value[key]
                if not _is_int(n):
                    raise ValueError(f"{qid}.{key}: cần số nguyên")
                _check_range(question, n, f"{qid}.{key}")  # type: ignore[arg-type]
                if n:
                    counts[key] = n
        unknown = set(value) - set(valid)
        if unknown:
            raise ValueError(f"{qid}: lựa chọn không hợp lệ {sorted(unknown)}")
        return counts
    if kind in ("text", "date"):
        if not isinstance(value, str) or len(value) > MAX_TEXT:
            raise ValueError(f"{qid}: cần chuỗi ≤ {MAX_TEXT} ký tự")
        if kind == "date" and value and not _DATE.match(value):
            raise ValueError(f"{qid}: ngày dạng YYYY-MM-DD")
        return value.strip()
    if kind == "space":
        if value not in space_ids:
            raise ValueError(f"{qid}: không phải phòng của model")
        return value
    raise ValueError(f"{qid}: kiểu trả lời không hỗ trợ {kind}")


def visible(
    question: SurveyQuestion, answers: Mapping[AnswerKey, JsonValue], scope_id: str | None
) -> bool:
    """Điều kiện ``show_if`` xét câu trả lời cùng phạm vi (cùng phòng hoặc cấp công trình)."""
    cond = question.show_if
    if cond is None:
        return True
    other = answers.get((cond.question_id, scope_id))
    if other is None and scope_id is not None:
        other = answers.get((cond.question_id, None))
    if cond.greater_than is not None:
        return _is_int(other) and other > cond.greater_than  # type: ignore[operator]
    values = other if isinstance(other, list) else [other]
    return any(v in cond.any_of for v in values)


@dataclass
class SurveyLoads:
    requirements: list[LoadRequirement] = field(default_factory=list)
    unknowns: list[MissingData] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


@dataclass
class _Override:
    p_w: float | None = None
    phases: int | None = None
    source: str = ""


def _overrides(
    questions: Mapping[str, SurveyQuestion],
    options: Mapping[tuple[str, str], SurveyOption],
    answers: Mapping[AnswerKey, JsonValue],
    disabled: set[str],
) -> dict[str, _Override]:
    result: dict[str, _Override] = {}
    for (qid, scope_id), value in answers.items():
        question = questions.get(qid)
        if question is None or not question.overrides or question.item_no in disabled:
            continue
        item = result.setdefault(question.overrides, _Override())
        item.source = qid
        if question.answer_type == "integer" and question.unit in _POWER_UNITS:
            item.p_w = float(value) * _POWER_UNITS[question.unit]  # type: ignore[arg-type]
        elif question.answer_type == "choice":
            option = options.get((qid, str(value)))
            if option is not None:
                item.p_w = option.p_w if option.p_w is not None else item.p_w
                item.phases = option.phases if option.phases is not None else item.phases
    return result


def survey_loads(
    *,
    items: Sequence[SurveyItem],
    questions: Sequence[SurveyQuestion],
    options: Sequence[SurveyOption],
    load_classes: Mapping[str, LoadClass],
    answers: Mapping[AnswerKey, JsonValue],
    statuses: Mapping[str, str],
) -> SurveyLoads:
    """Yêu cầu tải từ câu trả lời đã chuẩn hóa.

    - Câu số lượng có ``load_class_id`` (ví dụ số điều hòa/phòng): ``count`` = số trả lời, công suất
      theo lựa chọn của câu ``power_from`` cùng phòng.
    - Lựa chọn có ``load_class_id`` (bình nóng lạnh, thiết bị khác theo phòng): 1 hoặc số đếm.
    - Câu ``overrides`` ghi đè công suất/số pha của lựa chọn đích; đích chưa có ở phòng nào mà có
      công suất → yêu cầu cấp công trình (``unallocated``).
    - Mục "Không áp dụng" → bỏ mọi yêu cầu của mục. Mục chưa chốt → ``MissingData``.
    """
    out = SurveyLoads()
    q_by_id = {q.question_id: q for q in questions}
    o_by_key = {(o.question_id, o.value): o for o in options}
    disabled = {no for no, status in statuses.items() if status == STATUS_NOT_APPLICABLE}
    overrides = _overrides(q_by_id, o_by_key, answers, disabled)
    produced: set[str] = set()
    reqs: dict[str, LoadRequirement] = {}

    def emit(
        space_id: str | None,
        load_class_id: str,
        tag: str,
        count: int,
        p_w: float | None,
        hint: str,
        target: str | None,
    ) -> None:
        load = load_classes.get(load_class_id)
        if load is None or load.phases is None:
            out.issues.append(
                Issue(
                    code=ErrorCode.PLAYBOOK_MISSING_DATA,
                    severity=Severity.ERROR,
                    message=f"Lớp phụ tải {load_class_id} không có hoặc thiếu số pha; bỏ qua ({hint}).",
                    entity_type="load_class",
                    entity_id=load_class_id,
                )
            )
            return
        phases = load.phases
        if target is not None and target in overrides:
            produced.add(target)
            override = overrides[target]
            p_w = override.p_w if override.p_w is not None else p_w
            phases = override.phases if override.phases in (1, 3) else phases  # type: ignore[assignment]
            hint = f"{hint} (theo {override.source})"
        rid = requirement_id(space_id, f"{load_class_id}#{tag}")
        reqs[rid] = LoadRequirement(
            requirement_id=rid,
            space_id=space_id,
            load_class_id=load_class_id,
            count=count,
            p_w=p_w,
            power_factor=load.power_factor,
            phases=phases,
            dedicated_circuit=None,
            hint=hint,
            source_ref=tag,
        )
        if p_w is None:
            out.unknowns.append(
                MissingData(
                    entity_type="requirement",
                    entity_id=rid,
                    field="p_w",
                    source="questionnaire",
                    reason=f"Chưa chọn công suất cho '{hint}'",
                )
            )

    for (qid, scope_id), value in sorted(
        answers.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")
    ):
        question = q_by_id.get(qid)
        if question is None or question.item_no in disabled:
            continue
        kind = question.answer_type
        if kind == "integer" and question.load_class_id and _is_int(value) and value:
            p_w = None
            if question.power_from:
                chosen = answers.get((question.power_from, scope_id))
                option = o_by_key.get((question.power_from, str(chosen)))
                p_w = option.p_w if option is not None else None
                if option is not None:
                    hint = f"{question.label}: {option.label}"
                else:
                    hint = question.label
            else:
                hint = question.label
            emit(scope_id, question.load_class_id, qid, value, p_w, hint, None)  # type: ignore[arg-type]
        elif kind == "choice":
            option = o_by_key.get((qid, str(value)))
            if option is not None and option.load_class_id and option.item_no not in disabled:
                emit(
                    scope_id,
                    option.load_class_id,
                    f"{qid}:{option.value}",
                    1,
                    option.p_w,
                    f"{question.label}: {option.label}",
                    f"{qid}:{option.value}",
                )
        elif kind == "count_by_option" and isinstance(value, dict):
            for key, n in value.items():
                option = o_by_key.get((qid, key))
                if (
                    option is None
                    or not option.load_class_id
                    or option.item_no in disabled
                    or not _is_int(n)
                    or not n
                ):
                    continue
                emit(
                    scope_id,
                    option.load_class_id,
                    f"{qid}:{key}",
                    n,  # type: ignore[arg-type]
                    option.p_w,
                    option.label,
                    f"{qid}:{key}",
                )

    for target, override in sorted(overrides.items()):
        if target in produced or override.p_w is None:
            continue
        qid, _, key = target.partition(":")
        option = o_by_key.get((qid, key))
        if option is None or not option.load_class_id or option.item_no in disabled:
            continue
        emit(None, option.load_class_id, target, 1, option.p_w, option.label, target)

    for item in sorted(items, key=lambda i: i.order):
        status = statuses.get(item.item_no, STATUS_UNKNOWN)
        if status == STATUS_UNKNOWN:
            out.unknowns.append(
                MissingData(
                    entity_type="survey_item",
                    entity_id=item.item_no,
                    field="status",
                    source="engineer",
                    reason=f"Mục {item.item_no} {item.title}: chưa rõ, cần hỏi lại chủ đầu tư / KTS",
                )
            )
    out.requirements = [reqs[k] for k in sorted(reqs)]
    return out


def survey_summary(items: Sequence[SurveyItem], statuses: Mapping[str, str]) -> dict[str, int]:
    """Tổng hợp tiến độ khảo sát (khối cuối phiếu)."""
    values = [statuses.get(i.item_no, STATUS_UNKNOWN) for i in items]
    return {
        "total": len(values),
        "done": values.count(STATUS_DONE),
        "unknown": values.count(STATUS_UNKNOWN),
        "not_applicable": values.count(STATUS_NOT_APPLICABLE),
    }
