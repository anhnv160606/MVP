"""Contract danh sách thay đổi (docs/agent-flow.md §5.2): một đợt ghi, từ version nào tới version nào.

Khác ``contracts/reconcile.ChangeSet`` (đầu vào của đối soát) và ``EntityChange`` (diff của một revision):
ở đây có giá trị trước/sau và nguyên nhân để kỹ sư đọc và hoàn tác.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue, model_validator

from contracts.common import Contract, Stage

ChangeActor = Literal["engineer", "agent", "system"]
ChangeBasis = Literal["own_initiative", "engineer_request", "proposal", "recompute"]
ChangeCause = Literal["direct", "dependency", "shared_containment"]


class EditRequest(Contract):
    """AI sửa vì đâu (§5.3). ``own_initiative``: chỉ giai đoạn hiện tại, không khóa. ``engineer_request``:
    mọi giai đoạn, trường sửa thành khóa của kỹ sư, phải kèm lời kỹ sư hoặc mã tin nhắn."""

    basis: Literal["own_initiative", "engineer_request", "proposal"] = "own_initiative"
    request_quote: str | None = Field(default=None, max_length=2000)
    request_message_id: str | None = None

    @model_validator(mode="after")
    def _needs_the_words(self) -> EditRequest:
        if self.request_quote is not None and not self.request_quote.strip():
            raise ValueError("request_quote không được để trống")
        if self.basis == "engineer_request" and not (self.request_quote or self.request_message_id):
            raise ValueError(
                "Sửa theo yêu cầu của kỹ sư phải kèm request_quote: đúng câu kỹ sư đã nói"
            )
        return self


class ValueChange(Contract):
    path: str
    before: JsonValue = None
    after: JsonValue = None


class DesignChange(Contract):
    stage: Stage
    entity_type: str
    entity_id: str
    label: str  # tên kỹ sư đọc được
    kind: Literal["added", "removed", "modified", "kept_locked"]
    fields: list[ValueChange] = Field(default_factory=list)
    cause: ChangeCause
    reason: str = ""


class VersionStep(Contract):
    before: int | None  # None: đợt này tạo bản nháp đầu tiên của stage
    after: int = Field(ge=1)


class DesignChangeSet(Contract):
    change_set_id: str
    project_id: str
    actor: ChangeActor
    basis: ChangeBasis
    request_message_id: str | None = None  # tin nhắn của kỹ sư khi agent sửa theo yêu cầu
    request_quote: str | None = None  # câu host MCP trích lời kỹ sư; server không kiểm được
    versions: dict[Stage, VersionStep]
    changes: list[DesignChange] = Field(default_factory=list)
    undo_of: str | None = None
    proposal_id: str | None = None  # đề xuất kỹ sư đã đồng ý (M42)
    undone: bool = False  # đã có một đợt khác hoàn tác đợt này
    created_at: str | None = None


class UndoOutput(Contract):
    change_set: DesignChangeSet
    kept: list[str] = Field(default_factory=list)  # phần tử đã bị sửa tiếp nên giữ nguyên
