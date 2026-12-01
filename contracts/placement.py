"""Contract Phase 1 — đặt thiết bị (docs/architecture.md §10.2, §10.3)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, JsonValue

from contracts.common import (
    Contract,
    EntityMeta,
    GlobalId,
    Issue,
    MissingData,
    Point3,
    Stage,
)
from contracts.playbook import DeviceType
from contracts.project import ElementRef, Opening, Space, SpaceGeometry, WallFace

# Ánh xạ loại thiết bị → lớp IFC4 (§6.2).
DEVICE_IFC_CLASS: dict[str, str] = {
    "outlet": "IfcOutlet",
    "light": "IfcLightFixture",
    "switch": "IfcSwitchingDevice",
    "junction_box": "IfcJunctionBox",
    "appliance": "IfcElectricAppliance",
    "isolator": "IfcSwitchingDevice",
}
# Trường của PlacedDevice mà kỹ sư sửa được qua placement_modify_draft (khóa khi sửa).
EDITABLE_DEVICE_FIELDS: frozenset[str] = frozenset(
    {
        "device_type",
        "space_id",
        "host_id",
        "position_m",
        "orientation",
        "requirement_id",
        "load_class_id",
        "terminal_class_id",
        "p_w",
        "power_factor",
        "phases_required",
        "controls_device_ids",
        "dedicated_circuit",
        "rule_ids",
        "properties",
    }
)


class Orientation(Contract):
    yaw_deg: float = 0.0  # quay quanh trục Z thế giới


class PlacedDevice(Contract):
    device_id: str  # UUID ổn định
    proposed_id: str  # id Agent đặt trong một plan, giữ ổn định giữa các lần lưu
    ifc_global_id: GlobalId  # tất định từ device_id
    device_type: DeviceType
    ifc_class: str  # IfcOutlet | IfcLightFixture | IfcSwitchingDevice | ...
    space_id: GlobalId
    storey_id: GlobalId
    host_id: GlobalId  # tường/sàn/trần gắn thiết bị
    position_m: Point3
    orientation: Orientation
    mounting_height_m: float  # so với sàn hoàn thiện
    requirement_id: str | None  # liên kết yêu cầu questionnaire
    load_class_id: str | None  # None với thiết bị không tiêu thụ (công tắc)
    terminal_class_id: str | None
    p_w: float | None  # công suất đặt
    power_factor: float | None
    phases_required: Literal[1, 3] = 1
    requires_supply: bool  # False với công tắc
    controls_device_ids: list[str] = Field(default_factory=list)  # công tắc → đèn
    dedicated_circuit: bool | None = None
    rule_ids: list[str] = Field(default_factory=list)
    properties: dict[str, JsonValue] = Field(default_factory=dict)
    meta: EntityMeta


class PlacementPayload(Contract):
    schema_version: Literal[2] = 2
    devices: list[PlacedDevice] = Field(max_length=2000)


class PlacementProposal(Contract):
    proposed_id: str = Field(min_length=1, max_length=100)
    device_type: DeviceType
    space_id: GlobalId
    host_id: GlobalId
    position: Point3
    orientation: Orientation | None = None
    load_class_id: str | None = None
    terminal_class_id: str | None = None
    requirement_id: str | None = None
    controls: list[str] = Field(default_factory=list)  # proposed_id của đèn mà công tắc điều khiển
    rule_ids: list[str] = Field(default_factory=list)
    properties: dict[str, JsonValue] = Field(default_factory=dict)


class PlacementValidateInput(Contract):
    proposals: list[PlacementProposal] = Field(max_length=2000)
    rules: dict[str, JsonValue] = Field(default_factory=dict)  # ví dụ {"min_separation_m": 0.15}


class PlacementContext(Contract):
    space: Space
    geometry: SpaceGeometry
    openings: list[Opening]
    candidate_hosts: list[WallFace]
    ceiling_host_ids: list[GlobalId] = Field(default_factory=list)  # IfcCovering/IfcSlab trên phòng
    existing_devices: list[PlacedDevice]  # đã có trong draft/approved
    furniture_hints: list[ElementRef]  # IfcFurniture nếu có


class ListedDevice(Contract):
    source: Literal["draft", "approved"]
    device: PlacedDevice


class PreliminaryLoadInput(Contract):
    scope_type: Literal["room", "floor", "zone", "building"]
    scope_id: str | None = None


class PreliminaryLoadOutput(Contract):
    scope_type: str
    scope_id: str | None
    p_installed_w: float | None
    p_demand_w: float | None
    s_demand_va: float | None
    by_load_class: list[dict[str, JsonValue]]
    unknown_loads: list[MissingData]


class ApplyOutput(Contract):
    stage: Stage
    plan_id: str
    version: int
    layer_file_id: str | None
    working_model_file_id: str | None
    created: int
    updated: int
    removed: int
    issues: list[Issue]
