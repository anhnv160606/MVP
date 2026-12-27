"""Tab Dev: đọc prompt và tool của lõi agent (docs/agent-flow.md §6.10, M60). Chỉ đọc, không gắn project nào."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request

from agent_core.prompt_view import prompt_view
from contracts.agent import PromptView
from workflow.host_tools import HostTools


def create_dev_router() -> APIRouter:
    router = APIRouter(prefix="/dev", tags=["dev"])

    @router.get("/prompt")
    def prompt(
        request: Request,
        stage: Literal["questionnaire", "devices", "panels", "routing", "sizing"] = "devices",
    ) -> PromptView:
        """Xem được cả khi chưa cấu hình khóa model."""
        state = request.app.state
        return prompt_view(HostTools(state.backend, state.settings, runtime=state.runtime), stage)

    return router
