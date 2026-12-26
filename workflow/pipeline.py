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
    "bundle_status",
    "current_stage",
    "derive_phase",
    "source_status",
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

# draft_get_form (M25): chỉ đọc, ô sửa được và lựa chọn hợp lệ của một phần tử, mọi stage.
COMMON_TOOLS = frozenset({"pipeline_get_status", "pipeline_propose_change", "draft_get_form"})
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
        "playbook_get_mounting_rule",  # F010: cao độ lắp đặt theo loại thiết bị
    }
)
# Tool chưa được đăng ký (feature sau) vẫn có tên ở đây; ToolRegistry.subset() bỏ qua tên
# chưa có trong registry.
TOOLSETS: Mapping[Stage, frozenset[str]] = {
    Stage.QUESTIONNAIRE: frozenset(),  # stage của kỹ sư, không chạy Agent
    # M12: bốn engine đặt toàn bộ thiết bị trong một lượt; M25: host AI sửa được mọi phần tử của draft.
    Stage.DEVICES: COMMON_TOOLS
    | {
        "placement_get_draft",
        "placement_modify_draft",
        "ifc_get_placement_context",
    },
    # M20: engine dựng cả phương án; host AI đọc, giải thích và sửa.
    # Tool hàm thuần cũ (panel_suggest_topology, panel_save_draft...) vẫn đăng ký cho API/test.
    Stage.PANELS: COMMON_TOOLS
    | {
        "panel_get_draft",
        "panel_modify_draft",
    },
    # M22: engine chọn trục, đi tuyến cả phương án; host AI đọc, giải thích, sửa, đặt trục (M25). Tool hàm thuần cũ vẫn đăng ký cho API/test.
    Stage.ROUTING: COMMON_TOOLS
    | {
        "routing_get_draft",
        "routing_modify_draft",
        "routing_place_riser",
    },
    # SizingRunner tính đủ; host AI đọc, giải thích, chọn catalog (M25).
    Stage.SIZING: COMMON_TOOLS
    | {
        "sizing_get_draft",
        "sizing_explain_entity",
        "sizing_modify_draft",
    },
    Stage.EXPORT: frozenset(),  # system
}

# Toolset riêng khi đối soát (§7.2); stage không có ở đây dùng TOOLSETS.
RECONCILE_TOOLSETS: Mapping[Stage, frozenset[str]] = {}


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
    IN_REVIEW = "in_review"  # có bản nháp: sửa được, stage sau đọc được (docs/agent-flow.md §2)
    APPLYING = "applying"  # đang ghi layer IFC / artifact sau khi duyệt
    APPROVED = "approved"
    STALE = "stale"  # cần cập nhật: bản nháp ghim version cũ của stage trước; vẫn sửa được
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
    AGREE = "agree"  # M33: "Đồng ý, đi tiếp", không khóa gì
    PLACE_MAIN_PANEL = "place_main_panel"  # M20: kỹ sư đặt tủ tổng trước khi chạy panels


class TransitionError(StoreConflict):
    """Hành động không hợp lệ ở trạng thái hiện tại. API trả 409 với ``code``."""

    def __init__(self, message: str, *, code: str = ErrorCode.INVALID_TRANSITION, **details: Any):
        super().__init__(code, message, details)


@dataclass(frozen=True)
class TransitionRule:
    allowed: frozenset[StageStatus]  # status hợp lệ của stage đích
    upstream_draft: bool = False  # bảng hỏi đã nộp, mọi stage trước có bản nháp và không bận
    upstream_approved: bool = False  # mọi stage trước phải APPROVED (chỉ còn cho export, tới M38)
    requires_draft: bool = False  # stage phải có bản nháp
    requires_approved_revision: bool = False  # stage phải từng được duyệt
    match_draft: bool = False  # plan_id/version phải là draft hiện tại


_NOT_BUSY = frozenset(StageStatus) - {StageStatus.RUNNING, StageStatus.APPLYING}

TRANSITIONS: Mapping[Action, TransitionRule] = {
    Action.RUN_STAGE: TransitionRule(_NOT_BUSY, upstream_draft=True),
    Action.MODIFY_DRAFT: TransitionRule(_NOT_BUSY, requires_draft=True, match_draft=True),
    # APPLYING được phép để gọi lại approve sau crash (idempotent).
    Action.APPROVE: TransitionRule(
        frozenset({StageStatus.IN_REVIEW, StageStatus.APPLYING}), match_draft=True
    ),
    Action.REOPEN: TransitionRule(_NOT_BUSY, requires_approved_revision=True),
    Action.RECONCILE: TransitionRule(frozenset({StageStatus.STALE}), upstream_draft=True),
    Action.ACCEPT_PROPOSAL: TransitionRule(_NOT_BUSY, requires_approved_revision=True),
    Action.EXPORT: TransitionRule(_NOT_BUSY, upstream_approved=True),
    Action.CANCEL: TransitionRule(frozenset({StageStatus.RUNNING})),
    Action.AGREE: TransitionRule(_NOT_BUSY, requires_draft=True, match_draft=True),
    Action.PLACE_MAIN_PANEL: TransitionRule(_NOT_BUSY, upstream_draft=True),
}


def _check_upstream_draft(
    action: Action, stage: Stage, states: Mapping[Stage, StageStateLike]
) -> None:
    """Stage sau đọc bản nháp hiện tại của stage trước, không đợi duyệt (docs/agent-flow.md §2.3)."""
    if states[Stage.QUESTIONNAIRE].status != StageStatus.APPROVED:
        raise TransitionError(
            f"{action}({stage}): chưa nộp bảng hỏi",
            reason="questionnaire_missing",
            stages=[str(Stage.QUESTIONNAIRE)],
        )
    earlier = [s for s in STAGE_ORDER[: STAGE_ORDER.index(stage)] if s in DESIGN_STAGES]
    missing = [str(s) for s in earlier if states[s].draft_version is None]
    if missing:
        raise TransitionError(
            f"{action}({stage}): chưa có bản nháp của {missing}; hãy chạy {missing[0]} trước",
            reason="upstream_missing",
            stages=missing,
        )
    busy = [
        str(s) for s in earlier if states[s].status in (StageStatus.RUNNING, StageStatus.APPLYING)
    ]
    if busy:
        raise TransitionError(
            f"{action}({stage}): stage trước đang chạy: {busy}",
            reason="upstream_busy",
            stages=busy,
        )


# --- version nguồn (docs/agent-flow.md §3) ----------------------------------------

DESIGN_STAGES: tuple[Stage, ...] = (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING)
# Stage trước mà revision của mỗi stage ghim trong ``source_refs.upstream``.
UPSTREAM: Mapping[Stage, tuple[Stage, ...]] = {
    Stage.DEVICES: (),
    Stage.PANELS: (Stage.DEVICES,),
    Stage.ROUTING: (Stage.DEVICES, Stage.PANELS),
    Stage.SIZING: (Stage.PANELS, Stage.ROUTING),
    Stage.EXPORT: DESIGN_STAGES,
}


def source_status(
    states: Mapping[Stage, StageStateLike],
    sources: Mapping[Stage, Mapping[str, Any]],
    *,
    model_revision: str | None,
    questionnaire_revision: int | None,
    playbook_revision: str | None = None,
) -> dict[Stage, dict[str, Any] | None]:
    """Stage nào còn ghim nguồn cũ. ``sources``: ``source_refs`` của bản nháp hiện tại.

    Giá trị ``None`` = khớp; dict = ``stale_reason``. Stage thiếu trong kết quả: chưa có bản nháp,
    hoặc revision cũ không ghi đủ nguồn nên không kết luận được (giữ nguyên trạng thái đang có).
    Stage trước cần cập nhật thì stage sau cũng cần cập nhật. ``playbook_revision``: playbook của
    lượt engine gần nhất; stage tính trên playbook khác phải tính lại, trừ stage đã duyệt.
    """
    result: dict[Stage, dict[str, Any] | None] = {}
    for stage, upstream in UPSTREAM.items():
        refs = sources.get(stage)
        if refs is None or states[stage].draft_version is None:
            continue
        pinned = {ref["stage"]: int(ref["version"]) for ref in refs.get("upstream") or []}
        reason: dict[str, Any] | None = None
        unknown = any(str(s) not in pinned for s in upstream)
        if model_revision is not None and refs.get("model_revision") != model_revision:
            reason = {"changed_stage": "model", "revision": model_revision}
        elif questionnaire_revision is not None:
            used = refs.get("questionnaire_revision")
            if used is None:
                unknown = True
            elif int(used) != questionnaire_revision:
                reason = {"changed_stage": "questionnaire", "revision": questionnaire_revision}
        if (
            reason is None
            and playbook_revision is not None
            and states[stage].status != StageStatus.APPROVED
            and refs.get("playbook_revision") != playbook_revision
        ):
            reason = {"changed_stage": "playbook", "revision": playbook_revision}
        if reason is None:
            for source in upstream:
                current = states[source].draft_version
                if str(source) in pinned and pinned[str(source)] != current:
                    reason = {"changed_stage": str(source), "version": current}
                elif result.get(source) is not None:
                    reason = {"changed_stage": str(source), "version": current, "indirect": True}
                if reason is not None:
                    break
        if reason is not None or not unknown:
            result[stage] = reason
    return result


def bundle_status(
    states: Mapping[Stage, StageStateLike],
    heads: Mapping[Stage, Mapping[str, Any]],
    *,
    model_revision: str | None,
    questionnaire_revision: int | None,
    playbook_revision: str | None = None,
) -> dict[str, Any]:
    """Bộ bốn bản nháp hiện tại có khớp nhau và đủ điều kiện duyệt cuối không (§3.2, §3.4).

    ``heads``: dòng revision (không cần payload) của đúng ``draft_version`` mỗi stage. ``blockers`` là
    lý do chưa duyệt cuối được; không lý do nào ở đây chặn việc chạy, sửa hay đi tiếp.
    """
    found = source_status(
        states,
        {stage: row.get("source_refs") or {} for stage, row in heads.items()},
        model_revision=model_revision,
        questionnaire_revision=questionnaire_revision,
        playbook_revision=playbook_revision,
    )
    stages, blockers = [], []
    for stage in DESIGN_STAGES:
        state, row = states[stage], heads.get(stage)
        entry: dict[str, Any] = {
            "stage": str(stage),
            "plan_id": None if row is None else str(row["plan_id"]),
            "version": state.draft_version,
            "payload_hash": None if row is None else row["payload_hash"],
            "needs_update": None,
            "errors": 0,
            "warnings": 0,
        }
        stages.append(entry)
        if row is None:
            blockers.append({"stage": str(stage), "reason": "no_draft"})
            continue
        if state.status in (StageStatus.RUNNING, StageStatus.APPLYING):
            blockers.append({"stage": str(stage), "reason": "busy"})
        # Thiếu trong kết quả = revision cũ không ghi đủ nguồn: không chứng minh được là khớp.
        entry["needs_update"] = found.get(stage, {"changed_stage": "unknown"})
        if entry["needs_update"] is not None:
            blockers.append({"stage": str(stage), "reason": "needs_update"})
        validation = row.get("validation") or {}
        issues = validation.get("issues") or []
        entry["errors"] = sum(i.get("severity") == "error" for i in issues)
        entry["warnings"] = sum(i.get("severity") == "warning" for i in issues)
        if validation.get("valid") is not True:
            blockers.append({"stage": str(stage), "reason": "validation_invalid"})
    return {
        "stages": stages,
        "consistent": all(s["version"] and s["needs_update"] is None for s in stages),
        "blockers": blockers,
        "can_finalize": not blockers,
    }


def current_stage(states: Mapping[Stage, StageStateLike], stored: str | None) -> Stage:
    """Phase đang làm: giá trị đã ghi, hoặc suy ra cho project cũ (stage đầu tiên chưa có bản nháp)."""
    if states[Stage.QUESTIONNAIRE].status != StageStatus.APPROVED:
        return Stage.QUESTIONNAIRE
    if stored is not None and stored != Stage.QUESTIONNAIRE:
        return Stage(stored)
    return next((s for s in DESIGN_STAGES if states[s].draft_version is None), Stage.SIZING)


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
    if rule.upstream_draft:
        _check_upstream_draft(action, stage, states)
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
    if rule.requires_draft and state.draft_version is None:
        raise TransitionError(
            f"{action}({stage}): stage chưa có bản nháp (đang '{status}')", reason="no_draft"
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
