"""Contract đề xuất có thao tác (docs/agent-flow.md §5.4): engine tìm, tính thử; kỹ sư quyết định."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.changes import DesignChangeSet
from contracts.common import Contract, Issue, Point3, Sha256, Stage
from contracts.dry_run import DryRunResult, StageOperations

ProposalStatus = Literal[
    "found",  # engine tìm ra, chưa đưa cho kỹ sư
    "pending",  # đang hiện cho kỹ sư
    "accepted",
    "kept",  # kỹ sư giữ nguyên; không hỏi lại tới khi tình hình đổi
    "replaced",  # có thẻ mới thay (chọn vị trí khác, hoặc tính lại ra kết quả khác)
    "outdated",  # bản nháp đã đổi nên không còn đúng
]


class PlanMarker(Contract):
    """Vị trí cũ và mới của một phần tử, để vẽ trên mặt bằng."""

    entity_type: Literal["device", "panel"]
    entity_id: str
    label: str
    storey_id: str
    before_m: Point3 | None
    after_m: Point3 | None


class ProposalCandidate(Contract):
    problem: Issue  # vì sao cần đổi, kèm số đo và ngưỡng playbook trong ``data``
    summary: str  # thay đổi gì, do code viết
    target_stage: Stage
    operations: list[StageOperations] = Field(min_length=1)
    dry_run: DryRunResult
    benefit: float  # để xếp hạng
    situation_hash: Sha256  # để không hỏi lại
    markers: list[PlanMarker] = Field(default_factory=list)


class Proposal(ProposalCandidate):
    proposal_id: str
    status: ProposalStatus
    explanation: str | None = None  # phần duy nhất do LLM viết
    replaced_by: str | None = None
    created_at: str | None = None


class ProposalDecision(Contract):
    """``applied``: đã lưu. ``changed``: bản nháp đã đổi, ``proposal`` là thẻ mới với số mới, chưa lưu
    gì. ``outdated``: không còn áp dụng được. ``not_possible``: vị trí vừa chọn không được, thẻ cũ giữ."""

    result: Literal["applied", "changed", "outdated", "kept", "not_possible"]
    proposal: Proposal
    change_set: DesignChangeSet | None = None
    reasons: list[Issue] = Field(default_factory=list)


class AlternativeInput(Contract):
    """Kỹ sư bấm một điểm trên mặt bằng thay cho vị trí engine đề xuất."""

    x_m: float
    y_m: float
