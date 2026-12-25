"""Bản nhận dạng công trình từ mặt bằng DXF (docs/dxf-import-plan.md §4).

Tọa độ là mét so với giao trục gốc của bản vẽ. Mỗi giá trị kích thước đứng ghi nguồn: đọc từ bản
vẽ, giả định, hay kỹ sư nhập; giả định phải được kỹ sư xác nhận trước khi dựng IFC.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from contracts.common import Contract, Identifier, NonNeg, Positive

XY = tuple[float, float]
ValueSource = Literal["drawing", "assumed", "engineer"]
LayerRole = Literal[
    "wall",
    "low_wall",
    "column",
    "door",
    "window",
    "room_boundary",
    "room_name",
    "slab",
    "void",
    "stair",
    "stair_hidden",
    "railing",
    "beam",
    "furniture",
    "sanitary",
    "axis",
    "note",
    "title",
    "ignore",
]


class Measure(Contract):
    value_m: float
    source: ValueSource
    note: str = ""


class DraftIssue(Contract):
    code: str
    severity: Literal["error", "warning"]  # error chặn nút tạo
    message: str
    storey_key: Identifier | None = None
    at: XY | None = None


class DraftLayer(Contract):
    name: str
    role: LayerRole
    guessed: bool
    entity_count: int


class DraftWall(Contract):
    """Một đoạn tường thẳng: trục ``start`` → ``end``, bề dày chia đều hai bên."""

    wall_key: Identifier
    start: XY
    end: XY
    thickness_m: Positive
    height: Measure
    low: bool = False  # tường lửng: thấp hơn mặt cắt
    external: bool = False


class DraftColumn(Contract):
    column_key: Identifier
    outline: list[XY] = Field(min_length=3)


class DraftOpening(Contract):
    """Cửa nằm trên trục tường. Cánh cửa đi mở về bên trái hướng ``start`` → ``end``.

    ``hinge="left"``: bản lề ở ``start`` (chuẩn IFC ``SINGLE_SWING_LEFT``); ``"right"``: ở ``end``.
    """

    opening_key: Identifier
    kind: Literal["door", "window"]
    tag: str
    wall_key: Identifier | None
    start: XY
    end: XY
    height: Measure
    sill: Measure
    hinge: Literal["left", "right", "double"] | None = None


class DraftRoom(Contract):
    room_key: Identifier
    name: str  # rỗng: vùng không tên, không dựng IfcSpace
    outline: list[XY] = Field(min_length=3)
    holes: list[list[XY]] = Field(default_factory=list)
    area_m2: NonNeg
    ceiling: Measure | None = None  # đáy trần so với sàn; None: không có trần


class DraftTread(Contract):
    outline: list[XY] = Field(min_length=3)
    top_m: float  # mặt bậc so với sàn của tầng


class DraftStair(Contract):
    stair_key: Identifier
    rise_m: Positive
    treads: list[DraftTread] = Field(min_length=1)


class DraftBeam(Contract):
    """Dầm đỡ sàn tầng trên: mặt trên trùng mặt sàn tầng trên."""

    beam_key: Identifier
    outline: list[XY] = Field(min_length=3)
    depth: Measure


class DraftFurniture(Contract):
    furniture_key: Identifier
    kind: Literal["furniture", "sanitary"]
    group: Literal["bed", "table", "counter", "wardrobe", "other"]  # nhóm chiều cao đề xuất
    name: str
    outline: list[XY] = Field(min_length=3)
    height: Measure


class DraftSlab(Contract):
    slab_key: Identifier
    outline: list[XY] = Field(min_length=3)
    holes: list[list[XY]] = Field(default_factory=list)


class DraftStorey(Contract):
    storey_key: Identifier
    name: str
    roof: bool
    elevation: Measure
    height: Measure  # sàn tới sàn; mái: chiều cao tường chắn mái
    slab_thickness: Measure
    walls: list[DraftWall] = Field(default_factory=list)
    columns: list[DraftColumn] = Field(default_factory=list)
    openings: list[DraftOpening] = Field(default_factory=list)
    rooms: list[DraftRoom] = Field(default_factory=list)
    slabs: list[DraftSlab] = Field(default_factory=list)
    stairs: list[DraftStair] = Field(default_factory=list)
    beams: list[DraftBeam] = Field(default_factory=list)
    furniture: list[DraftFurniture] = Field(default_factory=list)


class BuildingDraft(Contract):
    schema_version: Literal[1] = 1
    axes: dict[str, float]  # nhãn trục → tọa độ (trục đứng: x, trục ngang: y)
    layers: list[DraftLayer]
    storeys: list[DraftStorey]
    issues: list[DraftIssue] = Field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return any(i.severity == "error" for i in self.issues)


class DraftValue(Contract):
    """Một dòng trong bảng chiều cao: giá trị kèm nguồn; ``assumed`` phải được xác nhận.

    ``value_m = None``: không bắt buộc (trần), kỹ sư nhập nếu có.
    """

    key: str
    storey_key: Identifier
    label: str
    value_m: float | None
    source: ValueSource | None


class DxfConfirmation(Contract):
    """Phần kỹ sư đã xác nhận, lưu cùng DXF gốc để dựng lại được."""

    layer_roles: dict[str, LayerRole] = Field(default_factory=dict)
    values: dict[str, float] = Field(default_factory=dict)  # khóa ``DraftValue`` → mét
    room_names: dict[Identifier, str] = Field(default_factory=dict)  # vùng không tên → tên phòng


class DxfAnalysis(Contract):
    draft: BuildingDraft
    values: list[DraftValue]
    background: dict[Identifier, list[tuple[str, list[XY]]]]  # tầng → (layer, nét gốc)
