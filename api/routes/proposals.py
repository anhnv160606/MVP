"""Đề xuất có thao tác (docs/agent-flow.md §5.4, M42): kỹ sư xem, đồng ý, giữ nguyên, chọn vị trí khác.

Mọi quyết định là hành động của kỹ sư, không bao giờ là tool của Agent.
"""

from uuid import UUID

from fastapi import APIRouter, Request

from contracts.proposals import AlternativeInput, Proposal, ProposalDecision
from workflow.pipeline import TransitionError
from workflow.proposals import ProposalService


def _service(request: Request) -> ProposalService:
    service: ProposalService | None = request.app.state.orchestrator.advisor
    if service is None:
        raise TransitionError("Server chưa cấu hình phần đề xuất", reason="no_proposals")
    return service


def create_proposal_router():
    router = APIRouter(prefix="/projects/{project_id}/proposals", tags=["proposals"])

    @router.get("")
    def list_proposals(project_id: str, request: Request) -> dict[str, list[Proposal]]:
        """Các thẻ đang chờ kỹ sư quyết định."""
        request.app.state.projects.get_state(project_id)  # 404 nếu project không tồn tại
        return {"items": _service(request).store.proposals(project_id)}

    @router.post("/find")
    async def find(project_id: str, request: Request) -> dict[str, list[Proposal]]:
        """Kỹ sư bấm "Tìm đề xuất": engine tìm và hiện thẻ ngay, không cần agent."""
        request.app.state.projects.get_state(project_id)
        service = _service(request)
        found = await service.find(project_id, created_by="engineer")
        return {"items": [await service.present(project_id, p.proposal_id) for p in found]}

    @router.post("/{proposal_id}/accept")
    async def accept(project_id: str, proposal_id: UUID, request: Request) -> ProposalDecision:
        return await _service(request).accept(project_id, str(proposal_id))

    @router.post("/{proposal_id}/keep")
    async def keep(project_id: str, proposal_id: UUID, request: Request) -> ProposalDecision:
        return await _service(request).keep(project_id, str(proposal_id))

    @router.post("/{proposal_id}/alternative")
    async def alternative(
        project_id: str, proposal_id: UUID, body: AlternativeInput, request: Request
    ) -> ProposalDecision:
        return await _service(request).alternative(project_id, str(proposal_id), body)

    return router
