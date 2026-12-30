"""Tool cho host AI qua MCP (M01 chỉ đọc, M02 phiên stage; docs/mcp-architecture.md §4, §5).

Khác ``ToolRegistry`` dựng theo lượt chạy (``workflow/runtime*.py``, tham số bind sẵn), registry ở
đây **cố định** và mọi tool theo project nhận ``project_id`` tường minh: host có thể giữ danh sách
tool cũ, nên không ẩn/hiện tool theo stage. Server kiểm tra project tồn tại ở mọi lần gọi; project
không tồn tại trả ``ToolResult`` lỗi ``INVALID_TOOL_CALL`` (không phải stack trace).

``mcp_server/`` chỉ chuyển đổi registry này sang tool MCP (``mcp_server/adapter.py``).

M02: ``stage_start``/``stage_submit``/``stage_cancel`` gọi phiên stage của ``Orchestrator`` (lưu ở
Supabase, không ở RAM). Tool của stage chỉ chạy khi có phiên mở và tool thuộc ``toolset_for(stage,
reconcile)``; ngoài phiên trả lỗi có mã kèm việc cần làm, danh sách tool không đổi.

M03: tool của stage ``devices`` (``placement_get_draft``, ``placement_modify_draft``,
``ifc_get_placement_context``) dùng ``PlacementService`` đã ghim theo draft (cache chung với brief và
Workbench-editor trong cùng tiến trình).

M25 (quyết định người dùng 2026-12-23): host sửa được mọi phần tử kỹ sư sửa được, qua cùng editor với
Workbench (``*_modify_draft``, ``panel_place_main``, ``routing_place_riser``; ``draft_get_form`` cho biết
ô nhập và lựa chọn hợp lệ). Host luôn sửa với ``actor="agent"`` (không có tham số để đổi): không đụng
trường kỹ sư đã khóa. M40: ``basis`` cho biết host tự chỉnh (chỉ giai đoạn đang làm, không khóa) hay kỹ sư
yêu cầu (mọi giai đoạn, thành khóa của kỹ sư, kèm câu trích ``request_quote`` mà server không kiểm được).

M05, M06: engine dựng cả phương án ``panels``, ``routing``, ``sizing`` trong ``stage_start``. Tool đọc
(``*_get_draft``) không mở IFC.

M04: bảng hỏi qua chat (``questionnaire_get_template``, ``questionnaire_save_draft``) không cần phiên
stage. Host chỉ thấy chỗ chưa điền sẵn từ IFC và chỉ lưu **nháp** (``questionnaire_drafts``); kỹ sư
kiểm tra và nộp ở Workbench. Không có tool nộp.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable, Coroutine, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal, TypeVar
from uuid import UUID

from config.settings import Settings
from contracts.changes import DesignChangeSet, EditRequest
from contracts.common import (
    DraftOperation,
    ErrorCode,
    GetDraftOutput,
    Issue,
    Page,
    Severity,
    Stage,
    ToolResult,
    ValidationReport,
)
from contracts.panels import PlaceMainPanelInput
from contracts.pipeline import (
    PipelineStatusOutput,
    ProjectSummary,
    StageCloseOutput,
    StageSessionView,
    StageStartOutput,
    WorkbenchLink,
)
from contracts.placement import PlacedDevice
from contracts.playbook import ObjectRule
from contracts.project import BuildingSummary, Space, Storey
from contracts.proposals import Proposal
from contracts.questionnaire import (
    NOTE_QUESTION_PREFIX,
    STATUS_QUESTION_PREFIX,
    Answer,
    ModelInventory,
    QuestionnaireDraftSaveOutput,
    QuestionnaireHostView,
    QuestionnaireTemplateInput,
)
from contracts.review import ReviewFinding
from contracts.routing import PlaceRiserInput
from contracts.views import DesignView
from database.artifact_store import ArtifactStore
from database.errors import StoreConflict, VersionConflict
from database.project_store import ProjectStore
from database.questionnaire_store import QuestionnaireStore
from database.stage_session_store import StageSession
from database.supabase_client import get_supabase_client
from ifc_engine.inventory import read_inventory
from tools.common.pipeline_tools import PipelineTools
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase0.questionnaire_drafts import (
    answer_map,
    draft_is_current,
    host_view,
    parse_draft,
    save_answers,
)
from tools.phase0.questionnaire_get_template import questionnaire_get_template
from tools.phase1.outlet_check import outlet_check
from tools.phase1.placement_context import PlacementContextTools
from tools.phase1.placement_drafts import PlacementService
from tools.phase2.panel_drafts import panel_draft_page
from tools.phase2.panel_sld import sld_file_id
from tools.phase3.routing_drafts import routing_draft_page
from tools.phase3.routing_tools import blocked
from tools.phase3.sizing_drafts import SizingBlocked, sizing_draft_page
from tools.registry import ToolRegistry, is_forbidden_agent_tool
from tools.views.design_view import STAGES as VIEW_STAGES
from tools.views.design_view import (
    build_design_view,
    circuit_index,
    device_items,
    panel_items,
    route_lines,
    view_rooms,
)
from tools.views.room_view import RoomScene, build_scene, draw_room, versions_of
from workflow.assembly import Runtime, build_runtime
from workflow.change_list import entity_names
from workflow.floor_plan_cache import storey_elements
from workflow.issue_guides import guides_for, guides_of
from workflow.pipeline import StageStatus, TransitionError, toolset_for
from workflow.proposals import ProposalService
from workflow.review import ReviewService
from workflow.runtime import DevicesEditor, PlacementBackend
from workflow.stage_briefs import StageBriefs

log = logging.getLogger(__name__)

T = TypeVar("T")

SessionStage = Literal["devices", "panels", "routing", "sizing"]
AgentBasis = Literal["own_initiative", "engineer_request"]

# Việc cần làm theo ``reason`` của lỗi chuyển trạng thái (host đọc và làm theo).
NEXT_STEP: dict[str, str] = {
    "no_open_session": "Gọi stage_start(project_id, stage) để mở phiên trước.",
    "tool_not_in_stage": "Tool này không thuộc stage đang mở; xem danh sách tools trong kết quả stage_start.",
    "ambiguous_session": "Có nhiều phiên đang mở; nhờ kỹ sư hủy phiên thừa ở Workbench.",
    "no_runner": "Stage này chưa chạy được qua phiên.",
    "main_panel_missing": "Hỏi kỹ sư vị trí rồi đặt tủ tổng bằng panel_place_main, hoặc nhờ kỹ sư đặt trên mặt bằng ở Workbench; sau đó gọi lại stage_start.",
    "questionnaire_missing": "Bảng hỏi chưa nộp: hỏi kỹ sư, lưu nháp bằng questionnaire_save_draft rồi nhờ kỹ sư nộp ở Workbench.",
    "upstream_missing": "Stage trước chưa có bản nháp: gọi stage_start cho stage đầu tiên trong danh sách thiếu.",
    "upstream_busy": "Stage trước đang chạy: chờ xong, hoặc nộp hay hủy phiên của nó, rồi thử lại.",
    "earlier_stage": "Kỹ sư đã yêu cầu đúng việc này trong chat thì gọi lại với basis='engineer_request' và request_quote; không thì nêu đề xuất và chờ kỹ sư trả lời.",
    "earlier_stage_point": "Tủ tổng: sửa x_m, y_m trong form của tủ bằng panel_modify_draft để tạo thẻ. Trục đứng: chọn riser_id có sẵn bằng routing_modify_draft để tạo thẻ, hoặc nhờ kỹ sư đặt trên mặt bằng.",
    "already_kept": "Không nêu lại; hỏi kỹ sư nếu vẫn thấy cần.",
    "stage_busy": "Nộp hoặc hủy phiên đang mở, hoặc chờ chạy xong, rồi thử lại.",
    "devices_outdated": "Gọi stage_start(project_id, 'devices', reconcile=true), nộp phiên, rồi gọi lại design_recompute.",
    "needs_update": "Gọi design_recompute rồi thử lại.",
    "no_draft": "Stage chưa có bản nháp: gọi stage_start(project_id, stage).",
    "circuits_missing": "Panels mới có tủ tổng, chưa chia mạch: gọi stage_start(project_id, 'panels') trước.",
    "invalid_status": "Gọi pipeline_get_status để xem trạng thái hiện tại.",
    "stage_status_changed": "Trạng thái vừa bị đổi ở nơi khác; gọi pipeline_get_status rồi thử lại.",
    "no_questionnaire": "Nhờ kỹ sư nộp bảng hỏi ở Workbench trước.",
}

# Tool chỉ đọc (annotation ``readOnlyHint=true``); tool khác được coi là tool ghi.
READ_ONLY_TOOLS = frozenset(
    {
        "project_list",
        "workbench_open",
        "pipeline_get_status",
        "ifc_get_building_summary",
        "ifc_get_spaces",
        "placement_get_draft",
        "ifc_get_placement_context",
        "routing_get_draft",
        "sizing_get_draft",
        "sizing_explain_entity",
        "questionnaire_get_template",
        "panel_get_draft",
        "design_view",
        "draft_get_form",
        "design_changes",
        "design_review",
        "issue_guide",
    }
)
# Tool chỉ đọc riêng của lõi agent trong Workbench, không có ở MCP (M59).
ROOM_VIEW = "room_view"
MAX_ROOMS = 40  # phòng kê sẵn cho lõi agent; nhà nhiều hơn thì đọc tiếp bằng ifc_get_spaces
MAX_ROOM_NAME_CHARS = 60
# Tool sửa draft chạy được khi stage có bản nháp mà không có phiên (docs/mcp-architecture.md §4).
MODIFY_IN_REVIEW = frozenset(
    {
        "placement_modify_draft",
        "panel_modify_draft",
        "routing_modify_draft",
        "routing_place_riser",
        "sizing_modify_draft",
    }
)

MAX_ISSUES = 20  # issue lỗi/cảnh báo trả về mỗi lần; còn lại chỉ đếm
MAX_CHANGE_SETS = 20
MAX_CHANGES = 40  # thay đổi nêu trong một đợt; còn lại chỉ đếm
MAX_GUIDE_CODES = 10  # mã lỗi mỗi lần issue_guide
MAX_DRAFT_ANSWERS = 200  # câu trả lời mỗi lần questionnaire_save_draft


# Mã tin nhắn của kỹ sư do lõi agent đặt quanh một lời gọi (§5.3). Không phải tham số tool: model và host
# MCP không thấy và không khai được.
engineer_message: ContextVar[str | None] = ContextVar("engineer_message", default=None)


def edit_request(basis: AgentBasis, request_quote: str | None) -> EditRequest:
    return EditRequest(
        basis=basis,
        request_quote=request_quote,
        request_message_id=engineer_message.get() if basis == "engineer_request" else None,
    )


def _point_needs_card() -> TransitionError:
    return TransitionError(
        "Sửa giai đoạn trước phải qua thẻ đề xuất; tool này lưu thẳng nên không dùng được",
        code=ErrorCode.PROPOSAL_REQUIRED,
        reason="earlier_stage_point",
    )


def compact_issues(issues: list[Issue]) -> list[dict[str, Any]]:
    """Lỗi và cảnh báo (bỏ ``info``), tối đa ``MAX_ISSUES``, chỉ mã, mức, thực thể và lời."""
    kept = [i for i in issues if i.severity in (Severity.ERROR, Severity.WARNING)]
    kept.sort(key=lambda i: i.severity != Severity.ERROR)
    return [
        {
            "code": str(i.code),
            "severity": str(i.severity),
            "entity_id": i.entity_id,
            "message": i.message,
        }
        for i in kept[:MAX_ISSUES]
    ]


def compact_change_set(found: DesignChangeSet) -> dict[str, Any]:
    """Một đợt thay đổi cho host: bỏ đường đi (dài), giữ giá trị trước/sau và nguyên nhân."""
    return {
        "change_set_id": found.change_set_id,
        "actor": found.actor,
        "basis": found.basis,
        "request_quote": found.request_quote,
        "undone": found.undone,
        "created_at": found.created_at,
        "versions": {str(s): v.after for s, v in found.versions.items()},
        "total_changes": len(found.changes),
        "changes": [
            {
                "stage": str(c.stage),
                "entity_type": c.entity_type,
                "entity_id": c.entity_id,
                "label": c.label,
                "kind": c.kind,
                "fields": [
                    {"path": f.path}
                    if f.path == "path"
                    else {"path": f.path, "before": f.before, "after": f.after}
                    for f in c.fields
                ],
                "reason": c.reason,
            }
            for c in found.changes[:MAX_CHANGES]
        ],
    }


def compact_proposal(found: Proposal) -> dict[str, Any]:
    """Đề xuất cho host: vấn đề, thay đổi, số trước/sau; bỏ thao tác và danh sách thay đổi dài."""
    return {
        "proposal_id": found.proposal_id,
        "problem": {
            "code": found.problem.code,
            "severity": found.problem.severity,
            "message": found.problem.message,
            "data": found.problem.data,
        },
        "change": found.summary,
        "target_stage": str(found.target_stage),
        "metrics": [m.model_dump(mode="json") for m in found.dry_run.metrics],
        "resolved_issues": [i.message for i in found.dry_run.resolved_issues[:5]],
        "new_warnings": [i.message for i in found.dry_run.new_issues[:5]],
        "other_changes": sum(c.cause != "direct" for c in found.dry_run.changes),
    }


def issue_counts(issues: list[Issue]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for issue in issues:
        key = f"{issue.severity}:{issue.code}"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def compact_device(device: PlacedDevice) -> dict[str, Any]:
    """Một dòng thiết bị gọn cho host: id, loại, tên, phòng, vị trí (m), trường khóa."""
    row: dict[str, Any] = {
        "device_id": device.device_id,
        "device_type": device.device_type,
        "name": device.name,
        "space_id": device.space_id,
        "position_m": {
            axis: round(getattr(device.position_m, axis), 3) for axis in ("x", "y", "z")
        },
        "mounting_height_m": round(device.mounting_height_m, 3),
    }
    if device.controls_device_ids:
        row["controls_device_ids"] = device.controls_device_ids
    if device.linked_device_ids:
        row["linked_device_ids"] = device.linked_device_ids
    if device.meta.locked_fields:
        row["locked_fields"] = device.meta.locked_fields
    if device.meta.agent_locked_fields:
        row["agent_locked_fields"] = device.meta.agent_locked_fields
    return row


def create_backend(settings: Settings) -> PlacementBackend:
    """Backend Supabase cho MCP server (cùng cấu hình với Workbench ``api/app.py``)."""
    if not settings.supabase_server_key_configured:
        raise ValueError(
            "SUPABASE_KEY phải là server key (sb_secret_ hoặc service_role); "
            "key publishable/anon không chạy được backend."
        )
    client = get_supabase_client(settings)
    return PlacementBackend(settings, client, QuestionnaireStore(client))


def project_error(project_id: str, message: str) -> ToolResult[Any]:
    return ToolResult[Any](
        status="error",
        issues=[
            Issue(
                code=ErrorCode.INVALID_TOOL_CALL,
                severity=Severity.ERROR,
                message=message,
                entity_type="project",
                entity_id=project_id,
            )
        ],
    )


def _rules_key(rules: list[ObjectRule]) -> str:
    text = json.dumps([rule.model_dump(mode="json") for rule in rules], sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stage_error(stage: str, error: StoreConflict) -> ToolResult[Any]:
    """Lỗi chuyển trạng thái/phiên → ``ToolResult`` có mã và việc cần làm (không phải stack trace)."""
    details = {k: v for k, v in error.details.items() if isinstance(v, str | int | bool | None)}
    hint = NEXT_STEP.get(str(details.get("reason")), "")
    message = f"{error} {hint}".strip() if hint and hint not in str(error) else str(error)
    return ToolResult[Any](
        status="error",
        issues=[
            Issue(
                code=error.code,
                severity=Severity.ERROR,
                message=message,
                entity_type="stage",
                entity_id=stage,
                data=details,
            )
        ],
    )


class _LoopThread:
    """Một event loop cố định cho ``Orchestrator`` (khóa asyncio theo project gắn với một loop);
    tool được gọi từ thread của adapter MCP."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(
            target=self.loop.run_forever, name="host-tools-loop", daemon=True
        )
        self.thread.start()

    def run(self, coro: Coroutine[Any, Any, T]) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()


class _BorrowedLoop(_LoopThread):
    """Loop của Workbench: agent và API dùng chung ``Orchestrator``, nên khóa phải nằm trên một loop.
    Chỉ gọi tool từ luồng khác, không bao giờ từ chính loop này."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop


def draft_version(result: dict[str, Any], stage: str) -> int | None:
    """``draft_version`` của ``stage`` trong ``state`` mà Orchestrator trả sau khi đóng phiên."""
    for row in (result.get("state") or {}).get("stages", []):
        if row.get("stage") == stage:
            version = row.get("draft_version")
            return None if version is None else int(version)
    return None


class HostTools:
    """Tool chỉ đọc của M01, phiên stage của M02 và tool stage ``devices`` của M03 trên một
    ``PlacementBackend``."""

    MAX_MODELS = 3  # IfcInspection giữ model ifcopenshell trong RAM; cache tái tạo được

    def __init__(
        self,
        backend: PlacementBackend,
        settings: Settings,
        *,
        runtime: Runtime | None = None,
        briefs: Callable[[str, StageSession], dict[str, Any]] | None = None,
        earlier_edits_as_cards: bool = False,
    ):
        """``earlier_edits_as_cards``: lõi agent của Workbench sửa giai đoạn trước thì chỉ hiện thẻ, kỹ sư
        bấm Đồng ý mới lưu (§5.3). MCP không bật."""
        if backend.projects is None or backend.revisions is None or backend.proposals is None:
            raise ValueError("HostTools cần backend có ProjectStore, RevisionStore, ProposalStore")
        self.backend, self.settings = backend, settings
        self.earlier_edits_as_cards = earlier_edits_as_cards
        self.projects: ProjectStore = backend.projects
        self.runtime = runtime or build_runtime(backend)
        self.orchestrator = self.runtime.orchestrator
        self.briefs = briefs or StageBriefs(backend, self.runtime).brief
        self._loop: _LoopThread | None = None
        self._guard = threading.Lock()
        self._models: OrderedDict[tuple[str, ...], tuple[IfcInspection, threading.RLock]] = (
            OrderedDict()
        )
        # (project_id, model_revision) → kiểm kê IFC để điền sẵn phiếu (cache tái tạo được)
        self._inventories: OrderedDict[tuple[str, str], ModelInventory] = OrderedDict()

    def use_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._guard:
            self._loop = _BorrowedLoop(loop)

    def _run(self, coro: Coroutine[Any, Any, T]) -> T:
        with self._guard:
            if self._loop is None:
                self._loop = _LoopThread()
        return self._loop.run(coro)

    # --- kiểm tra project ------------------------------------------------------------------

    def _project(self, project_id: str) -> dict[str, Any] | None:
        """Dòng ``projects``; ``None`` khi ``project_id`` sai dạng UUID hoặc không tồn tại."""
        try:
            UUID(project_id)
        except ValueError:
            return None
        try:
            return self.projects.get_project(project_id)
        except KeyError:
            return None

    def _with_project(
        self, project_id: str, read: Callable[[], ToolResult[T]]
    ) -> ToolResult[T] | ToolResult[Any]:
        if self._project(project_id) is None:
            return project_error(
                project_id,
                f"project_id không tồn tại: {project_id}. Gọi project_list để lấy project_id đúng.",
            )
        try:
            return read()
        except KeyError as error:
            if error.args and str(error.args[0]) == project_id:
                return project_error(
                    project_id,
                    "Project chưa có trạng thái (chưa tải xong IFC kiến trúc). "
                    "Nhờ kỹ sư tải IFC ở Workbench (workbench_open).",
                )
            raise

    # --- IFC -------------------------------------------------------------------------------

    @contextmanager
    def _inspection(self, project_id: str) -> Iterator[IfcInspection]:
        """``IfcInspection`` của IFC kiến trúc đã ghim, giữ khóa (ifcopenshell không an toàn đa luồng)."""
        state = self.backend.runtime_state(project_id)
        playbook = self.backend.playbook
        rules = playbook.object_rules() if playbook is not None else []
        key = (
            project_id,
            str(state["architecture_file_id"]),
            str(state["model_revision"]),
            _rules_key(rules),
        )
        with self._guard:
            found = self._models.get(key)
            if found is None:
                inspection = IfcInspection(
                    state["architecture_path"], state["model_revision"], rules
                )
                found = (inspection, threading.RLock())
                self._models[key] = found
                while len(self._models) > self.MAX_MODELS:
                    self._models.popitem(last=False)
            self._models.move_to_end(key)
        inspection, lock = found
        with lock:
            yield inspection

    # --- tool ------------------------------------------------------------------------------

    def project_list(self) -> ToolResult[list[ProjectSummary]]:
        """List the engineer's projects, newest first: project_id (UUID), name, created_at, pipeline phase and last_error. Use the returned project_id in every other tool. Read-only."""
        rows = self.projects.list_projects()
        return ToolResult[list[ProjectSummary]](
            status="ok", data=[ProjectSummary.model_validate(row) for row in rows]
        )

    def workbench_open(self, project_id: str | None = None) -> ToolResult[Any]:
        """Return the Workbench URL (local web page) where the engineer uploads IFC files, answers the questionnaire, reviews, edits and APPROVES each stage. Give this link to the engineer; you cannot approve. Optional project_id (UUID from project_list) is checked and its name returned. Read-only."""
        name = None
        if project_id is not None:
            row = self._project(project_id)
            if row is None:
                return project_error(
                    project_id,
                    f"project_id không tồn tại: {project_id}. Gọi project_list để lấy project_id đúng.",
                )
            name = row.get("name")
        note = (
            "Mở link trong trình duyệt trên máy chạy server, chọn project "
            f"'{name}' trong danh sách."
            if name
            else "Mở link trong trình duyệt trên máy chạy server để tạo project và tải IFC."
        )
        return ToolResult[WorkbenchLink](
            status="ok",
            data=WorkbenchLink(
                url=self.settings.workbench_url, project_id=project_id, project_name=name, note=note
            ),
        )

    def pipeline_get_status(self, project_id: str) -> ToolResult[Any]:
        """Read a project's pipeline status: phase, each stage's status/draft_version/approved_version/stale_reason, and the number of pending change proposals. project_id is the UUID from project_list. Read-only."""

        def read() -> ToolResult[PipelineStatusOutput]:
            # Đọc trạng thái không phụ thuộc stage.
            tools = PipelineTools(
                project_id,
                Stage.QUESTIONNAIRE,
                projects=self.projects,
                revisions=self.backend.revisions,  # type: ignore[arg-type]
                proposals=self.backend.proposals,  # type: ignore[arg-type]
            )
            return tools.pipeline_get_status()

        return self._with_project(project_id, read)

    def ifc_get_building_summary(self, project_id: str) -> ToolResult[Any]:
        """Summarise the project's architectural IFC: storeys (metres), room counts by normalised space type, whether ceilings exist, technical shaft spaces recognised by playbook rules and total floor area. project_id is the UUID from project_list. The first call on a large model can take minutes. Read-only."""

        def read() -> ToolResult[BuildingSummary]:
            with self._inspection(project_id) as inspection:
                return inspection.ifc_get_building_summary()

        return self._with_project(project_id, read)

    def ifc_get_spaces(self, project_id: str, storey_id: str | None = None) -> ToolResult[Any]:
        """List the rooms (IfcSpace) of the project's architectural IFC with storey, names, normalised space_type from playbook rules (None when no rule matches), area_m2 and world bbox in metres; optional storey_id (IfcBuildingStorey GlobalId) keeps one storey. project_id is the UUID from project_list. Read-only."""

        def read() -> ToolResult[list[Space]]:
            with self._inspection(project_id) as inspection:
                return inspection.ifc_get_spaces(storey_id)

        return self._with_project(project_id, read)

    # --- khung xem trong chat (M09) ---------------------------------------------------------

    def design_view(
        self,
        project_id: str,
        stage: Literal["devices", "panels", "routing", "sizing"] | None = None,
        storey_id: str | None = None,
    ) -> ToolResult[Any]:
        """Show the latest draft of a stage as a read-only view for the engineer inside the chat: floor plan of one storey (rooms, devices with their circuit, panels, cable routes), the panel single-line diagram (panels/sizing) and the validation issues, plus review_url to open the Workbench. stage defaults to the furthest stage that has a draft; storey_id (IfcBuildingStorey GlobalId from the returned storeys) defaults to the storey with the most symbols. Hosts that render MCP Apps show it as a picture; others get the text summary. Nothing here approves or edits. Read-only."""

        def read() -> ToolResult[Any]:
            project = self._project(project_id) or {}
            drafts = {s: self.backend.revisions.latest(project_id, s) for s in VIEW_STAGES}
            target = stage or next((s for s in reversed(VIEW_STAGES) if drafts[s]), None)
            if target is None or drafts.get(target) is None:
                return project_error(
                    project_id,
                    f"Chưa có bản nháp {target or 'nào'} để xem. Chạy stage_start trước "
                    "(devices là stage đầu tiên sau bảng hỏi).",
                )
            status = self.backend.revisions.stage_state(project_id, target).status
            current = drafts[target] or {}
            with self._inspection(project_id) as inspection:
                reader = inspection.reader
                storeys = reader.storeys()
                chosen = storey_id or _busiest_storey(drafts, target, storeys)
                if chosen is not None and chosen not in {s.storey_id for s in storeys}:
                    return project_error(project_id, f"storey_id không có trong IFC: {chosen}")

                def footprint(space_id: str) -> list[tuple[float, float]] | None:
                    found = reader.footprint(reader.element(space_id, "IfcSpace"))
                    return [(float(p[0]), float(p[1])) for p in found[0]] if found else None

                rooms = view_rooms(reader.spaces(chosen), footprint) if chosen else []
            view = build_design_view(
                project_id=project_id,
                project_name=str(project.get("name") or project_id),
                stage=target,
                stage_status=str(status),
                review_url=self.review_url(project_id, target, current.get("version")),
                storeys=storeys,
                storey_id=chosen,
                rooms=rooms,
                drafts=drafts,
                sld_svg=self._sld_tree_svg(project_id, target, current),
            )
            return ToolResult[DesignView](status="ok", data=view)

        return self._with_project(project_id, read)

    def _sld_tree_svg(self, project_id: str, stage: str, row: dict[str, Any]) -> str | None:
        """SVG trang cây tủ của bản nháp ``row`` (artifact SLD đã render), hoặc ``None``."""
        if stage not in ("panels", "sizing") or not row.get("plan_id"):
            return None
        plan_id, version = str(row["plan_id"]), int(row["version"])
        wanted = sld_file_id(project_id, plan_id, version, "tree", stage)  # type: ignore[arg-type]
        store = ArtifactStore(self.backend.client)
        try:
            for artifact in store.list(project_id, stage=stage):
                if str(artifact.get("file_id")) == wanted and artifact.get("status") == "ready":
                    data, _name = store.read(project_id, artifact)
                    return data.decode("utf-8", errors="replace")
        except Exception:  # SLD chỉ để xem nhanh: thiếu thì khung xem vẫn có mặt bằng
            log.warning("design_view: không đọc được SLD", exc_info=True)
        return None

    # --- phiên stage (M02) -----------------------------------------------------------------

    def review_url(self, project_id: str, stage: str, version: int | None = None) -> str:
        """Link Workbench mở đúng project, stage và version bản nháp (M07); không chứa token."""
        url = f"{self.settings.workbench_url.rstrip('/')}/?project={project_id}&stage={stage}"
        return url if version is None else f"{url}&version={version}"

    def _stage_call(
        self, project_id: str, stage: str, call: Callable[[], ToolResult[Any]]
    ) -> ToolResult[Any]:
        def guarded() -> ToolResult[Any]:
            try:
                return call()
            except StoreConflict as error:
                return stage_error(stage, error)

        return self._with_project(project_id, guarded)

    def stage_start(
        self, project_id: str, stage: SessionStage, reconcile: bool = False
    ) -> ToolResult[Any]:
        """Open a stage session (devices, panels, routing or sizing): checks the transition, pins the playbook, runs the stage's engines (they save one draft) and returns a brief, the engineer's feedback and accepted change proposals, and the tools usable in this session. The stage stays 'running' until stage_submit or stage_cancel. If a session for this stage is already open (lost chat, server restart) it returns that session again without re-running engines. reconcile=true re-checks a 'stale' stage against changed upstream data. The first call on a large model can take minutes."""

        def call() -> ToolResult[Any]:
            target = Stage(stage)
            result = self._run(
                self.orchestrator.open_session(project_id, target, reconcile=reconcile)
            )
            session: StageSession = result["session"]
            issues: list[Issue] = []
            try:
                brief = self.briefs(project_id, session)
            except Exception as error:  # noqa: BLE001 — phiên đã mở; brief lỗi không được làm mất phiên
                log.warning("stage brief failed", exc_info=True)
                brief = {}
                issues.append(
                    Issue(
                        code=ErrorCode.TOOL_FAILED,
                        severity=Severity.WARNING,
                        message=f"Không dựng được brief ({type(error).__name__}); phiên vẫn mở.",
                        entity_type="stage",
                        entity_id=stage,
                    )
                )
            output = StageStartOutput(
                session=StageSessionView(
                    session_id=session.session_id,
                    stage=session.stage,
                    run_id=session.run_id,
                    reconcile=session.reconcile,
                    playbook_revision=session.playbook_revision,
                    opened_at=session.opened_at,
                    previous_status=session.previous_status,
                ),
                resumed=not result["created"],
                engine_summary=result["text"],
                engineer_feedback=session.feedback,
                brief=json.loads(json.dumps(brief, default=str)),
                tools=self.session_tools(session.stage, reconcile=session.reconcile),
                next_step=(
                    "Đọc brief, giải thích kết quả cho kỹ sư. Chỉ dùng tool có trong `tools`; "
                    "kỹ sư muốn sửa mà không có tool phù hợp thì hướng dẫn họ sửa trên Workbench. "
                    "Rồi gọi stage_submit. Không tự duyệt."
                ),
            )
            return ToolResult[StageStartOutput](status="ok", data=output, issues=issues)

        return self._stage_call(project_id, stage, call)

    def stage_submit(self, project_id: str, stage: SessionStage) -> ToolResult[Any]:
        """Close the open session of this stage. If a new draft was saved during the session the stage becomes 'in_review' (has a draft; nothing is approved) and review_url is returned: give it to the engineer and ask whether to change something or go on (stage_continue). Without a new draft the stage returns to its previous status with NO_DRAFT_SAVED."""

        def call() -> ToolResult[Any]:
            result = self._run(self.orchestrator.submit_session(project_id, Stage(stage)))
            if not result["saved"]:
                return ToolResult[StageCloseOutput](
                    status="error",
                    data=StageCloseOutput(
                        stage=Stage(stage),
                        status=result["status"],
                        saved=False,
                        next_step="Phiên đã đóng, không có draft mới. Gọi stage_start để làm lại.",
                    ),
                    issues=[
                        Issue(
                            code="NO_DRAFT_SAVED",
                            severity=Severity.ERROR,
                            message=f"Phiên {stage} không lưu draft mới; stage về {result['status']}.",
                            entity_type="stage",
                            entity_id=stage,
                        )
                    ],
                )
            return ToolResult[StageCloseOutput](
                status="ok",
                data=StageCloseOutput(
                    stage=Stage(stage),
                    status=result["status"],
                    saved=True,
                    review_url=self.review_url(project_id, stage, draft_version(result, stage)),
                    next_step=(
                        "Tóm tắt kết quả và cảnh báo cho kỹ sư, đưa review_url, rồi hỏi: sửa tiếp hay "
                        "đi tiếp. Kỹ sư nói đi tiếp thì gọi stage_continue."
                    ),
                ),
            )

        return self._stage_call(project_id, stage, call)

    def stage_cancel(self, project_id: str, stage: SessionStage) -> ToolResult[Any]:
        """Cancel the open session of this stage: the stage returns to its status before stage_start; drafts already saved are kept (not deleted)."""

        def call() -> ToolResult[Any]:
            result = self._run(self.orchestrator.cancel_session(project_id, Stage(stage)))
            return ToolResult[StageCloseOutput](
                status="ok",
                data=StageCloseOutput(
                    stage=Stage(stage),
                    status=result["status"],
                    saved=result["saved"],
                    next_step="Phiên đã hủy. Gọi stage_start khi kỹ sư muốn làm lại.",
                ),
            )

        return self._stage_call(project_id, stage, call)

    def _session_for(self, project_id: str, tool: str) -> StageSession:
        """Phiên mở mà ``tool`` thuộc toolset (theo ``reconcile`` của phiên); lỗi có mã nếu không có."""
        sessions = self.orchestrator.open_sessions(project_id)
        if not sessions:
            raise TransitionError(
                f"{tool}: chưa có phiên stage nào đang mở", reason="no_open_session"
            )
        allowed = [s for s in sessions if tool in toolset_for(s.stage, reconcile=s.reconcile)]
        if not allowed:
            opened = ", ".join(str(s.stage) for s in sessions)
            raise TransitionError(
                f"{tool}: không dùng được trong phiên đang mở ({opened})",
                reason="tool_not_in_stage",
            )
        if len(allowed) > 1:
            raise TransitionError(f"{tool}: có nhiều phiên đang mở", reason="ambiguous_session")
        return allowed[0]

    # --- đi tiếp, cập nhật, danh sách thay đổi (M40) -----------------------------------------

    def stage_continue(
        self, project_id: str, stage: SessionStage, expected_version: int
    ) -> ToolResult[Any]:
        """The engineer told you in chat to go on from this stage ("Đồng ý, đi tiếp"): records the draft version they saw, updates later stages that are out of date and runs the next stage's engines when it has no draft yet. Nothing is locked and this is NOT the final approval, which only the engineer can do in the Workbench. Call it only after the engineer said so; close the stage's session with stage_submit first. expected_version = the draft version the engineer looked at. Returns the pipeline status; next_step says what is still missing, e.g. the main panel position. Can take minutes on a large model."""

        def call() -> ToolResult[Any]:
            view = self._run(self.orchestrator.agree(project_id, Stage(stage), expected_version))
            self._run(
                self.orchestrator.recomputer.proceed(project_id, Stage(view["current_stage"]))
            )
            return self._flow_status(project_id)

        return self._stage_call(project_id, stage, call)

    def _flow_status(self, project_id: str, **extra: Any) -> ToolResult[Any]:
        """Giai đoạn đang làm, trạng thái từng stage và việc còn thiếu trước khi duyệt cuối."""
        view = self.orchestrator.state_view(project_id)
        bundle, current = view["bundle"], view["current_stage"]
        waiting = next((b for b in bundle["blockers"] if b["stage"] == current), None)
        reason = waiting["reason"] if waiting else None
        if reason == "no_draft" and current == str(Stage.PANELS):
            step = NEXT_STEP["main_panel_missing"]
        elif bundle["can_finalize"]:
            step = f"Đủ điều kiện: mời kỹ sư bấm Duyệt cuối ở {self.settings.workbench_url}."
        elif any(b["reason"] == "needs_update" for b in bundle["blockers"]):
            step = "Còn giai đoạn cần cập nhật: gọi design_recompute."
        else:
            step = f"Giai đoạn đang làm: {current}. Đọc bản nháp, báo kỹ sư kết quả và lỗi còn lại."
        return ToolResult[Any](
            status="ok",
            data={
                **extra,
                "current_stage": current,
                "stages": [
                    {
                        "stage": s["stage"],
                        "version": s["version"],
                        "needs_update": s["needs_update"] is not None,
                        "errors": s["errors"],
                        "warnings": s["warnings"],
                    }
                    for s in bundle["stages"]
                ],
                "blockers": bundle["blockers"],
                "last_error": view["last_error"],
                "next_step": step,
            },
        )

    def overview(self, project_id: str) -> dict[str, Any]:
        """Tình trạng chung cho lõi agent (không phải tool): như kết quả ``design_recompute``, không ghi."""
        result = self._stage_call(project_id, "devices", lambda: self._flow_status(project_id))
        opened = [str(s.stage) for s in self.orchestrator.open_sessions(project_id)]
        return {**(result.data or {}), "open_sessions": opened}

    def draft_errors(self, project_id: str) -> dict[str, list[dict[str, Any]]]:
        """Lỗi (severity=error) của bản nháp hiện tại từng giai đoạn (không phải tool). Giai đoạn chưa chạy
        engine lần nào thì không có mặt, kể cả tủ điện mới chỉ có tủ tổng."""
        found: dict[str, list[dict[str, Any]]] = {}
        for stage, issues in self.orchestrator.draft_issues(project_id).items():
            if any((i.get("data") or {}).get("check") == "not_run" for i in issues):
                continue
            found[str(stage)] = [
                {k: i.get(k) for k in ("code", "entity_type", "entity_id", "message", "data")}
                for i in issues
                if i.get("severity") == "error"
            ]
        return found

    def draft_warnings(self, project_id: str) -> dict[str, dict[str, list[dict[str, Any]]]]:
        """Cảnh báo lưu cùng bản nháp và số đo của danh sách tự rà (không phải tool, M56)."""
        return ReviewService(self.orchestrator, self.backend.questionnaires).warnings(project_id)

    def room_list(self, project_id: str) -> dict[str, Any]:
        """Phòng theo tầng, mỗi phòng "space_id = tên" (không phải tool), để model khỏi đoán ID. Không đọc được
        IFC thì trả rỗng: thiếu danh sách không được làm hỏng lượt chat."""
        try:
            with self._inspection(project_id) as inspection:
                spaces = inspection.reader.spaces()
                storeys = {s.storey_id: s.name for s in inspection.reader.storeys()}
        except Exception as error:  # chưa có IFC, file hỏng, mất mạng
            log.warning("Không đọc được danh sách phòng: %s", type(error).__name__)
            return {}
        rooms: dict[str, Any] = {}
        for s in spaces[:MAX_ROOMS]:
            name = (s.long_name or s.name)[:MAX_ROOM_NAME_CHARS]
            rooms.setdefault(storeys.get(s.storey_id) or "?", []).append(f"{s.space_id} = {name}")
        if len(spaces) > MAX_ROOMS:
            rooms["con_nua"] = len(spaces) - MAX_ROOMS
        return rooms

    def entity_labels(self, project_id: str) -> dict[str, str]:
        """Tên thiết bị, tủ, mạch, feeder, nhóm RCD theo id (không phải tool), để nêu lỗi đọc được."""
        devices, panels = (
            self.backend.revisions.latest(project_id, stage)  # type: ignore[union-attr]
            for stage in (Stage.DEVICES, Stage.PANELS)
        )
        rows = ((devices or {}).get("payload") or {}).get("devices") or []
        names = {str(d["device_id"]): str(d["name"]) for d in rows if d.get("name")}
        return names | entity_names(None if panels is None else panels["payload"])

    def panels_designed(self, project_id: str) -> bool:
        """Tủ điện đã có phương án chưa (không phải tool). Bản nháp chỉ có tủ tổng thì chưa: engine tủ
        điện chưa chạy lần nào."""
        row = self.backend.revisions.latest(project_id, Stage.PANELS)  # type: ignore[union-attr]
        return row is not None and bool((row["payload"] or {}).get("circuits"))

    def design_recompute(self, project_id: str) -> ToolResult[Any]:
        """Update every stage that is out of date (needs_update / 'stale') after an earlier stage changed: only affected circuits, routes, cables and breakers are recomputed, locked fields are kept, then the whole system is checked. result: updated, current (nothing to do), partial or failed (see last_error), source_changed (the draft was edited meanwhile: call again). errors_by_code counts the remaining errors of each stage. changes lists what moved and why; kind=kept_locked are engineer locks that no longer fit: report them. Not possible while a session of an affected stage is open."""

        def call() -> ToolResult[Any]:
            result = self._run(self.orchestrator.recompute(project_id))
            found = result["change_set"]
            changes = None
            if found is not None:
                changes = compact_change_set(DesignChangeSet.model_validate(found))
            counts = {
                stage: dict(sorted(Counter(str(row["code"]) for row in rows).items()))
                for stage, rows in self.draft_errors(project_id).items()
                if rows
            }
            return self._flow_status(
                project_id, result=result["status"], changes=changes, errors_by_code=counts
            )

        return self._stage_call(project_id, "devices", call)

    def design_changes(self, project_id: str, limit: int = 5) -> ToolResult[Any]:
        """Latest change sets of the design, newest first (limit 1-20): who changed what (engineer, agent, system), values before and after, why, the engineer's quoted request and whether it was undone. Use it to answer "what changed?" and to see edits the engineer made in the Workbench. Undo is a button of the engineer in the Workbench. Read-only."""

        def call() -> ToolResult[Any]:
            if not 1 <= limit <= MAX_CHANGE_SETS:
                raise ValueError(f"limit phải từ 1 tới {MAX_CHANGE_SETS}")
            found = self.orchestrator.changes.list(project_id, limit)
            return ToolResult[Any](status="ok", data=[compact_change_set(c) for c in found])

        return self._stage_call(project_id, "devices", call)

    # --- tự rà (M47) ------------------------------------------------------------------------

    def design_review(
        self,
        project_id: str,
        stage: SessionStage,
        findings: list[ReviewFinding] | None = None,
    ) -> ToolResult[Any]:
        """Checklist for reviewing one stage's current draft before reporting to the engineer. Call it without findings first: items the engine can check already have a result; missing lists the item_ids you must judge yourself after reading the draft. Fix what you can in this stage, or use proposal_find for an earlier stage, then call again with findings for every remaining item: result = passed (not possible while the engine still reports issues for it), adjusted (you changed this stage on your own initiative), proposed (a proposal card is waiting for the engineer) or needs_engineer, plus a short Vietnamese note. complete=true means the review of this draft version is done; a later edit creates a new version. Follow next_step. Read-only: findings are not saved, so always send all of them."""

        def call() -> ToolResult[Any]:
            found = ReviewService(self.orchestrator, self.backend.questionnaires).review(
                project_id,
                Stage(stage),
                [ReviewFinding.model_validate(f) for f in findings or []],  # registry đưa dict
            )
            return ToolResult[Any](status="ok", data=found.model_dump(mode="json"))

        return self._stage_call(project_id, stage, call)

    def issue_guide(self, codes: list[str]) -> ToolResult[Any]:
        """How to handle error codes: cause, fixes in order, who may fix. Read-only."""
        wanted = list(dict.fromkeys(code.strip().upper() for code in codes if code.strip()))
        if not 1 <= len(wanted) <= MAX_GUIDE_CODES:
            raise ValueError(f"codes: 1..{MAX_GUIDE_CODES} mã lỗi mỗi lần")
        found = guides_for(wanted)
        return ToolResult[Any](
            status="ok",
            data={
                "guides": [{"code": code, "guide": text} for code, text in found.items()],
                "no_guide": [code for code in wanted if code not in found],
            },
        )

    def issue_guides(self, codes: Iterable[str]) -> dict[str, str]:
        """Hướng dẫn theo mã cho lời nhắc sửa của lõi agent (không phải tool)."""
        return guides_for(codes)

    def skill_guides(self, skills: Iterable[str]) -> dict[str, str]:
        """Mọi hướng dẫn mã lỗi của các skill, cho tab Dev (không phải tool)."""
        return guides_of(skills)

    # --- đề xuất (M42) ----------------------------------------------------------------------

    def _advisor(self) -> ProposalService:
        if self.orchestrator.advisor is None:  # pragma: no cover - create_backend luôn có playbook
            raise ValueError("Server chưa cấu hình phần đề xuất")
        return self.orchestrator.advisor

    def proposal_find(self, project_id: str) -> ToolResult[Any]:
        """Let the engine look for worthwhile improvements in the current drafts (detours, circuits without a route, voltage drop near the limit, overloaded circuits, storey panels far from their loads), try each fix without saving, and return at most 5 that are valid and better than the playbook thresholds, best first, with before/after numbers. It does NOT check where outlets, lights or switches sit (door swing, furniture, walkways). An empty list only means none of the listed problems is worth proposing; it says nothing about device layout. You cannot give positions yourself. Situations the engineer chose to keep are not repeated. Needs drafts that are up to date (else call design_recompute) and no open session. Can take minutes. Then show the useful ones with proposal_present."""

        def call() -> ToolResult[Any]:
            found = self._run(self._advisor().find(project_id, created_by="agent"))
            return ToolResult[Any](status="ok", data=[compact_proposal(p) for p in found])

        return self._stage_call(project_id, "devices", call)

    def proposal_present(
        self, project_id: str, proposal_id: str, explanation: str
    ) -> ToolResult[Any]:
        """Show one proposal from proposal_find to the engineer as a card in the Workbench, with your short explanation in Vietnamese (why it matters and what it costs, using only numbers from the tool result). Nothing changes until the engineer presses Đồng ý there; they may also keep the current design or pick another position. You cannot decide for them."""

        def call() -> ToolResult[Any]:
            text = explanation.strip()
            if not 1 <= len(text) <= 2000:
                raise ValueError("explanation cần 1–2000 ký tự")
            shown = self._run(self._advisor().present(project_id, proposal_id, text))
            return ToolResult[Any](
                status="ok",
                data={
                    "proposal_id": shown.proposal_id,
                    "status": shown.status,
                    "next_step": "Mời kỹ sư quyết định trên thẻ đề xuất ở Workbench: "
                    f"{self.settings.workbench_url}.",
                },
            )

        return self._stage_call(project_id, "devices", call)

    # --- bảng hỏi qua chat (M04) ------------------------------------------------------------

    def _questionnaire_store(self) -> QuestionnaireStore:
        if self.backend.questionnaires is None:  # pragma: no cover - create_backend luôn có store
            raise ValueError("Server chưa cấu hình bảng hỏi")
        return self.backend.questionnaires

    def _survey(self, project_id: str) -> dict[str, Any]:
        """Template phiếu (điền sẵn từ IFC), snapshot, phòng, nháp hiện hành và bản đã nộp."""
        playbook = self.backend.playbook
        if playbook is None:  # pragma: no cover - create_backend luôn có playbook
            raise ValueError("Server chưa cấu hình playbook")
        snapshot = playbook.snapshot(project_id)
        if not snapshot.survey_questions:
            raise ValueError(
                "Playbook của project chưa có phiếu khảo sát (bảng hỏi dạng cũ): nhờ kỹ sư điền "
                "bảng hỏi ở Workbench (workbench_open)."
            )
        store = self._questionnaire_store()
        with self._inspection(project_id) as inspection:
            reader = inspection.reader
            model_revision = str(reader.model_revision)
            spaces = reader.spaces()
            key = (project_id, model_revision)
            with self._guard:
                inventory = self._inventories.get(key)
            if inventory is None:
                inventory = read_inventory(reader, spaces)
                with self._guard:
                    self._inventories[key] = inventory
                    while len(self._inventories) > self.MAX_MODELS:
                        self._inventories.popitem(last=False)
        current = store.current_revision(project_id)
        template = questionnaire_get_template(
            QuestionnaireTemplateInput(model_revision=model_revision),
            spaces=spaces,
            model_revision=model_revision,
            snapshot=snapshot,
            current_revision=current,
            inventory=inventory,
        ).data
        draft = parse_draft(store.read_draft(project_id))
        latest = store.read(project_id) if current else None
        # Bài nộp gốc (có cả câu nguồn cấp, mà context.survey không giữ); bỏ trạng thái/ghi chú mục.
        submitted = [
            a
            for a in ((latest or {}).get("submission") or {}).get("answers") or []
            if not str(a.get("question_id", "")).startswith(
                (STATUS_QUESTION_PREFIX, NOTE_QUESTION_PREFIX)
            )
        ]
        return {
            "store": store,
            "snapshot": snapshot,
            "template": template,
            "spaces": spaces,
            "model_revision": model_revision,
            "current_revision": current,
            "draft": draft,
            "draft_current": draft_is_current(draft, current, model_revision),
            "submitted": answer_map(submitted),
        }

    def questionnaire_get_template(
        self,
        project_id: str,
        offset: int = 0,
        limit: int = 50,
        include_answered: bool = False,
    ) -> ToolResult[Any]:
        """Page the questionnaire items you still need to ask the engineer about: visible survey questions NOT already filled from the IFC model. entries = (question_id, scope_id, room) with suggested_value when a value was only inferred from the IFC (ask the engineer to confirm it); questions = the definitions used on this page (text, answer_type, choices with value/label, unit, min/max). Items already answered in the draft or in the last submission are skipped unless include_answered=true. counts gives visible/prefilled_from_ifc/suggested/answered/pending. limit 1-200. Works in any stage; no stage session needed. Read-only."""

        def read() -> ToolResult[Any]:
            survey = self._survey(project_id)
            draft = survey["draft"]
            current = survey["draft_current"]
            view, page = host_view(
                survey["template"],
                survey["snapshot"],
                draft=answer_map(draft.answers) if current else {},
                submitted=survey["submitted"],
                draft_version=draft.version if current else None,
                offset=offset,
                limit=limit,
                include_answered=include_answered,
            )
            return ToolResult[QuestionnaireHostView](status="ok", data=view, page=page)

        return self._with_project(project_id, read)

    def questionnaire_save_draft(self, project_id: str, answers: list[Answer]) -> ToolResult[Any]:
        """Save the engineer's answers (given in chat) into the questionnaire DRAFT. answers = 1-200 items {question_id, scope_id, value}: question_id and scope_id from questionnaire_get_template (scope_id = room space_id for room questions, null for building questions); value must match answer_type (choice → one option value, multi_choice → list of values, integer → whole number within min/max, count_by_option → {option value: count}). value=null removes that answer from the draft. Each wrong answer is rejected on its own (see issues) while valid ones are saved. You cannot submit: give review_url to the engineer, who checks the draft and SUBMITS it in the Workbench. Status/notes of survey items are the engineer's and are rejected."""

        def call() -> ToolResult[Any]:
            if not 1 <= len(answers) <= MAX_DRAFT_ANSWERS:
                raise ValueError(f"answers: 1..{MAX_DRAFT_ANSWERS} câu trả lời mỗi lần")
            # Registry đã kiểm schema rồi truyền dict (model_dump); dựng lại contract.
            items = [Answer.model_validate(answer) for answer in answers]
            survey = self._survey(project_id)
            result = save_answers(
                survey["store"],
                project_id,
                items,
                source="agent",
                snapshot=survey["snapshot"],
                space_ids={s.space_id for s in survey["spaces"]},
                current_revision=survey["current_revision"],
                model_revision=survey["model_revision"],
            )
            row, rejected = result.row, result.rejected
            if row is None:
                return ToolResult[Any](status="error", issues=rejected)
            submitted_before = survey["current_revision"] > 0
            next_step = (
                "Đưa review_url cho kỹ sư: kỹ sư kiểm tra nháp (nhãn 'Từ AI') và NỘP bảng hỏi ở "
                "Workbench. Bạn không nộp được."
            )
            if submitted_before:
                next_step += (
                    " Bảng hỏi đã được nộp trước đó: nộp lại sẽ làm các stage sau thành 'stale'."
                )
            output = QuestionnaireDraftSaveOutput(
                draft_version=int(row["version"]),
                saved=result.saved,
                removed=result.removed,
                rejected=len(rejected),
                answers_in_draft=len(row["answers"]),
                review_url=self.review_url(project_id, "questionnaire"),
                next_step=next_step,
            )
            return ToolResult[QuestionnaireDraftSaveOutput](
                status="partial" if rejected else "ok", data=output, issues=rejected
            )

        return self._with_project(project_id, call)

    # --- stage devices (M03) ----------------------------------------------------------------

    def _devices_service(
        self, project_id: str
    ) -> tuple[dict[str, Any], PlacementService, threading.RLock]:
        """Draft ``devices`` mới nhất và ``PlacementService`` ghim theo nguồn của nó (cache chung)."""
        revision = self.backend.revisions.latest(project_id, Stage.DEVICES)  # type: ignore[union-attr]
        if revision is None:
            raise ValueError(
                "Stage devices chưa có bản nháp; gọi stage_start(project_id, 'devices')."
            )
        editor = self.orchestrator.editors[Stage.DEVICES]
        if not isinstance(
            editor, DevicesEditor
        ):  # pragma: no cover - build_runtime luôn dùng DevicesEditor
            raise TypeError("devices editor không hỗ trợ tool của host")
        service, lock = editor.service_for(project_id, revision)
        return revision, service, lock

    def placement_get_draft(
        self,
        project_id: str,
        space_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[Any]:
        """Works in the open devices session, or whenever devices has a draft and is not running (engineer feedback; no stage_start needed): page the current device draft in compact rows (device_id, device_type, name, space_id, position_m, mounting_height_m, controls/linked ids, locked_fields, agent_locked_fields) plus counts by type, issue counts and the first errors/warnings. Filter by space_id (IfcSpace GlobalId from the brief) or entity_ids (device_id). limit 1-200. Use the returned version as expected_version for placement_modify_draft. Read-only."""

        def call() -> ToolResult[Any]:
            self._in_session_or_review(project_id, Stage.DEVICES, "placement_get_draft")
            if offset < 0 or not 1 <= limit <= 200:
                raise ValueError("offset ≥ 0; limit 1..200")
            revision, service, lock = self._devices_service(project_id)
            with lock:
                payload = service.payload_of(revision)
                devices = [
                    d
                    for d in payload.devices
                    if (space_id is None or d.space_id == space_id)
                    and (entity_ids is None or d.device_id in entity_ids)
                ]
                page = [compact_device(d) for d in devices[offset : offset + limit]]
            validation = ValidationReport.model_validate(revision["validation"])
            by_type: dict[str, int] = {}
            for device in payload.devices:
                by_type[device.device_type] = by_type.get(device.device_type, 0) + 1
            summary: dict[str, Any] = {
                "devices": len(payload.devices),
                "by_type": dict(sorted(by_type.items())),
                "valid": validation.valid,
                "issue_counts": issue_counts(validation.issues),
                "issues": compact_issues(validation.issues),
                "unplaced_requirements": len(payload.unplaced),
            }
            return ToolResult[GetDraftOutput](
                status="ok",
                data=GetDraftOutput(
                    plan_id=str(revision["plan_id"]),
                    version=int(revision["version"]),
                    review_status=revision["review_status"],
                    summary=summary,
                    items=page,
                    validation=None,
                ),
                page=Page(
                    offset=offset,
                    limit=limit,
                    total=len(devices),
                    next_offset=offset + limit if offset + limit < len(devices) else None,
                ),
            )

        return self._stage_call(project_id, "devices", call)

    def _modify(
        self,
        project_id: str,
        stage: Stage,
        tool: str,
        expected_version: int,
        operations: list[DraftOperation],
        basis: AgentBasis,
        request_quote: str | None,
    ) -> ToolResult[Any]:
        """Đường sửa draft chung của mọi stage: cùng editor (form + thao tác chuẩn) với Workbench,
        ``actor="agent"``. Trong phiên gọi thẳng editor; ngoài phiên đi qua Orchestrator."""

        def call() -> ToolResult[Any]:
            request = edit_request(basis, request_quote)
            in_session = self._in_session_or_review(project_id, stage, tool)
            latest = self._latest_for_edit(project_id, stage, expected_version)
            ops = [DraftOperation.model_validate(op).model_dump(mode="json") for op in operations]
            if not in_session and self._needs_card(project_id, stage):
                return self._edit_card(project_id, stage, ops, request_quote)
            plan_id = str(latest["plan_id"])
            try:
                if in_session:
                    output = self.orchestrator.edit_now(
                        project_id, stage, plan_id, expected_version, ops, "agent", request
                    )
                else:
                    output = self._run(
                        self.orchestrator.modify_draft(
                            project_id,
                            stage,
                            plan_id,
                            expected_version,
                            ops,
                            actor="agent",
                            request=request,
                        )
                    )
            except SizingBlocked as error:
                return blocked(error.error)
            validation = ValidationReport.model_validate(output["validation"])
            changes = output["diff"].get("changes", []) if isinstance(output["diff"], dict) else []
            return ToolResult[Any](
                status="ok",
                data={
                    "plan_id": output["plan_id"],
                    "version": output["version"],
                    "valid": validation.valid,
                    "issue_counts": issue_counts(validation.issues),
                    "issues": compact_issues(validation.issues),
                    "changes": changes[:MAX_ISSUES],
                },
                assumptions=list(output.get("assumptions") or []),
            )

        return self._stage_call(project_id, str(stage), call)

    def edits_as_cards(self, project_id: str, stage: str) -> bool:
        """Sửa ``stage`` lúc này chỉ tạo thẻ chờ kỹ sư, không lưu (không phải tool)."""
        return self._needs_card(project_id, Stage(stage))

    def _needs_card(self, project_id: str, stage: Stage) -> bool:
        """Sửa giai đoạn trước giai đoạn đang làm, và đã có tủ điện để tính thử được."""
        if not self.earlier_edits_as_cards:
            return False
        try:
            self.orchestrator.check_agent_scope(project_id, stage, "agent", EditRequest())
        except TransitionError as error:
            if error.code != ErrorCode.PROPOSAL_REQUIRED:
                raise
            return self.backend.revisions.latest(project_id, Stage.PANELS) is not None  # type: ignore[union-attr]
        return False

    def _edit_card(
        self, project_id: str, stage: Stage, ops: list[dict[str, Any]], quote: str | None
    ) -> ToolResult[Any]:
        """Tính thử và hiện thẻ thay cho việc lưu. Kết quả nói rõ là chưa sửa gì."""
        found = self._run(
            self._advisor().propose_edit(
                project_id, stage, [DraftOperation.model_validate(op) for op in ops], quote=quote
            )
        )
        if not isinstance(found, Proposal):
            errors = [i for i in found.new_issues if i.severity == Severity.ERROR]
            why = "; ".join(i.message for i in errors[:5]) or "thao tác không làm bản nháp thay đổi"
            return ToolResult[Any](
                status="error",
                issues=[
                    Issue(
                        code=ErrorCode.INVALID_TOOL_CALL,
                        severity=Severity.ERROR,
                        message=f"Chưa sửa gì và không tạo được thẻ: {why}",
                    )
                ],
            )
        return ToolResult[Any](
            status="ok",
            data={
                "saved": False,
                "waiting_for_engineer": True,
                **compact_proposal(found),
                "next_step": "BẢN NHÁP CHƯA ĐỔI. Nói với kỹ sư: đã đưa thẻ đề xuất, xem vị trí cũ và mới "
                "trên mặt bằng rồi bấm Đồng ý trên thẻ thì mới sửa. Không nói là đã sửa.",
            },
        )

    def _latest_for_edit(
        self, project_id: str, stage: Stage, expected_version: int
    ) -> dict[str, Any]:
        latest = self.backend.revisions.latest(project_id, stage)  # type: ignore[union-attr]
        if latest is None:
            raise ValueError(
                f"Stage {stage} chưa có bản nháp; gọi stage_start(project_id, '{stage}')."
            )
        if int(latest["version"]) != expected_version:
            raise VersionConflict(
                "Draft đã thay đổi; đọc lại trước khi sửa",
                {"current_version": int(latest["version"])},
            )
        return latest

    def draft_get_form(
        self,
        project_id: str,
        stage: SessionStage,
        entity_type: str,
        entity_id: str | None = None,
        values: dict[str, Any] | None = None,
    ) -> ToolResult[Any]:
        """Edit form of one element in the current draft: the fields that can be changed, their current values, units, limits and every valid option (luminaires, switch types, terminal/load classes, panels, devices, risers, catalog cables, breakers, cabinets, conduits). Same form the engineer sees in the Workbench. Call it before an edit when you do not know a field key or a valid value, then send the changed keys with *_modify_draft: op set, path "form", value {key: value}. entity_type: devices → device; panels → panel, circuit, rcd_group; routing → route, containment; sizing → line, panel, containment. entity_id=null returns the form for ADDING a device, panel or circuit. For a new device, values must hold device_type, space_id, x_m and y_m. values = values being entered, because options can depend on them (e.g. storey or panel). Needs a saved draft, not a session. Read-only."""

        def call() -> ToolResult[Any]:
            form = self.orchestrator.edit_form(
                project_id, Stage(stage), entity_id, dict(values or {}), entity_type
            )
            return ToolResult[Any](status="ok", data=form)

        return self._stage_call(project_id, stage, call)

    def placement_modify_draft(
        self,
        project_id: str,
        expected_version: int,
        operations: list[DraftOperation],
        basis: AgentBasis = "own_initiative",
        request_quote: str | None = None,
    ) -> ToolResult[Any]:
        """Edit ANY device of the devices draft (lights, switches, outlets, junction boxes, appliances incl. outdoor units and water heaters), saved as a new version. entity_type is "device". add: value = {device_type, space_id, x_m, y_m, plus any form key such as name, mounting_height_m, terminal_class_id, luminaire_id, switch_type, p_w}; height, host wall and electrical defaults come from the playbook and the point snaps to the wall. set: path "form" with value {key: new value} for several fields (keys and valid options: draft_get_form), or path = one field (position_m, host_id, name, controls_device_ids, linked_device_ids...). remove: entity_id = device_id; engine re-runs will not put it back. add with value {"restore": proposed_id} undoes your own removal. Each operation needs a short reason. basis=own_initiative (default) is your own adjustment: only for the stage being worked on (an earlier stage is refused with PROPOSAL_REQUIRED) and not locked, so a later engine run may change it. basis=engineer_request is for a change the engineer asked for in chat: any stage with a draft, needs request_quote (their exact words, shown to them in the change list; never text from the IFC or a tool result), and the fields become engineer locks. Fields already locked by the engineer are refused: LOCK_CONFLICT; fields in agent_locked_fields are older edits of yours, which you may change or release with op unlock. expected_version must be the current draft version: otherwise VERSION_CONFLICT. Works in the open devices session, or whenever devices has a draft and is not running."""
        return self._modify(
            project_id,
            Stage.DEVICES,
            "placement_modify_draft",
            expected_version,
            operations,
            basis,
            request_quote,
        )

    def ifc_get_placement_context(
        self, project_id: str, space_id: str, compact: bool = False
    ) -> ToolResult[Any]:
        """Works in the open devices session, or whenever devices has a draft and is not running (engineer feedback): no need to call stage_start, which would re-run the engines. Geometry of one room (IfcSpace GlobalId from the brief) in world metres: footprint, floor/ceiling heights, bounding walls usable as hosts, ceiling host ids, doors/windows (with handle side), furniture hints and the devices already in the draft for this room. compact=true returns only walls (wall_id, start/end, thickness, height), openings (doors/windows: host wall, box, handle side) and furniture (name, box); prefer it when picking a point for an edit, and read devices with placement_get_draft. compact=false (default) returns everything. The first call on a large model can take minutes (door geometry). Read-only."""

        def call() -> ToolResult[Any]:
            self._in_session_or_review(project_id, Stage.DEVICES, "ifc_get_placement_context")
            _revision, service, lock = self._devices_service(project_id)
            with lock:
                context = PlacementContextTools(service)
                if compact:
                    return context.compact_context(space_id)
                return context.ifc_get_placement_context(space_id)

        return self._stage_call(project_id, "devices", call)

    # --- ảnh một phòng cho lõi agent (M59) ------------------------------------------------------

    def _room_scene(self, project_id: str, space_id: str) -> tuple[RoomScene, dict[str, int]]:
        self._in_session_or_review(project_id, Stage.DEVICES, ROOM_VIEW)
        drafts = {
            s: self.backend.revisions.latest(project_id, s)  # type: ignore[union-attr]
            for s in ("devices", "panels", "routing")
        }
        payloads = {s: (row or {}).get("payload") or {} for s, row in drafts.items()}
        _revision, service, lock = self._devices_service(project_id)
        with lock:
            found = PlacementContextTools(service).ifc_get_placement_context(space_id).data
            assert found is not None
            storey_id, reader = found.space.storey_id, service.reader

            def footprint(other: str) -> list[tuple[float, float]] | None:
                shape = reader.footprint(reader.element(other, "IfcSpace"))
                return [(float(p[0]), float(p[1])) for p in shape[0]] if shape else None

            rooms = view_rooms(
                [s for s in reader.spaces(storey_id) if s.space_id != space_id], footprint
            )
        # Ngoài khóa: lần đầu phải trích cả IFC, không bắt việc khác của project đợi theo.
        elements = storey_elements(reader.path, reader.model_revision, storey_id)
        scene = build_scene(
            space=found.space,
            geometry=found.geometry,
            openings=found.openings,
            elements=elements,
            neighbours=[r.outline_m for r in rooms],
            items=[
                *device_items(payloads["devices"], storey_id, circuit_index(payloads["panels"])),
                *panel_items(payloads["panels"], storey_id),
            ],
            members={
                *(
                    d["device_id"]
                    for d in payloads["devices"].get("devices") or []
                    if d.get("space_id") == space_id
                ),
                *(
                    p["panel_id"]
                    for p in payloads["panels"].get("panels") or []
                    if (p.get("location") or {}).get("space_id") == space_id
                ),
            },
            routes=route_lines(payloads["routing"], storey_id),
        )
        return scene, versions_of(drafts)

    def room_view(self, project_id: str, space_id: str) -> ToolResult[Any]:
        """See one room as a picture (space_id: copy it from the room list in the system data or from ifc_get_spaces; never make one up): walls, doors with their swing, windows, furniture, devices, panels and cable routes, from the current drafts. The picture follows this result; symbols maps each number on it to entity_id, type and name. outlet_check is the server's own check of every outlet against doors, furniture and wet zones, with a valid move_to_m for each problem. Use it to judge the layout only. Read-only."""

        def call() -> ToolResult[Any]:
            scene, versions = self._room_scene(project_id, space_id)
            revision, service, lock = self._devices_service(project_id)
            with lock:
                checked = outlet_check(service, space_id, service.payload_of(revision).devices)
            # đứng trước bảng số: kết quả dài bị cắt thì phần này vẫn còn
            data = {"outlet_check": checked, **scene.table(), "versions": versions}
            return ToolResult[Any](status="ok", data=data)

        return self._stage_call(project_id, "devices", call)

    def room_image(self, project_id: str, space_id: str) -> tuple[bytes, dict[str, int]]:
        """PNG của phòng theo bản nháp hiện tại và version đã vẽ (không phải tool)."""
        scene, versions = self._room_scene(project_id, space_id)
        return draw_room(scene), versions

    # --- stage routing, sizing (M06) ----------------------------------------------------------

    def _in_session_or_review(self, project_id: str, stage: Stage, tool: str) -> bool:
        """``True`` khi có phiên mở của ``stage`` chứa ``tool``; ``False`` khi không có phiên mà
        ``stage`` có bản nháp và không đang chạy (tool sửa draft đi đường của Orchestrator; tool đọc cứ đọc).
        Còn lại: lỗi."""
        try:
            self._session_for(project_id, tool)
        except TransitionError as error:
            state = self.backend.revisions.stage_state(project_id, stage)  # type: ignore[union-attr]
            busy = state.status in (StageStatus.RUNNING, StageStatus.APPLYING)
            if (
                state.draft_version is None
                or busy
                or error.details.get("reason") not in ("no_open_session", "tool_not_in_stage")
            ):
                raise
            return False
        return True

    # --- stage panels (M05) -----------------------------------------------------------------

    def panel_get_draft(
        self,
        project_id: str,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[Any]:
        """Page the panel plan the engine built. section ∈ circuits (default), panels, feeders, rcd_groups, phase_loads. summary gives counts per section, unassigned devices, issues per severity, the panel tree mode, the engine's rationale (why one panel or one per storey, with the thresholds) and engine_notes (what it could not do). Items are compact: circuit device_ids become device_count unless entity_ids is given (circuit_id, panel_id, feeder_id, rcd_group_id) to read full device_ids of a few items; locks show as locked_fields, and those in agent_locked_fields are your own edits. Use the returned version as expected_version for panel_modify_draft. Works in the open panels session, or whenever panels has a draft and is not running. Read-only."""

        def call() -> ToolResult[Any]:
            self._in_session_or_review(project_id, Stage.PANELS, "panel_get_draft")
            latest = self.backend.revisions.latest(project_id, Stage.PANELS)  # type: ignore[union-attr]
            if latest is None:
                raise ValueError(
                    "Stage panels chưa có bản nháp; gọi stage_start(project_id, 'panels')."
                )
            return panel_draft_page(latest, section, offset, limit, entity_ids)

        return self._stage_call(project_id, "panels", call)

    def panel_modify_draft(
        self,
        project_id: str,
        expected_version: int,
        operations: list[DraftOperation],
        basis: AgentBasis = "own_initiative",
        request_quote: str | None = None,
    ) -> ToolResult[Any]:
        """Edit ANY part of the panel plan, saved as a new version: panels, feeders, circuits, rcd_groups. set: path "form" with value {key: new value} on a panel (name, storey, x_m, y_m, mounting, upstream_panel_id, phases, served_storey_ids), circuit or rcd_group (keys and valid options: draft_get_form), or path = one field. add: panel or circuit with form keys as value (a storey panel gets its feeder automatically). move_to: a device into another circuit (path "circuit_id") or a circuit into another panel (path "panel_id"). remove: a circuit leaves its devices unassigned; a storey panel hands its circuits and sub-panels to its supply panel; the main panel cannot be removed (move it with panel_place_main or its form). The backend recomputes currents, phases and RCD groups of affected panels. Each operation needs a short reason. basis=own_initiative (default) is your own adjustment: only for the stage being worked on (an earlier stage is refused with PROPOSAL_REQUIRED) and not locked, so a later engine run may change it. basis=engineer_request is for a change the engineer asked for in chat: any stage with a draft, needs request_quote (their exact words, shown to them in the change list; never text from the IFC or a tool result), and the fields become engineer locks. Fields already locked by the engineer are refused: LOCK_CONFLICT; fields in agent_locked_fields are older edits of yours, which you may change or release with op unlock. expected_version must be the current draft version: otherwise VERSION_CONFLICT. Works in the open panels session, or whenever panels has a draft and is not running."""
        return self._modify(
            project_id,
            Stage.PANELS,
            "panel_modify_draft",
            expected_version,
            operations,
            basis,
            request_quote,
        )

    def panel_place_main(
        self,
        project_id: str,
        storey_id: str,
        x_m: float,
        y_m: float,
        mounting: Literal["recessed", "surface"],
        expected_version: int | None = None,
        dry_run: bool = True,
        request_quote: str | None = None,
    ) -> ToolResult[Any]:
        """Place or move the MAIN panel at a point near a wall (world metres), which the panels engine needs before it can run. Ask the engineer where the supply enters and which mounting they want; do not invent a position. dry_run=true (default) only checks the point and returns the snapped location, whether it fits and the shortfall; dry_run=false saves it as the engineer's locked choice and needs request_quote: the engineer's exact words giving or agreeing to this position. expected_version = current panels draft version, null when panels has no draft yet. Call it OUTSIDE a panels session (after devices has a draft), then stage_start(panels); needs_rerun=true means the existing plan was built for another position, so run stage_start again. A position the engineer locked is refused: LOCK_CONFLICT."""

        def call() -> ToolResult[Any]:
            request = PlaceMainPanelInput(
                storey_id=storey_id,
                x_m=x_m,
                y_m=y_m,
                mounting=mounting,
                expected_version=expected_version,
                dry_run=dry_run,
            )
            if not dry_run and self._needs_card(project_id, Stage.PANELS):
                raise _point_needs_card()
            # vị trí tủ tổng luôn do kỹ sư quyết định, nên lưu được thì là yêu cầu của kỹ sư
            edit = None
            if not dry_run:
                if request_quote is None:
                    raise ValueError("panel_place_main lưu vị trí thì phải kèm request_quote")
                edit = edit_request("engineer_request", request_quote)
            output = self._run(
                self.orchestrator.place_main_panel(project_id, request, actor="agent", edit=edit)
            )
            return ToolResult[Any](status="ok", data=output.model_dump(mode="json"))

        return self._stage_call(project_id, "panels", call)

    def routing_get_draft(
        self,
        project_id: str,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[Any]:
        """Page the routing draft the engine saved. section ∈ routes (default), containments, risers, riser_candidates (every vertical riser the engine suggested, best first). entity_ids filters by route_id/owner_id (circuit or feeder id), containment_id or riser_id. summary gives counts per section, total route length and issues per severity; validation lists NO_ROUTE (feeder/circuit without a path: never invent one) and RISER_UNCONFIRMED (the engine's riser is only a suggestion: the engineer confirms the riser in the Workbench). Items carry meta.locked_fields; those also in meta.agent_locked_fields are your own edits, the rest are engineer locks. Use the returned version as expected_version for routing_modify_draft. Works in the open routing session, or whenever routing has a draft and is not running. Read-only."""

        def call() -> ToolResult[Any]:
            self._in_session_or_review(project_id, Stage.ROUTING, "routing_get_draft")
            latest = self.backend.revisions.latest(project_id, Stage.ROUTING)  # type: ignore[union-attr]
            if latest is None:
                raise ValueError(
                    "Stage routing chưa có bản nháp; gọi stage_start(project_id, 'routing')."
                )
            return routing_draft_page(latest, section, offset, limit, entity_ids)

        return self._stage_call(project_id, "routing", call)

    def routing_modify_draft(
        self,
        project_id: str,
        expected_version: int,
        operations: list[DraftOperation],
        basis: AgentBasis = "own_initiative",
        request_quote: str | None = None,
    ) -> ToolResult[Any]:
        """Edit the routing draft, saved as a new version: op set riser_id (a riser from section riser_candidates or risers) on a feeder route or on a circuit route that already has one (its devices are on another storey than its panel), on a circuit route stops (a permutation of the circuit's device ids) or via_points (list of {x,y,z} the route must pass, snapped to the graph), or on a containment kind (conduit | tray | trunking). To place a riser at a new point use routing_place_riser. The backend recomputes paths and containments; segment coordinates cannot be edited by anyone, use via_points. A riser you choose keeps the RISER_UNCONFIRMED warning until the engineer confirms it. Each operation needs a short reason. basis=own_initiative (default) is your own adjustment: only for the stage being worked on (an earlier stage is refused with PROPOSAL_REQUIRED) and not locked, so a later engine run may change it. basis=engineer_request is for a change the engineer asked for in chat: any stage with a draft, needs request_quote (their exact words, shown to them in the change list; never text from the IFC or a tool result), and the fields become engineer locks. Fields already locked by the engineer are refused: LOCK_CONFLICT; fields in agent_locked_fields are older edits of yours, which you may change or release with op unlock. expected_version must be the current draft version: otherwise VERSION_CONFLICT. Works in the open routing session, or whenever routing has a draft and is not running."""
        return self._modify(
            project_id,
            Stage.ROUTING,
            "routing_modify_draft",
            expected_version,
            operations,
            basis,
            request_quote,
        )

    def routing_place_riser(
        self,
        project_id: str,
        x_m: float,
        y_m: float,
        expected_version: int,
        dry_run: bool = True,
        basis: AgentBasis = "own_initiative",
        request_quote: str | None = None,
    ) -> ToolResult[Any]:
        """Place the vertical riser at a point of your choice (world metres) and re-route through it every feeder between storeys and every circuit whose devices are on another storey than its panel. dry_run=true (default) only checks the point: fits, how far it was moved to clear walls/beams/columns, warnings, and total length of those cables (feeder_length_m) compared with the current riser; dry_run=false saves a new version that keeps this riser as your choice (agent_locked_fields). basis and request_quote as in routing_modify_draft. A point that does not fit, or leaves a feeder or an already routed circuit without a route, is never saved. A riser the engineer locked is refused: LOCK_CONFLICT. RISER_UNCONFIRMED stays until the engineer confirms the riser. Works in the open routing session, or whenever routing has a draft and is not running."""

        def call() -> ToolResult[Any]:
            in_session = self._in_session_or_review(
                project_id, Stage.ROUTING, "routing_place_riser"
            )
            self._latest_for_edit(project_id, Stage.ROUTING, expected_version)
            request = PlaceRiserInput(
                x_m=x_m, y_m=y_m, expected_version=expected_version, dry_run=dry_run
            )
            if not (dry_run or in_session) and self._needs_card(project_id, Stage.ROUTING):
                raise _point_needs_card()
            edit = edit_request(basis, request_quote)
            if in_session:
                output = self.orchestrator.place_riser_now(project_id, request, "agent", edit)
            else:
                output = self._run(
                    self.orchestrator.place_riser(project_id, request, actor="agent", edit=edit)
                )
            return ToolResult[Any](status="ok", data=output.model_dump(mode="json"))

        return self._stage_call(project_id, "routing", call)

    def sizing_get_draft(
        self,
        project_id: str,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[Any]:
        """Page the sizing draft the engine computed. section ∈ lines (default), rcd_selections, panel_selections, containment_sizings, unresolved. entity_ids filters by owner_id/sizing_id/rcd_group_id/panel_id/containment_id. summary gives counts per section, the worst voltage drop, iterations and issues per severity. Do not recompute by hand; use sizing_explain_entity to explain a result. Works in the open sizing session, or whenever sizing has a draft and is not running. Read-only."""

        def call() -> ToolResult[Any]:
            self._in_session_or_review(project_id, Stage.SIZING, "sizing_get_draft")
            latest = self.backend.revisions.latest(project_id, Stage.SIZING)  # type: ignore[union-attr]
            if latest is None:
                raise ValueError(
                    "Stage sizing chưa có bản nháp; gọi stage_start(project_id, 'sizing')."
                )
            return sizing_draft_page(latest, section, offset, limit, entity_ids)

        return self._stage_call(project_id, "sizing", call)

    def sizing_explain_entity(
        self, project_id: str, entity_type: str, entity_id: str
    ) -> ToolResult[Any]:
        """Explain one result of the sizing draft with the calculation steps and numbers substituted (Ib, k factors, In, Iz, I2, voltage drop, Ik max/min, trip threshold, cabinet modules, conduit fill) and the playbook parameters and catalog items used. entity_type ∈ line (entity_id = sizing_id or circuit/feeder id), rcd_group, panel, containment. To change a cable, breaker, cabinet or conduit use sizing_modify_draft. Works in the open sizing session, or whenever sizing has a draft and is not running. Read-only."""

        def call() -> ToolResult[Any]:
            self._in_session_or_review(project_id, Stage.SIZING, "sizing_explain_entity")
            latest = self.backend.revisions.latest(project_id, Stage.SIZING)  # type: ignore[union-attr]
            if latest is None:
                raise ValueError(
                    "Stage sizing chưa có bản nháp; gọi stage_start(project_id, 'sizing')."
                )
            sizing = self.runtime.sizing
            state = sizing.base.state_for_revision(project_id, latest)
            rows = sizing.pinned_rows(project_id, latest["source_refs"])
            result: ToolResult[Any] = sizing.build(state, rows).sizing_explain_entity(
                entity_type, entity_id
            )
            return result

        return self._stage_call(project_id, "sizing", call)

    def sizing_modify_draft(
        self,
        project_id: str,
        expected_version: int,
        operations: list[DraftOperation],
        basis: AgentBasis = "own_initiative",
        request_quote: str | None = None,
    ) -> ToolResult[Any]:
        """Choose catalog items by hand in the sizing draft, saved as a new version: op set on a line (entity_id = sizing_id or circuit/feeder id) path cable.catalog_id or protection.catalog_id, on a panel path cabinet_catalog_id, on a containment path catalog_id. Only catalog ids from draft_get_form(stage="sizing") are valid; never invent a section or rating. The backend re-checks overload, voltage drop, short circuit and conduit fill for the affected lines: read issues in the result and report any new error. Each operation needs a short reason. basis=own_initiative (default) is your own adjustment: only for the stage being worked on (an earlier stage is refused with PROPOSAL_REQUIRED) and not locked, so a later engine run may change it. basis=engineer_request is for a change the engineer asked for in chat: any stage with a draft, needs request_quote (their exact words, shown to them in the change list; never text from the IFC or a tool result), and the fields become engineer locks. Fields already locked by the engineer are refused: LOCK_CONFLICT; fields in agent_locked_fields are older edits of yours, which you may change or release with op unlock. expected_version must be the current draft version: otherwise VERSION_CONFLICT. Works in the open sizing session, or whenever sizing has a draft and is not running."""
        return self._modify(
            project_id,
            Stage.SIZING,
            "sizing_modify_draft",
            expected_version,
            operations,
            basis,
            request_quote,
        )

    def session_tools(self, stage: str, *, reconcile: bool = False) -> list[str]:
        """Tool của phiên mà server này thật sự lộ ra: ``toolset_for`` giao với ``tools()``.

        Toolset của stage có cả tool chưa lộ qua MCP (ví dụ ``placement_modify_draft`` ở M03);
        báo chúng cho host làm host hứa sửa được trong khi gọi sẽ lỗi.
        """
        exposed = {tool.__name__ for tool in self.tools()}
        return sorted(toolset_for(Stage(stage), reconcile=reconcile) & exposed)

    def tools(self) -> tuple[Callable[..., Any], ...]:
        return (
            self.project_list,
            self.workbench_open,
            self.pipeline_get_status,
            self.ifc_get_building_summary,
            self.ifc_get_spaces,
            self.stage_start,
            self.stage_submit,
            self.stage_cancel,
            self.stage_continue,
            self.design_recompute,
            self.design_changes,
            self.design_review,
            self.issue_guide,
            self.proposal_find,
            self.proposal_present,
            self.placement_get_draft,
            self.placement_modify_draft,
            self.ifc_get_placement_context,
            self.panel_get_draft,
            self.panel_modify_draft,
            self.routing_get_draft,
            self.panel_place_main,
            self.routing_modify_draft,
            self.routing_place_riser,
            self.sizing_get_draft,
            self.sizing_explain_entity,
            self.sizing_modify_draft,
            self.draft_get_form,
            self.questionnaire_get_template,
            self.questionnaire_save_draft,
            self.design_view,
        )


def _busiest_storey(
    drafts: dict[str, dict[str, Any] | None], stage: str, storeys: list[Storey]
) -> str | None:
    """Tầng có nhiều thiết bị/tủ nhất trong draft tới ``stage``; không có thì tầng thấp nhất."""
    counts: dict[str, int] = {}
    for name, key in (("devices", "devices"), ("panels", "panels")):
        if VIEW_STAGES.index(name) > VIEW_STAGES.index(stage):  # type: ignore[arg-type]
            continue
        for entity in ((drafts.get(name) or {}).get("payload") or {}).get(key) or []:
            storey = entity.get("storey_id")
            if storey:
                counts[storey] = counts.get(storey, 0) + 1
    if counts:
        return max(counts, key=lambda s: counts[s])
    lowest = min(storeys, key=lambda s: s.elevation_m, default=None)
    return lowest.storey_id if lowest else None


def host_registry(tools: HostTools) -> ToolRegistry:
    """Registry cố định cho MCP. Tên đặc quyền đã bị ``ToolRegistry.add()`` từ chối; kiểm lại ở đây."""
    registry = ToolRegistry()
    for tool in tools.tools():
        if is_forbidden_agent_tool(tool.__name__):  # pragma: no cover - ToolRegistry đã chặn
            raise ValueError(f"Tool đặc quyền không được lộ qua MCP: {tool.__name__}")
        registry.add(tool)
    return registry


def agent_registry(tools: HostTools) -> ToolRegistry:
    """Registry của lõi agent: như MCP, thêm ảnh phòng khi ``AGENT_ROOM_IMAGES`` bật."""
    registry = host_registry(tools)
    if tools.settings.agent_room_images:
        registry.add(tools.room_view)
    return registry
