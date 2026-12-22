"""Contract form sửa phần tử và Undo/Redo draft (docs/architecture.md §8.3.1, §8.3.2, F047)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import Contract

# ``order``: xếp lại đúng các lựa chọn đang có; ``points``: danh sách {x, y, z|null, storey_id?} (mét).
FieldKind = Literal[
    "text", "textarea", "number", "select", "multiselect", "bool", "order", "points"
]


class EditOption(Contract):
    value: JsonValue
    label: str
    fill: dict[str, JsonValue] = Field(default_factory=dict)  # trường khác điền theo khi chọn
    space_id: str | None = None  # phòng của thiết bị; frontend ghép tên phòng vào nhãn


class EditField(Contract):
    """Một ô nhập của form; frontend dựng nguyên theo mô tả này, không tự biết trường nào sửa được."""

    key: str
    label: str
    kind: FieldKind
    group: str
    unit: str | None = None
    required: bool = False
    nullable: bool = True  # cho phép để trống
    readonly: bool = False
    refresh: bool = False  # đổi giá trị → tải lại form (lựa chọn/mặc định phụ thuộc trường này)
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    help: str | None = None
    options: list[EditOption] = Field(default_factory=list)


class EntityForm(Contract):
    """Form thêm (``entity_id=None``) hoặc sửa một phần tử của draft."""

    entity_type: str
    entity_id: str | None
    title: str
    draft_version: int
    fields: list[EditField]
    values: dict[str, JsonValue]
    notes: list[str] = Field(default_factory=list)


class DraftHistory(Contract):
    """Trạng thái Undo/Redo của draft mới nhất."""

    undo_version: int | None = None  # version sẽ khôi phục khi Undo; None = không undo được
    redo_version: int | None = None
    undo_count: int = 0
    redo_count: int = 0


class RestoreDraftInput(Contract):
    expected_version: int = Field(ge=1)
