"""REST entry point for device placement and engineer revision requests."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from contracts.common import Stage


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=20000)
    feedback: str = Field(default="", max_length=20000)
    # F017: stage Agent chạy (API stage đầy đủ thuộc F030).
    stage: Literal["devices", "panels", "routing"] = "devices"
    # F018: đối soát stage STALE (§5.4) thay vì chạy mới.
    reconcile: bool = False


def create_agent_router():
    router = APIRouter(prefix="/projects/{project_id}/agent", tags=["agent"])

    @router.post("/run")
    async def run(project_id: str, payload: AgentRequest, request: Request):
        return await request.app.state.orchestrator.run_stage(
            project_id,
            Stage(payload.stage),
            payload.message,
            feedback=payload.feedback,
            reconcile=payload.reconcile,
        )

    return router
