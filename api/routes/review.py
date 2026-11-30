"""Human review gates. These endpoints are never exposed as agent tools."""

from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from contracts.common import Stage
from tools.ifc_write import get_placement_plan, placement_storage_context


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: UUID
    version: int = Field(ge=1, strict=True)
    reviewer_id: UUID


def create_review_router():
    router = APIRouter(prefix="/projects/{project_id}/review", tags=["review"])

    @router.get("")
    def review(project_id: str, request: Request):
        backend = request.app.state.backend
        state = request.app.state.orchestrator.state_view(project_id)
        latest = backend.revisions.latest(project_id, Stage.DEVICES)
        pointer = backend.legacy_pointer(latest)
        with placement_storage_context(backend.client):
            legacy = (
                get_placement_plan(project_id, pointer["plan_id"], pointer["version"])
                if pointer
                else None
            )
        # plan_id/version để duyệt là của design_revisions (stage devices).
        plan = (
            None
            if legacy is None
            else {**legacy, "plan_id": latest["plan_id"], "version": latest["version"]}
        )
        return {"state": state, "plan": plan}

    @router.post("/approve")
    async def approve(project_id: str, payload: ApprovalRequest, request: Request):
        return await request.app.state.orchestrator.approve(
            project_id,
            Stage.DEVICES,
            str(payload.plan_id),
            payload.version,
            str(payload.reviewer_id),
        )

    return router
