"""Contract nền dùng chung mọi stage (docs/architecture.md §8.2–§8.5).

Module này chỉ phụ thuộc ``pydantic`` và thư viện chuẩn (AGENTS.md §3).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]
GlobalId = Annotated[str, StringConstraints(pattern=r"^[0-9A-Za-z_$]{22}$")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
PhaseName = Literal["L1", "L2", "L3"]
NonNeg = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]


class Contract(BaseModel):
    """Lớp gốc mọi contract: từ chối trường lạ."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Point3(Contract):
    """Tọa độ thế giới của model, đơn vị mét."""

    x: float
    y: float
    z: float


class BBox3(Contract):
    min: Point3
    max: Point3


class Dimensions(Contract):
    width_m: Positive
    height_m: Positive
    depth_m: Positive


class Stage(StrEnum):
    QUESTIONNAIRE = "questionnaire"
    DEVICES = "devices"
    PANELS = "panels"
    ROUTING = "routing"
    SIZING = "sizing"
    EXPORT = "export"


class Severity(StrEnum):
    ERROR = "error"  # chặn duyệt
    WARNING = "warning"  # cho phép duyệt, phải hiển thị
    INFO = "info"


class ErrorCode(StrEnum):
    """Danh mục mã lỗi / issue (§8.5). Dùng hằng này thay vì chuỗi rời."""

    INVALID_TOOL_CALL = "INVALID_TOOL_CALL"
    TOOL_FAILED = "TOOL_FAILED"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    INVALID_TRANSITION = "INVALID_TRANSITION"
    STALE_SOURCE = "STALE_SOURCE"
    LOCK_CONFLICT = "LOCK_CONFLICT"
    PROPOSAL_REQUIRED = "PROPOSAL_REQUIRED"  # AI tự ý sửa giai đoạn trước: phải đề xuất (M40)
    # M42: vấn đề engine tìm ra để đề xuất (không phải lỗi của bản nháp)
    ROUTE_DETOUR = "ROUTE_DETOUR"
    VOLTAGE_DROP_NEAR_LIMIT = "VOLTAGE_DROP_NEAR_LIMIT"
    PANEL_OFF_CENTER = "PANEL_OFF_CENTER"
    # M44: lõi agent (docs/agent-flow.md §6)
    AGENT_BUDGET_EXCEEDED = "AGENT_BUDGET_EXCEEDED"  # chạm trần token của hội thoại
    AGENT_BUSY = "AGENT_BUSY"  # project đang có một lượt agent chạy (M45)
    AGENT_TURN_LOST = "AGENT_TURN_LOST"  # lượt hết hạn giữ chỗ, tiến trình khác đã tiếp quản
    LLM_QUOTA_EXHAUSTED = "LLM_QUOTA_EXHAUSTED"  # nhà cung cấp báo hết hạn mức
    LLM_RATE_LIMITED = (
        "LLM_RATE_LIMITED"  # gọi quá nhanh hoặc quá nhiều token mỗi phút: chờ rồi thử lại
    )
    LLM_AUTH_FAILED = "LLM_AUTH_FAILED"
    LLM_BAD_REQUEST = "LLM_BAD_REQUEST"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
    IFC_SCHEMA_UNSUPPORTED = "IFC_SCHEMA_UNSUPPORTED"
    GEOMETRY_MISSING = "GEOMETRY_MISSING"
    PLAYBOOK_MISSING_DATA = "PLAYBOOK_MISSING_DATA"
    PLAYBOOK_UNVERIFIED = "PLAYBOOK_UNVERIFIED"
    PLACEMENT_INVALID = "PLACEMENT_INVALID"
    REQUIREMENT_UNPLACED = "REQUIREMENT_UNPLACED"
    DEVICE_UNASSIGNED = "DEVICE_UNASSIGNED"
    CIRCUIT_OVERLOADED = "CIRCUIT_OVERLOADED"
    PHASE_UNBALANCED = "PHASE_UNBALANCED"
    PANEL_LOCATION_INVALID = "PANEL_LOCATION_INVALID"
    PANEL_PLAN_INVALID = "PANEL_PLAN_INVALID"
    NO_ROUTE = "NO_ROUTE"
    RISER_UNCONFIRMED = "RISER_UNCONFIRMED"  # trục do engine chọn, kỹ sư chưa khóa (M23)
    ROUTE_THROUGH_FORBIDDEN_ZONE = "ROUTE_THROUGH_FORBIDDEN_ZONE"
    ROUTE_INVALID = "ROUTE_INVALID"
    VOLTAGE_DROP_EXCEEDED = "VOLTAGE_DROP_EXCEEDED"
    VOLTAGE_DROP_UNRESOLVABLE = "VOLTAGE_DROP_UNRESOLVABLE"
    OVERLOAD_COORDINATION_FAILED = "OVERLOAD_COORDINATION_FAILED"
    BREAKING_CAPACITY_INSUFFICIENT = "BREAKING_CAPACITY_INSUFFICIENT"
    DISCONNECTION_NOT_ASSURED = "DISCONNECTION_NOT_ASSURED"
    THERMAL_WITHSTAND_FAILED = "THERMAL_WITHSTAND_FAILED"
    SELECTIVITY_NOT_MET = "SELECTIVITY_NOT_MET"
    CABINET_NOT_FOUND = "CABINET_NOT_FOUND"
    CONTAINMENT_OVERFILL = "CONTAINMENT_OVERFILL"
    IFC_WRITE_FAILED = "IFC_WRITE_FAILED"
    IFC_VALIDATION_FAILED = "IFC_VALIDATION_FAILED"
    LIGHTING_BELOW_TARGET = "LIGHTING_BELOW_TARGET"  # độ rọi đạt được < yêu cầu (F038)
    LIGHTING_LPD_EXCEEDED = "LIGHTING_LPD_EXCEEDED"  # W/m² vượt LPD tối đa (F038)
    LIGHTING_SPACING_EXCEEDED = "LIGHTING_SPACING_EXCEEDED"  # khoảng cách đèn > SHR·h (F038)
    LIGHTING_VOID_UNLIT = "LIGHTING_VOID_UNLIT"  # thông tầng/hở trời chưa có đèn (M19)
    TERMINAL_POINT_MISSING = (
        "TERMINAL_POINT_MISSING"  # thiết bị cần cấp điện thiếu/trùng điểm chờ (F039)
    )


class Issue(Contract):
    code: str  # mã trong §8.5 (ErrorCode)
    severity: Severity
    message: str  # tiếng Việt, cho kỹ sư
    entity_type: str | None = None  # "device" | "circuit" | "panel" | "route" | ...
    entity_id: str | None = None
    rule_id: str | None = None  # mã quy tắc playbook liên quan
    data: dict[str, JsonValue] = Field(default_factory=dict)


class MissingData(Contract):
    entity_type: str | None = None
    entity_id: str | None = None
    field: str
    source: Literal["ifc", "questionnaire", "playbook", "upstream", "engineer"]
    reason: str


class Page(Contract):
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=200)
    total: int = Field(ge=0)
    next_offset: int | None = None


T = TypeVar("T")


class ToolResult(Contract, Generic[T]):
    status: Literal["ok", "partial", "blocked", "error"]
    data: T | None = None
    issues: list[Issue] = Field(default_factory=list)
    missing_data: list[MissingData] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    page: Page | None = None


class RevisionRef(Contract):
    stage: Stage
    plan_id: str
    version: int = Field(ge=1)
    payload_hash: Sha256


class SourceRefs(Contract):
    project_id: str
    architecture_file_id: str
    model_revision: str
    questionnaire_revision: int | None = None
    playbook_revision: Sha256
    upstream: list[RevisionRef] = Field(default_factory=list)  # approved revisions stage trước
    routing_graph_revision: Sha256 | None = None  # chỉ routing/sizing


class EntityMeta(Contract):
    origin: Literal["rule", "agent", "engineer", "reconcile"]
    locked_fields: list[str] = Field(default_factory=list)
    # Phần của locked_fields do host AI sửa (M25); phần còn lại là khóa của kỹ sư.
    agent_locked_fields: list[str] = Field(default_factory=list)
    inputs_fingerprint: Sha256
    updated_in_version: int = Field(ge=1)
    notes: list[str] = Field(default_factory=list)


class ValidationReport(Contract):
    valid: bool  # True khi không có issue severity=error
    validated_payload_hash: Sha256
    issues: list[Issue] = Field(default_factory=list)
    checked_rules: list[str] = Field(default_factory=list)


class EntityChange(Contract):
    entity_type: str
    entity_id: str
    change: Literal["added", "removed", "modified"]
    fields: list[str] = Field(default_factory=list)
    reason: str | None = None


class RevisionDiff(Contract):
    base_version: int | None
    changes: list[EntityChange] = Field(default_factory=list)


class DesignReason(Contract):
    entity_type: str
    entity_id: str
    reason: str
    rule_ids: list[str] = Field(default_factory=list)


ReviewStatus = Literal["draft", "pending_review", "approved", "rejected", "superseded"]

P = TypeVar("P")


class DesignRevision(Contract, Generic[P]):
    project_id: str
    stage: Stage
    plan_id: str
    version: int = Field(ge=1)
    parent_version: int | None = None
    restored_from: RevisionRef | None = None
    request_id: str
    schema_version: int
    payload: P
    payload_hash: Sha256
    source_refs: SourceRefs
    validation: ValidationReport
    diff: RevisionDiff
    design_reasons: list[DesignReason] = Field(default_factory=list)
    created_by: Literal["agent", "engineer", "system"]
    review_status: ReviewStatus
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    applied_at: str | None = None
    created_at: str


# --- §8.3 Thao tác sửa draft -------------------------------------------------


class DraftOperation(Contract):
    op: Literal["set", "add", "remove", "move_to", "lock", "unlock"]
    entity_type: str  # "device" | "circuit" | "panel" | "feeder" | "rcd_group" | ...
    entity_id: str | None = None  # None khi op="add" (backend sinh id)
    path: str | None = None  # ví dụ "location.position_m" hoặc "device_ids"
    value: JsonValue = None
    reason: str = Field(min_length=1, max_length=500)


class ModifyDraftInput(Contract):
    expected_version: int = Field(ge=1)
    operations: list[DraftOperation] = Field(min_length=1, max_length=200)


class ModifyDraftOutput(Contract):
    plan_id: str
    version: int
    validation: ValidationReport
    diff: RevisionDiff


# --- §8.4 Lưu và đọc draft ---------------------------------------------------


class ArtifactRef(Contract):
    artifact_id: str
    kind: Literal[
        "sld_preliminary", "sld_final", "cable_schedule", "boq", "ifc_layer", "ifc_export"
    ]
    status: Literal["pending", "ready", "failed"]
    file_id: str | None = None
    download_url: str | None = None  # URL nội bộ của API local, không phải signed URL Supabase


class SaveDraftOutput(Contract):
    plan_id: str
    version: int
    payload_hash: Sha256
    validation: ValidationReport
    diff: RevisionDiff
    artifacts: list[ArtifactRef] = Field(default_factory=list)  # ví dụ SLD


class GetDraftInput(Contract):
    section: str | None = None  # tên danh sách trong payload, ví dụ "circuits"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)
    entity_ids: list[str] | None = None


class GetDraftOutput(Contract):
    plan_id: str | None
    version: int | None
    review_status: ReviewStatus | None
    summary: dict[str, JsonValue]  # số lượng mỗi loại thực thể, số issue theo severity
    items: list[dict[str, JsonValue]]
    validation: ValidationReport | None


# --- Hash chuẩn hóa (§0.2 mục 4) -----------------------------------------------

FLOAT_DECIMALS = 6


def _normalize(value: object, path: str) -> JsonValue:
    if isinstance(value, BaseModel):
        return _normalize(value.model_dump(mode="json"), path)
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"canonical_hash: số không hữu hạn tại {path or '<root>'}")
        rounded = round(value, FLOAT_DECIMALS)
        return 0.0 if rounded == 0 else rounded
    if isinstance(value, Mapping):
        result: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"canonical_hash: khóa phải là chuỗi tại {path or '<root>'}")
            result[key] = _normalize(item, f"{path}.{key}")
        return result
    if isinstance(value, (list, tuple)):
        return [_normalize(item, f"{path}[{index}]") for index, item in enumerate(value)]
    raise TypeError(f"canonical_hash: kiểu không hỗ trợ {type(value).__name__} tại {path}")


def canonical_json(value: object) -> str:
    """Chuỗi JSON chuẩn hóa dùng để băm (xem ``canonical_hash``)."""
    return json.dumps(
        _normalize(value, ""),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def canonical_hash(value: object) -> str:
    """SHA-256 hex (chữ thường) của JSON chuẩn hóa — dùng cho ``payload_hash``/fingerprint.

    Quy tắc chuẩn hóa (docs/architecture.md §0.2 mục 4):

    1. Model Pydantic đi qua ``model_dump(mode="json")``.
    2. Khóa dict phải là chuỗi; JSON sinh với ``sort_keys=True`` nên thứ tự khóa không ảnh hưởng.
    3. Số thực làm tròn ``FLOAT_DECIMALS`` (6) chữ số thập phân; ``-0.0`` thành ``0.0``.
       Số nguyên và số thực không được gộp (``1`` khác ``1.0``).
    4. NaN/Inf bị từ chối (``ValueError``); kiểu không phải JSON bị từ chối (``TypeError``).
    5. ``separators=(",", ":")``, ``ensure_ascii=False``, mã hóa UTF-8.
    """
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
