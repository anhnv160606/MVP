"""Contract tính thử (docs/agent-flow.md §5.1): sửa trên lớp tạm, tính lại như thật, không lưu gì."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.changes import DesignChange, DesignChangeSet
from contracts.common import Contract, DraftOperation, Issue, Sha256, Stage

MetricKey = Literal["cable_length_m", "voltage_drop_pct", "error_count", "warning_count"]


class StageOperations(Contract):
    stage: Stage
    operations: list[DraftOperation] = Field(min_length=1, max_length=200)


class Metric(Contract):
    key: MetricKey
    entity_type: Literal["circuit", "feeder"] | None = None  # None: cả hệ thống
    entity_id: str | None = None
    label: str = "Cả hệ thống"
    before: float | None  # None: chưa có (ví dụ trước đó không có đường đi)
    after: float | None


class DryRunResult(Contract):
    base: dict[Stage, int]  # version bản nháp lúc tính
    feasible: bool  # thao tác hợp lệ và không sinh lỗi mới
    metrics: list[Metric] = Field(default_factory=list)
    changes: list[DesignChange] = Field(default_factory=list)
    new_issues: list[Issue] = Field(default_factory=list)
    resolved_issues: list[Issue] = Field(default_factory=list)
    result_hash: Sha256 | None = None  # None: thao tác bị từ chối nên không có kết quả


class ApplyOutcome(Contract):
    """Áp dụng thao tác đã tính thử. ``change_set`` None: kết quả khác lần tính thử, chưa lưu gì."""

    result: DryRunResult
    change_set: DesignChangeSet | None = None
