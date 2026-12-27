"""Contract danh sách tự rà của một giai đoạn (docs/agent-flow.md §7, M47)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.common import Contract, Stage

ReviewResult = Literal[
    "passed",  # đạt
    "adjusted",  # agent đã tự chỉnh trong giai đoạn này
    "proposed",  # đang có thẻ đề xuất chờ kỹ sư
    "needs_engineer",
]


class ReviewFinding(Contract):
    """Đánh giá của agent cho một mục code không tự kết luận được."""

    item_id: str = Field(min_length=1, max_length=40)
    result: ReviewResult
    note: str = Field(min_length=1, max_length=500)


class ReviewIssue(Contract):
    message: str
    code: str | None = None  # None: dữ kiện để đánh giá, không phải lỗi có mã
    entity_id: str | None = None


class ReviewItem(Contract):
    item_id: str
    title: str
    kind: Literal["engine", "judgement"]
    result: ReviewResult | None = None  # None: còn chờ agent đánh giá
    note: str = ""
    issue_count: int = 0
    issues: list[ReviewIssue] = Field(default_factory=list)  # vài lỗi đầu


class StageReview(Contract):
    stage: Stage
    version: int = Field(ge=1)
    complete: bool
    items: list[ReviewItem]
    missing: list[str] = Field(default_factory=list)  # item_id chưa có kết quả
    rejected: list[str] = Field(default_factory=list)  # vì sao một đánh giá không được nhận
    next_step: str = ""
