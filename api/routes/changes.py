"""Danh sách thay đổi, cập nhật và hoàn tác theo đợt (docs/agent-flow.md §4.3, §5.2)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Request


def create_change_router() -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}", tags=["changes"])

    @router.get("/changes")
    def changes(project_id: str, request: Request, limit: int = Query(20, ge=1, le=200)):
        """Các đợt thay đổi gần nhất trước, kèm giá trị trước/sau và nguyên nhân."""
        request.app.state.projects.get_state(project_id)
        found = request.app.state.orchestrator.changes.list(project_id, limit)
        return {"items": [c.model_dump(mode="json") for c in found]}

    @router.post("/recompute")
    async def recompute(project_id: str, request: Request):
        """Nút "Cập nhật": tính lại mọi stage đang "cần cập nhật", chỉ phần bị ảnh hưởng."""
        request.app.state.projects.get_state(project_id)
        return await request.app.state.orchestrator.recompute(project_id)

    @router.post("/changes/{change_set_id}/undo")
    async def undo(project_id: str, change_set_id: UUID, request: Request):
        """Hoàn tác một đợt sửa của kỹ sư hoặc agent; tạo version mới, không sửa lịch sử."""
        orchestrator = request.app.state.orchestrator
        result = await orchestrator.undo_changes(project_id, str(change_set_id))
        return {**result.model_dump(mode="json"), "state": orchestrator.state_view(project_id)}

    return router
