"""``questionnaire_submit`` — system (docs/architecture.md §9.1, §9.4).

- Câu hỏi nguồn cấp ``supply.phases`` bắt buộc; thiếu → từ chối (``ValueError``).
- ``supply_profile_id`` chọn từ ``nguon_cap`` theo số pha (+ hệ nối đất nếu biết); không xác định
  được duy nhất → ``None`` kèm ``MissingData`` (không đoán).
- ``requirement_id`` tất định theo (phòng, lớp phụ tải) → ổn định qua các revision.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Issue, MissingData, Severity, ToolResult
from contracts.playbook import PlaybookSnapshot
from contracts.project import Space
from contracts.questionnaire import (
    LOAD_QUESTION_PREFIX,
    SUPPLY_EARTHING_QUESTION,
    SUPPLY_PHASES_QUESTION,
    Answer,
    LoadRequirement,
    QuestionnaireSubmitInput,
    QuestionnaireSubmitOutput,
    SupplyAnswer,
)
from database.errors import StoreConflict
from database.questionnaire_store import QuestionnaireStore
from tools.phase0.questionnaire_get_template import EARTHING_UNKNOWN, room_groups

log = logging.getLogger(__name__)

LOAD_VALUE_KEYS = {"count", "p_w", "power_factor", "dedicated_circuit", "hint"}


def requirement_id(space_id: str | None, load_class_id: str) -> str:
    """Định danh yêu cầu tất định theo nội dung (không UUID ngẫu nhiên)."""
    key = f"{space_id or 'building'}|{load_class_id}"
    return "REQ-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _supply(answers: dict[str, Answer], snapshot: PlaybookSnapshot) -> tuple[SupplyAnswer, list]:
    phases_answer = answers.get(SUPPLY_PHASES_QUESTION)
    if phases_answer is None:
        raise ValueError("Thiếu câu trả lời nguồn cấp (supply.phases): 1 pha hay 3 pha")
    if str(phases_answer.value) not in {"1", "3"}:
        raise ValueError("supply.phases phải là 1 hoặc 3")
    phases = int(str(phases_answer.value))
    earthing_answer = answers.get(SUPPLY_EARTHING_QUESTION)
    earthing = None if earthing_answer is None else str(earthing_answer.value)
    if earthing in (None, EARTHING_UNKNOWN, ""):
        earthing = None
    elif earthing not in {"TT", "TN-C-S", "TN-S"}:
        raise ValueError("supply.earthing_system phải là TT, TN-C-S, TN-S hoặc unknown")
    matches = [
        p
        for p in snapshot.supply_profiles
        if p.phases == phases and (earthing is None or p.earthing_system == earthing)
    ]
    unknowns = []
    profile_id = matches[0].supply_profile_id if len(matches) == 1 else None
    if profile_id is None:
        unknowns.append(
            MissingData(
                field=SUPPLY_EARTHING_QUESTION if earthing is None else "supply_profile_id",
                source="engineer" if earthing is None else "playbook",
                reason="Không xác định được duy nhất một nguồn cấp trong nguon_cap; "
                "kỹ sư cần trả lời hệ nối đất",
            )
        )
    return (
        SupplyAnswer(phases=phases, earthing_system=earthing, supply_profile_id=profile_id),  # type: ignore[arg-type]
        unknowns,
    )


def _load_value(value: JsonValue) -> dict[str, Any]:
    if isinstance(value, bool):
        raise ValueError("Câu trả lời số lượng phải là số nguyên")
    if isinstance(value, int):
        return {"count": value}
    if isinstance(value, dict) and set(value) <= LOAD_VALUE_KEYS and "count" in value:
        if isinstance(value["count"], bool) or not isinstance(value["count"], int):
            raise ValueError("count phải là số nguyên")
        return dict(value)
    raise ValueError(f"Câu trả lời lớp phụ tải không hợp lệ (cho phép {sorted(LOAD_VALUE_KEYS)})")


def build_load_context(
    data: QuestionnaireSubmitInput, spaces: list[Space], snapshot: PlaybookSnapshot
) -> tuple[dict[str, JsonValue], list[Issue]]:
    """Dựng ngữ cảnh tải (lưu trong ``questionnaire_revisions``) từ câu trả lời. Hàm thuần."""
    by_question: dict[str, Answer] = {}
    loads: list[Answer] = []
    for answer in data.answers:
        if answer.question_id.startswith(LOAD_QUESTION_PREFIX):
            loads.append(answer)
        elif answer.question_id in (SUPPLY_PHASES_QUESTION, SUPPLY_EARTHING_QUESTION):
            if answer.question_id in by_question:
                raise ValueError(f"Trả lời trùng: {answer.question_id}")
            by_question[answer.question_id] = answer
        else:
            raise ValueError(f"Câu hỏi không tồn tại: {answer.question_id}")
    supply, unknowns = _supply(by_question, snapshot)

    space_ids = {s.space_id for s in spaces}
    groups = {g.group_id: g.space_ids for g in room_groups(spaces, [])}
    classes = {c.load_class_id: c for c in snapshot.load_classes}
    issues: list[Issue] = []
    requirements: dict[str, LoadRequirement] = {}
    for answer in loads:
        load_class_id = answer.question_id[len(LOAD_QUESTION_PREFIX) :]
        load = classes.get(load_class_id)
        if load is None:
            raise ValueError(f"Lớp phụ tải không có trong playbook: {load_class_id}")
        value = _load_value(answer.value)
        if value["count"] < 0:
            raise ValueError("count phải ≥ 0")
        if value["count"] == 0:
            continue
        if answer.scope_id is None:
            targets: list[str | None] = [None]
        elif answer.scope_id in space_ids:
            targets = [answer.scope_id]
        elif answer.scope_id in groups:
            targets = list(groups[answer.scope_id])
        else:
            raise ValueError(f"scope_id không phải phòng/nhóm phòng của model: {answer.scope_id}")
        phases = load.phases
        if phases is None:
            issues.append(
                Issue(
                    code=ErrorCode.PLAYBOOK_MISSING_DATA,
                    severity=Severity.ERROR,
                    message=f"Lớp phụ tải {load_class_id} chưa có số pha trong playbook; bỏ qua.",
                    entity_type="load_class",
                    entity_id=load_class_id,
                )
            )
            continue
        for space_id in targets:
            rid = requirement_id(space_id, load_class_id)
            if rid in requirements:
                raise ValueError(f"Trả lời trùng cho {load_class_id} ở {space_id or 'công trình'}")
            p_w = value.get("p_w")
            requirement = LoadRequirement(
                requirement_id=rid,
                space_id=space_id,
                load_class_id=load_class_id,
                count=value["count"],
                p_w=p_w,
                power_factor=value.get("power_factor", load.power_factor),
                phases=phases,
                dedicated_circuit=value.get("dedicated_circuit"),
                hint=value.get("hint"),
            )
            requirements[rid] = requirement
            if p_w is None:
                unknowns.append(
                    MissingData(
                        entity_type="requirement",
                        entity_id=rid,
                        field="p_w",
                        source="questionnaire",
                        reason="Chưa khai báo công suất thiết bị; chỉ có khoảng tham khảo playbook",
                    )
                )
    ordered = [requirements[k] for k in sorted(requirements)]
    context: dict[str, JsonValue] = {
        "model_revision": data.model_revision,
        "playbook_revision": snapshot.playbook_revision,
        "supply": supply.model_dump(mode="json"),
        "requirements": [r.model_dump(mode="json") for r in ordered if r.space_id is not None],
        "unallocated": [r.model_dump(mode="json") for r in ordered if r.space_id is None],
        "unknowns": [u.model_dump(mode="json") for u in unknowns],
        "issues": [i.model_dump(mode="json") for i in issues],
    }
    return context, issues


def questionnaire_submit(
    project_id: str,
    data: QuestionnaireSubmitInput,
    *,
    spaces: list[Space],
    model_revision: str,
    snapshot: PlaybookSnapshot,
    store: QuestionnaireStore,
) -> ToolResult[QuestionnaireSubmitOutput]:
    """Nộp bảng hỏi: sai ``expected_revision`` → ``VERSION_CONFLICT``; sai model → ``STALE_SOURCE``."""
    if data.model_revision != model_revision:
        raise StoreConflict(
            ErrorCode.STALE_SOURCE,
            "model_revision không khớp IFC hiện tại của project",
            {"model_revision": model_revision},
        )
    context, issues = build_load_context(data, spaces, snapshot)
    saved = store.save(project_id, data.expected_revision, data.model_dump(mode="json"), context)
    stored = saved["context"]
    requirement_count = len(stored["requirements"]) + len(stored["unallocated"])
    supply = stored["supply"]
    return ToolResult[QuestionnaireSubmitOutput](
        status="ok",
        data=QuestionnaireSubmitOutput(
            revision=int(saved["questionnaire_revision"]),
            supply_profile_id=supply["supply_profile_id"],
            requirement_count=requirement_count,
            issues=issues,
        ),
        issues=issues,
        missing_data=[MissingData.model_validate(u) for u in stored["unknowns"]],
    )
