"""Định nghĩa pipeline: stage, toolset theo stage (docs/architecture.md §3, §7.2).

``Stage`` chỉ định nghĩa trong ``contracts/common.py`` (quyết định D4) và được import lại ở đây.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict
from tools.registry import is_forbidden_agent_tool

__all__ = [
    "AGENT_FORBIDDEN_PATTERNS",
    "RECONCILE_TOOLSETS",
    "STAGE_ORDER",
    "TOOLSETS",
    "TRANSITIONS",
    "Action",
    "Phase",
    "Stage",
    "StageStatus",
    "TransitionError",
    "assert_toolset_safe",
    "check_transition",
    "derive_phase",
    "toolset_for",
]

STAGE_ORDER: tuple[Stage, ...] = (
    Stage.QUESTIONNAIRE,
    Stage.DEVICES,
    Stage.PANELS,
    Stage.ROUTING,
    Stage.SIZING,
    Stage.EXPORT,
)

# Mô tả các mẫu cấm; kiểm tra thực tế ở tools.registry.is_forbidden_agent_tool().
AGENT_FORBIDDEN_PATTERNS: tuple[str, ...] = ("*_approve", "*_apply", "export_*", "stage_reopen")

COMMON_TOOLS = frozenset({"pipeline_get_status", "pipeline_propose_change"})
IFC_READ_TOOLS = frozenset(
    {
        "ifc_get_building_summary",
        "ifc_get_storeys",
        "ifc_get_spaces",
        "ifc_get_space_geometry",
        "ifc_get_doors_windows",
        "ifc_get_space_adjacency",
        "ifc_search_elements",
    }
)
PLAYBOOK_PHASE1_TOOLS = frozenset(
    {
        "playbook_query_devices",
        "playbook_get_load_class",
        "playbook_get_terminal_class",
        "playbook_get_object_rules",
    }
)
# Tên tool Phase 1 cũ còn dùng tới khi đổi tên. TODO(F010): xóa nhóm này.
LEGACY_DEVICE_TOOLS = frozenset(
    {
        "engine_validate_placements",
        "draft_save_placements",
        "draft_get_placements",
        "ifc_modify_device",
        "ifc_remove_device",
    }
)

# Tool chưa được đăng ký (feature sau) vẫn có tên ở đây; ToolRegistry.subset() bỏ qua tên
# chưa có trong registry.
TOOLSETS: Mapping[Stage, frozenset[str]] = {
    Stage.QUESTIONNAIRE: frozenset(),  # stage của kỹ sư, không chạy Agent
    Stage.DEVICES: IFC_READ_TOOLS
    | PLAYBOOK_PHASE1_TOOLS
    | COMMON_TOOLS
    | LEGACY_DEVICE_TOOLS
    | {
        "questionnaire_get_load_context",
        "ifc_get_placement_context",
        "ifc_list_placed_devices",
        "placement_validate",
        "placement_save_draft",
        "placement_get_draft",
        "placement_modify_draft",
        "calc_preliminary_load",
    },
    Stage.PANELS: IFC_READ_TOOLS
    | COMMON_TOOLS
    | {
        "panel_get_load_summary",
        "panel_suggest_topology",
        "panel_propose_circuits",
        "panel_calc_currents",
        "panel_balance_phases",
        "panel_group_rcd",
        "panel_suggest_location",
        "panel_validate",
        "panel_save_draft",
        "panel_get_draft",
        "panel_modify_draft",
        "playbook_get_parameters",
    },
    Stage.ROUTING: COMMON_TOOLS
    | {
        "routing_list_riser_candidates",
        "routing_route_feeders",
        "routing_route_circuits",
        "routing_validate",
        "routing_save_draft",
        "routing_get_draft",
        "routing_modify_draft",
        "playbook_get_parameters",
    },
    Stage.SIZING: COMMON_TOOLS
    | {
        "sizing_get_draft",
        "sizing_explain_entity",
        "sizing_modify_draft",
        "sizing_rerun",
        "playbook_query_catalog",
        "playbook_get_parameters",
    },
    Stage.EXPORT: frozenset(),  # system
}

# Đối soát panels: không được lưu draft mới, chỉ sửa (thêm device mới vào mạch) — §7.2.
RECONCILE_TOOLSETS: Mapping[Stage, frozenset[str]] = {
    Stage.PANELS: TOOLSETS[Stage.PANELS] - {"panel_save_draft"},
}


def assert_toolset_safe(names: Iterable[str], *, label: str = "toolset") -> None:
    """Raise ``ValueError`` nếu toolset chứa tool ``*_approve``/``*_apply``/``export_*``/
    ``stage_reopen``. Gọi khi import module và khi dựng registry cho Agent."""
    forbidden = sorted(name for name in names if is_forbidden_agent_tool(name))
    if forbidden:
        raise ValueError(f"{label} chứa tool đặc quyền không được cho Agent: {forbidden}")


def toolset_for(stage: Stage, *, reconcile: bool = False) -> frozenset[str]:
    names = RECONCILE_TOOLSETS.get(stage, TOOLSETS[stage]) if reconcile else TOOLSETS[stage]
    assert_toolset_safe(names, label=f"toolset {stage}")
    return names


for _stage, _names in {**TOOLSETS, **RECONCILE_TOOLSETS}.items():
    assert_toolset_safe(_names, label=f"toolset {_stage}")


# --- §3.2 Enum trạng thái -------------------------------------------------------


class StageStatus(StrEnum):
    NOT_STARTED = "not_started"
    RUNNING = "running"  # Agent hoặc engine đang chạy
    IN_REVIEW = "in_review"  # có draft chờ kỹ sư
    APPLYING = "applying"  # đang ghi layer IFC / artifact sau khi duyệt
    APPROVED = "approved"
    STALE = "stale"  # đã duyệt nhưng stage trước đã thay đổi
    FAILED = "failed"  # lỗi hệ thống; xem last_error


class Phase(StrEnum):
    """Trạng thái tổng hợp hiển thị (tương thích code cũ); suy ra từ ``stage_states``."""

    IFC_LOADED = "IFC_LOADED"
    QUESTIONNAIRE = "QUESTIONNAIRE"
    PLACING_DEVICES = "PLACING_DEVICES"
    REVIEW_DEVICES = "REVIEW_DEVICES"
    APPLYING_DEVICES = "APPLYING_DEVICES"
    DEVICES_APPROVED = "DEVICES_APPROVED"
    PLACING_PANELS = "PLACING_PANELS"
    REVIEW_PANELS = "REVIEW_PANELS"
    APPLYING_PANELS = "APPLYING_PANELS"
    PANELS_APPROVED = "PANELS_APPROVED"
    ROUTING = "ROUTING"
    REVIEW_ROUTING = "REVIEW_ROUTING"
    ROUTING_APPROVED = "ROUTING_APPROVED"
    SIZING = "SIZING"
    REVIEW_SIZING = "REVIEW_SIZING"
    APPLYING_DESIGN = "APPLYING_DESIGN"
    DESIGN_APPROVED = "DESIGN_APPROVED"
    EXPORTING = "EXPORTING"
    EXPORTED = "EXPORTED"


class StageStateLike(Protocol):
    @property
    def status(self) -> str: ...
    @property
    def draft_plan_id(self) -> str | None: ...
    @property
    def draft_version(self) -> int | None: ...
    @property
    def approved_plan_id(self) -> str | None: ...
    @property
    def approved_version(self) -> int | None: ...


# Phase khi stage là stage hoạt động sớm nhất chưa approved, theo status của nó.
# Cột "waiting" là phase khi stage chưa bắt đầu (stage trước vừa được duyệt).
_PHASES: dict[Stage, dict[str, Phase]] = {
    Stage.QUESTIONNAIRE: {
        "waiting": Phase.IFC_LOADED,
        "working": Phase.QUESTIONNAIRE,
        "review": Phase.QUESTIONNAIRE,
        "applying": Phase.QUESTIONNAIRE,
    },
    Stage.DEVICES: {
        "waiting": Phase.QUESTIONNAIRE,
        "working": Phase.PLACING_DEVICES,
        "review": Phase.REVIEW_DEVICES,
        "applying": Phase.APPLYING_DEVICES,
    },
    Stage.PANELS: {
        "waiting": Phase.DEVICES_APPROVED,
        "working": Phase.PLACING_PANELS,
        "review": Phase.REVIEW_PANELS,
        "applying": Phase.APPLYING_PANELS,
    },
    Stage.ROUTING: {
        "waiting": Phase.PANELS_APPROVED,
        "working": Phase.ROUTING,
        "review": Phase.REVIEW_ROUTING,
        "applying": Phase.REVIEW_ROUTING,  # duyệt routing chỉ ghi DB
    },
    Stage.SIZING: {
        "waiting": Phase.ROUTING_APPROVED,
        "working": Phase.SIZING,
        "review": Phase.REVIEW_SIZING,
        "applying": Phase.APPLYING_DESIGN,
    },
    Stage.EXPORT: {
        "waiting": Phase.DESIGN_APPROVED,
        "working": Phase.EXPORTING,
        "review": Phase.EXPORTING,
        "applying": Phase.EXPORTING,
    },
}
_STATUS_GROUP = {
    StageStatus.NOT_STARTED: "waiting",
    StageStatus.RUNNING: "working",
    StageStatus.STALE: "working",
    StageStatus.FAILED: "working",
    StageStatus.IN_REVIEW: "review",
    StageStatus.APPLYING: "applying",
}


def derive_phase(stage_states: Mapping[Stage, StageStateLike]) -> Phase:
    """Phase = trạng thái của stage hoạt động sớm nhất chưa ``approved`` (§3.2)."""
    for stage in STAGE_ORDER:
        state = stage_states.get(stage)
        status = StageStatus(state.status) if state is not None else StageStatus.NOT_STARTED
        if status != StageStatus.APPROVED:
            return _PHASES[stage][_STATUS_GROUP[status]]
    return Phase.EXPORTED


# --- §3.4 Bảng transition --------------------------------------------------------


class Action(StrEnum):
    RUN_STAGE = "run_stage"
    MODIFY_DRAFT = "modify_draft"
    APPROVE = "approve"
    REOPEN = "reopen"
    RECONCILE = "reconcile"
    ACCEPT_PROPOSAL = "accept_proposal"
    EXPORT = "export"
    CANCEL = "cancel"


class TransitionError(StoreConflict):
    """Hành động không hợp lệ ở trạng thái hiện tại. API trả 409 với ``code``."""

    def __init__(self, message: str, *, code: str = ErrorCode.INVALID_TRANSITION, **details: Any):
        super().__init__(code, message, details)


@dataclass(frozen=True)
class TransitionRule:
    allowed: frozenset[StageStatus]  # status hợp lệ của stage đích
    upstream_approved: bool = False  # mọi stage trước phải APPROVED
    requires_approved_revision: bool = False  # stage phải từng được duyệt
    match_draft: bool = False  # plan_id/version phải là draft hiện tại


_RUNNABLE = frozenset(
    {StageStatus.NOT_STARTED, StageStatus.IN_REVIEW, StageStatus.STALE, StageStatus.FAILED}
)
_NOT_BUSY = frozenset(StageStatus) - {StageStatus.RUNNING, StageStatus.APPLYING}

TRANSITIONS: Mapping[Action, TransitionRule] = {
    Action.RUN_STAGE: TransitionRule(_RUNNABLE, upstream_approved=True),
    Action.MODIFY_DRAFT: TransitionRule(frozenset({StageStatus.IN_REVIEW}), match_draft=True),
    # APPLYING được phép để gọi lại approve sau crash (idempotent).
    Action.APPROVE: TransitionRule(
        frozenset({StageStatus.IN_REVIEW, StageStatus.APPLYING}), match_draft=True
    ),
    Action.REOPEN: TransitionRule(_NOT_BUSY, requires_approved_revision=True),
    Action.RECONCILE: TransitionRule(frozenset({StageStatus.STALE}), upstream_approved=True),
    Action.ACCEPT_PROPOSAL: TransitionRule(_NOT_BUSY, requires_approved_revision=True),
    Action.EXPORT: TransitionRule(_NOT_BUSY, upstream_approved=True),
    Action.CANCEL: TransitionRule(frozenset({StageStatus.RUNNING})),
}


def check_transition(
    action: Action,
    stage: Stage,
    states: Mapping[Stage, StageStateLike],
    *,
    plan_id: str | None = None,
    version: int | None = None,
    proposal_status: str | None = None,
) -> None:
    """Raise ``TransitionError`` nếu ``action`` trên ``stage`` vi phạm bảng §3.4."""
    rule = TRANSITIONS[action]
    state = states[stage]
    status = StageStatus(state.status)
    if action is Action.ACCEPT_PROPOSAL and proposal_status != "pending":
        raise TransitionError("Chỉ chấp nhận được proposal đang chờ", reason="proposal_not_pending")
    if rule.upstream_approved:
        index = STAGE_ORDER.index(stage)
        pending = [str(s) for s in STAGE_ORDER[:index] if states[s].status != StageStatus.APPROVED]
        if pending:
            raise TransitionError(
                f"{action}({stage}): stage trước chưa được duyệt: {pending}",
                reason="upstream_not_approved",
                stages=pending,
            )
    if rule.requires_approved_revision and state.approved_version is None:
        raise TransitionError(
            f"{action}({stage}): stage chưa từng được duyệt", reason="never_approved"
        )
    if status not in rule.allowed:
        raise TransitionError(
            f"{action}({stage}) không hợp lệ khi stage đang '{status}'",
            reason="invalid_status",
            status=str(status),
        )
    if rule.match_draft and plan_id is not None and version is not None:
        if status is StageStatus.APPLYING:
            expected = (state.approved_plan_id, state.approved_version)
        else:
            expected = (state.draft_plan_id, state.draft_version)
        if (str(plan_id), int(version)) != (str(expected[0]), expected[1]):
            raise TransitionError(
                f"{action}({stage}): plan/version không phải bản hiện tại",
                code=ErrorCode.VERSION_CONFLICT,
                reason="not_current_draft",
                current_version=expected[1],
            )
