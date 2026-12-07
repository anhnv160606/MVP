"""``questionnaire_get_load_context`` — agent + system (docs/architecture.md §9.4)."""

from __future__ import annotations

from contracts.common import MissingData, ToolResult
from contracts.questionnaire import LoadContext, LoadRequirement, SupplyAnswer
from database.questionnaire_store import QuestionnaireStore


def questionnaire_get_load_context(
    project_id: str,
    space_id: str | None = None,
    questionnaire_revision: int | None = None,
    *,
    store: QuestionnaireStore,
) -> ToolResult[LoadContext]:
    """Yêu cầu tải đã nộp (revision chỉ định hoặc mới nhất), lọc theo phòng nếu có ``space_id``."""
    snapshot = store.read(project_id, questionnaire_revision)
    if snapshot is None:
        return ToolResult[LoadContext](
            status="blocked",
            data=LoadContext(
                status="missing",
                questionnaire_revision=0,
                model_revision="",
                supply=SupplyAnswer(phases=None, earthing_system=None, supply_profile_id=None),
                requirements=[],
                unknowns=[],
                unallocated=[],
            ),
            missing_data=[
                MissingData(
                    field="questionnaire",
                    source="engineer",
                    reason="Kỹ sư chưa nộp bảng hỏi",
                )
            ],
        )
    context = snapshot["context"]
    requirements = [LoadRequirement.model_validate(r) for r in context["requirements"]]
    unknowns = [MissingData.model_validate(u) for u in context["unknowns"]]
    if space_id is not None:
        requirements = [r for r in requirements if r.space_id == space_id]
        ids = {r.requirement_id for r in requirements}
        unknowns = [u for u in unknowns if u.entity_id is None or u.entity_id in ids]
    data = LoadContext(
        status="partial" if unknowns else "ok",
        questionnaire_revision=int(snapshot["questionnaire_revision"]),
        model_revision=context["model_revision"],
        playbook_revision=context.get("playbook_revision"),
        supply=SupplyAnswer.model_validate(context["supply"]),
        requirements=requirements,
        unknowns=unknowns,
        unallocated=[LoadRequirement.model_validate(r) for r in context["unallocated"]],
        survey=context.get("survey"),
    )
    return ToolResult[LoadContext](
        status="partial" if unknowns else "ok", data=data, missing_data=unknowns
    )
