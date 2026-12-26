"""Duyệt cuối (docs/agent-flow.md §3.4): bộ bốn version kỹ sư chốt một lần."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from contracts.common import ErrorCode, Stage

BUNDLE_STAGES: tuple[Stage, ...] = (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING)
# Cảnh báo không chặn duyệt nhưng kỹ sư phải xác nhận đã đọc.
CONFIRM_CODES: tuple[ErrorCode, ...] = (
    ErrorCode.RISER_UNCONFIRMED,
    ErrorCode.PLAYBOOK_UNVERIFIED,
)


class BundleItem(BaseModel):
    """Bản nháp của một stage mà kỹ sư đang nhìn thấy."""

    model_config = ConfigDict(extra="forbid")
    plan_id: UUID
    version: int = Field(ge=1, strict=True)
    payload_hash: str = Field(min_length=1, max_length=128)


class FinalizeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID  # bấm lại cùng request_id: chạy tiếp, không duyệt lần hai
    bundle: dict[Stage, BundleItem]
    acknowledged: list[ErrorCode] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _all_stages(self) -> FinalizeInput:
        if set(self.bundle) != set(BUNDLE_STAGES):
            raise ValueError("bundle phải có đúng bốn stage devices, panels, routing, sizing")
        return self


class DesignApproval(BaseModel):
    approval_id: str
    project_id: str
    bundle: dict[Stage, BundleItem]
    reviewer: str
    acknowledged: list[str] = Field(default_factory=list)
    status: Literal["applying", "applied", "failed"]
    error: dict[str, Any] | None = None
    created_at: str | None = None
    finished_at: str | None = None
