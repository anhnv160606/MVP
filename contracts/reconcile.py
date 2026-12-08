"""Contract đối soát sau rollback (docs/architecture.md §5.3–§5.4).

``ChangeSet`` mô tả thay đổi của stage ngay trước giữa hai revision đã duyệt; ``ReconcileReport``
phân loại từng thực thể của stage đang ``STALE`` (unchanged / affected / lock_conflict / new /
removed) để frontend tô màu và để Agent chỉ xử lý phần thiết bị chưa gán.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.common import Contract, Issue, RevisionRef, Stage

ReconcileStatus = Literal["unchanged", "affected", "lock_conflict", "new", "removed"]


class FieldChange(Contract):
    entity_id: str
    fields: list[str] = Field(default_factory=list)


class ChangeSet(Contract):
    """Thay đổi của stage ``stage`` từ ``base`` (revision cũ) sang ``target`` (revision mới)."""

    stage: Stage
    base: RevisionRef | None = None
    target: RevisionRef | None = None
    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    modified: list[FieldChange] = Field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.modified)


class ReconcileEntity(Contract):
    entity_type: str
    entity_id: str
    status: ReconcileStatus
    reason: str | None = None


class ReconcileReport(Contract):
    stage: Stage
    changeset: ChangeSet
    entities: list[ReconcileEntity] = Field(default_factory=list)
    unassigned_ids: list[str] = Field(default_factory=list)  # thực thể upstream chưa có chỗ
    issues: list[Issue] = Field(default_factory=list)

    def ids(self, status: ReconcileStatus, entity_type: str | None = None) -> list[str]:
        return [
            e.entity_id
            for e in self.entities
            if e.status == status and (entity_type is None or e.entity_type == entity_type)
        ]
