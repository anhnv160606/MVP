"""Duyệt cuối (docs/agent-flow.md §3.4): chỉ kỹ sư bấm trên Workbench, không bao giờ là tool của agent."""

from __future__ import annotations

from fastapi import APIRouter, Request

from contracts.approval import FinalizeInput


def create_approval_router() -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}", tags=["approval"])

    @router.post("/finalize")
    async def finalize(project_id: str, payload: FinalizeInput, request: Request):
        """Chốt bộ bốn version đang nhìn thấy rồi ghi IFC. Người duyệt lấy từ
        ``settings.local_reviewer_id``, không do client gửi."""
        request.app.state.projects.get_state(project_id)
        reviewer = str(request.app.state.settings.local_reviewer_id)
        return await request.app.state.orchestrator.finalize(project_id, payload, reviewer)

    return router
