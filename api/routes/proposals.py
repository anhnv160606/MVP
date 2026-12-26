"""Change proposals của Agent (docs/architecture.md §5.5, §15): kỹ sư xem, chấp nhận, từ chối.

Chấp nhận/từ chối là hành động của kỹ sư, không bao giờ là tool của Agent. Proposal đã quyết định
không đổi trạng thái lại → ``409 INVALID_TRANSITION``.
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

ProposalStatus = Literal["pending", "accepted", "rejected"]


def create_proposal_router():
    router = APIRouter(prefix="/projects/{project_id}/proposals", tags=["proposals"])

    @router.get("")
    def list_proposals(
        project_id: str, request: Request, status: ProposalStatus | None = Query(None)
    ):
        request.app.state.projects.get_state(project_id)  # 404 nếu project không tồn tại
        proposals = request.app.state.orchestrator.proposals
        return {"items": proposals.list(project_id, status=status)}

    @router.post("/{proposal_id}/accept")
    async def accept(project_id: str, proposal_id: UUID, request: Request):
        """Ghi nhận đồng ý và gắn ``suggested_actions`` làm feedback lượt chạy kế tiếp; không tự sửa gì."""
        orchestrator = request.app.state.orchestrator
        state = await orchestrator.accept_proposal(project_id, str(proposal_id))
        return {
            "state": state,
            "proposal": orchestrator.proposals.get(project_id, str(proposal_id)),
        }

    @router.post("/{proposal_id}/reject")
    async def reject(project_id: str, proposal_id: UUID, request: Request):
        proposal = await request.app.state.orchestrator.reject_proposal(
            project_id, str(proposal_id)
        )
        return {"proposal": proposal}

    return router
