"""Contract tool dùng chung của pipeline (docs/architecture.md §8.6, §5.5)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import Contract, Issue, Stage


class StageStateView(Contract):
    stage: Stage
    status: str
    draft_version: int | None
    approved_version: int | None
    stale_reason: dict[str, JsonValue] | None


class PipelineStatusOutput(Contract):
    phase: str
    stages: list[StageStateView]
    pending_proposals: int


class ProjectSummary(Contract):
    """Một dòng của ``project_list`` (MCP, docs/mcp-architecture.md §5)."""

    project_id: str
    name: str
    created_at: str | None = None
    phase: str | None = None  # None: project chưa có trạng thái (chưa tải IFC xong)
    last_error: JsonValue = None


class WorkbenchLink(Contract):
    """Kết quả ``workbench_open``: link Workbench cho kỹ sư, không chứa token (§5, §6)."""

    url: str
    project_id: str | None = None
    project_name: str | None = None
    note: str


class ProposeChangeInput(Contract):
    target_stage: Stage  # stage cần mở lại, phải đứng trước hoặc bằng stage hiện tại
    reason: str = Field(min_length=10, max_length=1000)
    evidence: list[Issue] = Field(min_length=1, max_length=50)  # issue gốc
    suggested_actions: list[str] = Field(min_length=1, max_length=20)


class ProposeChangeOutput(Contract):
    proposal_id: str
    status: Literal["pending"]


class StageSessionView(Contract):
    """Phiên stage do host điều khiển (M02, docs/mcp-architecture.md §4)."""

    session_id: str
    stage: Stage
    run_id: str
    reconcile: bool
    playbook_revision: str | None
    opened_at: str
    previous_status: str  # trạng thái stage trước khi mở phiên (submit không draft / cancel về đây)


class StageStartOutput(Contract):
    session: StageSessionView
    resumed: (
        bool  # True: phiên đã mở từ trước (mất chat, khởi động lại server), engine không chạy lại
    )
    engine_summary: str  # kết quả engine của lượt mở phiên; rỗng khi resumed
    engineer_feedback: str  # phản hồi của kỹ sư và đề xuất đã chấp nhận, ghim khi mở phiên
    brief: dict[str, JsonValue]  # dữ liệu tóm tắt của stage (workflow/briefs.py)
    tools: list[str]  # tool dùng được trong phiên (toolset của stage)
    next_step: str


class StageCloseOutput(Contract):
    stage: Stage
    status: str  # trạng thái stage sau khi đóng phiên
    saved: bool  # có draft mới hơn lúc mở phiên
    review_url: str | None = None  # link Workbench, không chứa token
    next_step: str
