"""API bảng hỏi Phase 0 (docs/architecture.md §9.4), gọi tool ``tools/phase0/questionnaire_*``.

Đường dẫn giữ tiền tố ``/projects/{project_id}/questionnaire``. API stage đầy đủ thuộc F030.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException

from contracts.project import Space
from contracts.questionnaire import (
    CustomDeviceInput,
    DraftAnswersInput,
    ModelInventory,
    QuestionnaireSubmitInput,
    QuestionnaireSubmitOutput,
    QuestionnaireTemplateInput,
)
from database.playbook_store import PlaybookRepository
from database.questionnaire_store import QuestionnaireStore
from tools.phase0.questionnaire_create_custom_device import questionnaire_create_custom_device
from tools.phase0.questionnaire_drafts import draft_is_current, parse_draft, save_answers
from tools.phase0.questionnaire_get_load_context import questionnaire_get_load_context
from tools.phase0.questionnaire_get_template import questionnaire_get_template
from tools.phase0.questionnaire_submit import questionnaire_submit

# project_id → (phòng của IFC kiến trúc, model_revision) hoặc None nếu không có project.
ModelResolver = Callable[[str], tuple[list[Space], str] | None]
# project_id → kiểm kê phần tử IFC kiến trúc để điền sẵn phiếu khảo sát (§9.4); None nếu không đọc được.
InventoryResolver = Callable[[str], ModelInventory | None]


def create_questionnaire_router(
    store: QuestionnaireStore,
    resolve_model: ModelResolver,
    playbook: PlaybookRepository | None,
    on_submitted: Callable[[str, QuestionnaireSubmitOutput], None] | None = None,
    resolve_inventory: InventoryResolver | None = None,
) -> APIRouter:
    """``on_submitted(project_id, output)``: báo orchestrator sau khi nộp thành công (§9.1)."""
    router = APIRouter(prefix="/projects/{project_id}/questionnaire", tags=["questionnaire"])

    def model(project_id: str) -> tuple[list[Space], str]:
        found = resolve_model(project_id)
        if found is None:
            raise HTTPException(404, f"Unknown project_id: {project_id}")
        return found

    def snapshot(project_id: str):  # noqa: ANN202
        if playbook is None:
            raise HTTPException(503, "Playbook repository is not configured")
        return playbook.snapshot(project_id)

    def dump(result: Any) -> dict:
        return result.model_dump(mode="json")

    @router.get("/template")
    def get_template(project_id: str, model_revision: str | None = None) -> dict:
        spaces, current = model(project_id)
        inventory = resolve_inventory(project_id) if resolve_inventory is not None else None
        return dump(
            questionnaire_get_template(
                QuestionnaireTemplateInput(model_revision=model_revision or current),
                spaces=spaces,
                model_revision=current,
                snapshot=snapshot(project_id),
                current_revision=store.current_revision(project_id),
                inventory=inventory,
            )
        )

    @router.get("/draft")
    def get_draft(project_id: str, model_revision: str) -> dict:
        """Nháp host AI điền qua chat (M04). ``current=false``: nháp lưu trước lần nộp mới nhất hoặc
        trên IFC khác, Workbench bỏ qua. Chỉ đọc; kỹ sư nộp bằng ``POST /submit``."""
        draft = parse_draft(store.read_draft(project_id))
        if draft is None:
            return {"data": None, "current": False}
        current = draft_is_current(draft, store.current_revision(project_id), model_revision)
        return {"data": draft.model_dump(mode="json"), "current": current}

    @router.post("/draft")
    def save_draft(project_id: str, payload: DraftAnswersInput) -> dict:
        """M46: lưu câu kỹ sư vừa tick (trong chat hoặc trên phiếu) để tải lại trang không mất và agent
        biết đã trả lời gì. Không phải nộp."""
        spaces, current = model(project_id)
        if payload.model_revision != current:
            raise HTTPException(409, "Bản vẽ kiến trúc đã đổi, tải lại bảng hỏi")
        saved = save_answers(
            store,
            project_id,
            payload.answers,
            source="engineer",
            snapshot=snapshot(project_id),
            space_ids={s.space_id for s in spaces},
            current_revision=store.current_revision(project_id),
            model_revision=current,
        )
        return {
            "version": None if saved.row is None else int(saved.row["version"]),
            "saved": saved.saved,
            "removed": saved.removed,
            "issues": [i.model_dump(mode="json") for i in saved.rejected],
        }

    @router.post("/submit")
    def submit(project_id: str, payload: QuestionnaireSubmitInput) -> dict:
        spaces, current = model(project_id)
        result = questionnaire_submit(
            project_id,
            payload,
            spaces=spaces,
            model_revision=current,
            snapshot=snapshot(project_id),
            store=store,
        )
        if on_submitted is not None and result.data is not None:
            on_submitted(project_id, result.data)
        return dump(result)

    @router.post("/custom-devices")
    def create_custom(project_id: str, payload: CustomDeviceInput) -> dict:
        model(project_id)
        result = questionnaire_create_custom_device(
            project_id, payload, store=store, snapshot=snapshot(project_id)
        )
        return {**dump(result), "playbook_revision": snapshot(project_id).playbook_revision}

    @router.get("/load-context")
    def get_load_context(
        project_id: str, space_id: str | None = None, questionnaire_revision: int | None = None
    ) -> dict:
        model(project_id)
        return dump(
            questionnaire_get_load_context(
                project_id, space_id, questionnaire_revision, store=store
            )
        )

    return router
