"""Cổng duyệt và sửa draft ``devices``/``panels``/``routing``/``sizing`` của kỹ sư. Không bao giờ là
tool của Agent.

API stage đầy đủ (mọi stage) thuộc F030; route này giữ đường dẫn cũ cho Phase 1, thêm tham số
``?stage=panels`` cho Phase 2 (F017).
"""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from contracts.common import DraftOperation, Stage


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: UUID
    version: int = Field(ge=1, strict=True)
    reviewer_id: UUID


class OperationsRequest(BaseModel):
    """§8.3 ``ModifyDraftInput`` + ``plan_id``; kỹ sư sửa trường nào thì trường đó bị khóa."""

    model_config = ConfigDict(extra="forbid")
    plan_id: UUID
    expected_version: int = Field(ge=1, strict=True)
    operations: list[DraftOperation] = Field(min_length=1, max_length=200)


class ReopenRequest(BaseModel):
    """§5.1: mở lại stage đã duyệt; ``from_version`` = khôi phục bản N thành version mới."""

    model_config = ConfigDict(extra="forbid")
    from_version: int | None = Field(default=None, ge=1, strict=True)
    reason: str = Field(default="", max_length=500)


ReviewStage = Literal["devices", "panels", "routing", "sizing"]


def create_review_router():
    router = APIRouter(prefix="/projects/{project_id}/review", tags=["review"])

    @router.get("")
    def review(project_id: str, request: Request, stage: ReviewStage = Query("devices")):
        backend = request.app.state.backend
        state = request.app.state.orchestrator.state_view(project_id)
        latest = backend.revisions.latest(project_id, Stage(stage))
        plan = (
            None
            if latest is None
            else {
                "plan_id": latest["plan_id"],
                "version": latest["version"],
                "review_status": latest["review_status"],
                "payload": latest["payload"],
                "validation": latest["validation"],
                "diff": latest["diff"],
                "source_refs": latest["source_refs"],
            }
        )
        return {"state": state, "plan": plan}

    @router.post("/operations")
    async def operations(
        project_id: str,
        payload: OperationsRequest,
        request: Request,
        stage: ReviewStage = Query("devices"),
    ):
        return await request.app.state.orchestrator.modify_draft(
            project_id,
            Stage(stage),
            str(payload.plan_id),
            payload.expected_version,
            [op.model_dump(mode="json") for op in payload.operations],
            actor="engineer",
        )

    @router.post("/approve")
    async def approve(
        project_id: str,
        payload: ApprovalRequest,
        request: Request,
        stage: ReviewStage = Query("devices"),
    ):
        return await request.app.state.orchestrator.approve(
            project_id,
            Stage(stage),
            str(payload.plan_id),
            payload.version,
            str(payload.reviewer_id),
        )

    @router.post("/reopen")
    async def reopen(
        project_id: str,
        payload: ReopenRequest,
        request: Request,
        stage: ReviewStage = Query("devices"),
    ):
        """RPC ``stage_reopen``: stage → ``in_review``; stage sau đã duyệt → ``stale``."""
        return await request.app.state.orchestrator.reopen(
            project_id, Stage(stage), payload.from_version, payload.reason
        )

    return router
