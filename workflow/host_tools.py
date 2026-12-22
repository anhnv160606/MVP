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
Workbench-editor trong cùng tiến trình). Host luôn sửa với ``actor="agent"`` (không có tham số để đổi):
không thêm/sửa/xóa ổ cắm, đầu chờ, thiết bị điện; không đụng trường kỹ sư đã khóa.

M06 (quyết định người dùng 2026-12-22): ``routing`` = đọc + sửa nhỏ (``routing_get_draft``,
``routing_modify_draft``: ``stops``, ``via_points``, ``kind`` ống/máng; không đổi ``riser_id`` vì trục
là quyền kỹ sư, M23). ``sizing`` = đọc + giải thích (``sizing_get_draft``, ``sizing_explain_entity``);
muốn đổi thì ``pipeline_propose_change`` hoặc kỹ sư sửa ở Workbench. Tool đọc không mở IFC.

M05: ``panels`` = đọc + sửa nhỏ (``panel_get_draft``, ``panel_modify_draft``). Engine M20 dựng cả phương
án trong ``stage_start``; host không chọn cây tủ, không đặt tủ (``NO_AGENT_PANEL_TREE``: chỉ đổi tên tủ,
không đụng feeder, không khóa/mở khóa).

M04: bảng hỏi qua chat (``questionnaire_get_template``, ``questionnaire_save_draft``) không cần phiên
stage. Host chỉ thấy chỗ chưa điền sẵn từ IFC và chỉ lưu **nháp** (``questionnaire_drafts``); kỹ sư
kiểm tra và nộp ở Workbench. Không có tool nộp.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from typing import Any, Literal, TypeVar
from uuid import UUID

from pydantic import JsonValue

from config.settings import Settings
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
from contracts.pipeline import (
    PipelineStatusOutput,
    ProjectSummary,
    StageCloseOutput,
    StageSessionView,
    StageStartOutput,
    WorkbenchLink,
)
from contracts.placement import PlacedDevice, PlacementContext
from contracts.playbook import ObjectRule
from contracts.project import BuildingSummary, Space, Storey
from contracts.questionnaire import (
    NOTE_QUESTION_PREFIX,
    STATUS_QUESTION_PREFIX,
    Answer,
    DraftAnswer,
    ModelInventory,
    QuestionnaireDraft,
    QuestionnaireDraftSaveOutput,
    QuestionnaireHostView,
    QuestionnaireTemplateInput,
)
from contracts.views import DesignView
from database.artifact_store import ArtifactStore
from database.errors import StoreConflict, VersionConflict
from database.project_store import ProjectStore
from database.questionnaire_store import QuestionnaireStore
from database.stage_session_store import StageSession
from database.supabase_client import get_supabase_client
from ifc_engine.inventory import read_inventory
from tools.common.pipeline_tools import PipelineTools
from tools.common.playbook_tools import playbook_query_catalog
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase0.questionnaire_drafts import (
    answer_map,
    check_answer,
    draft_is_current,
    host_view,
    merge_answers,
    parse_draft,
)
from tools.phase0.questionnaire_get_template import questionnaire_get_template
from tools.phase1.placement_context import PlacementContextTools
from tools.phase1.placement_drafts import PlacementService
from tools.phase2.panel_drafts import agent_panel_refusal, panel_draft_page
from tools.phase2.panel_sld import sld_file_id
from tools.phase3.routing_drafts import routing_draft_page
from tools.phase3.sizing_drafts import sizing_draft_page
from tools.registry import ToolRegistry, is_forbidden_agent_tool
from tools.views.design_view import STAGES as VIEW_STAGES
from tools.views.design_view import build_design_view, view_rooms
from workflow.assembly import Runtime, build_runtime
from workflow.pipeline import StageStatus, TransitionError, toolset_for
from workflow.runtime import DevicesEditor, PlacementBackend
from workflow.stage_briefs import StageBriefs

log = logging.getLogger(__name__)

T = TypeVar("T")

SessionStage = Literal["devices", "panels", "routing", "sizing"]

# Việc cần làm theo ``reason`` của lỗi chuyển trạng thái (host đọc và làm theo).
NEXT_STEP: dict[str, str] = {
    "no_open_session": "Gọi stage_start(project_id, stage) để mở phiên trước.",
    "tool_not_in_stage": "Tool này không thuộc stage đang mở; xem danh sách tools trong kết quả stage_start.",
    "ambiguous_session": "Có nhiều phiên đang mở; nhờ kỹ sư hủy phiên thừa ở Workbench.",
    "no_runner": "Stage này chưa chạy được qua phiên.",
    "main_panel_missing": "Nhờ kỹ sư đặt tủ tổng trên mặt bằng ở Workbench rồi gọi lại stage_start.",
    "upstream_not_approved": "Stage trước chưa được duyệt; đưa review_url cho kỹ sư và chờ duyệt.",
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
        "sizing_query_catalog",
        "questionnaire_get_template",
        "panel_get_draft",
        "design_view",
    }
)
# Tool sửa draft chạy được cả khi stage ``in_review`` không có phiên (docs/mcp-architecture.md §4).
MODIFY_IN_REVIEW = frozenset(
    {"placement_modify_draft", "panel_modify_draft", "routing_modify_draft"}
)
# V10: tool đọc draft cũng chạy khi stage ``in_review`` không có phiên (để sửa theo góp ý kỹ sư).
READ_IN_REVIEW = frozenset(
    {"placement_get_draft", "panel_get_draft", "routing_get_draft", "sizing_get_draft"}
)

START_WAIT_S = 240.0  # V1: dưới giới hạn chờ tool 5 phút của Claude Code
MAX_ISSUES = 20  # issue lỗi/cảnh báo trả về mỗi lần; còn lại chỉ đếm
MAX_DRAFT_ANSWERS = 200  # câu trả lời mỗi lần questionnaire_save_draft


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


def issue_counts(issues: list[Issue]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for issue in issues:
        key = f"{issue.severity}:{issue.code}"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))


def compact_device(device: PlacedDevice, host_can_edit: bool) -> dict[str, Any]:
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
        "host_can_edit": host_can_edit,
    }
    if device.controls_device_ids:
        row["controls_device_ids"] = device.controls_device_ids
    if device.linked_device_ids:
        row["linked_device_ids"] = device.linked_device_ids
    if device.meta.locked_fields:
        row["locked_fields"] = device.meta.locked_fields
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
    ):
        if backend.projects is None or backend.revisions is None or backend.proposals is None:
            raise ValueError("HostTools cần backend có ProjectStore, RevisionStore, ProposalStore")
        self.backend, self.settings = backend, settings
        self.projects: ProjectStore = backend.projects
        self.runtime = runtime or build_runtime(backend)
        self.orchestrator = self.runtime.orchestrator
        self.briefs = briefs or StageBriefs(backend, self.runtime).brief
        self._loop: _LoopThread | None = None
        self._guard = threading.RLock()  # stage_start giữ khóa khi gọi _submit
        self._models: OrderedDict[tuple[str, ...], tuple[IfcInspection, threading.RLock]] = (
            OrderedDict()
        )
        # (project_id, model_revision) → kiểm kê IFC để điền sẵn phiếu (cache tái tạo được)
        self._inventories: OrderedDict[tuple[str, str], ModelInventory] = OrderedDict()
        # V1: lượt stage_start đang chạy engine (file IFC lớn) → gọi lại thì chờ tiếp đúng lượt đó
        self._starting: dict[tuple[str, str, bool], concurrent.futures.Future[Any]] = {}
        self.start_wait_s = START_WAIT_S

    def _run(self, coro: Coroutine[Any, Any, T]) -> T:
        return self._submit(coro).result()

    def _submit(self, coro: Coroutine[Any, Any, T]) -> concurrent.futures.Future[T]:
        with self._guard:
            if self._loop is None:
                self._loop = _LoopThread()
        return asyncio.run_coroutine_threadsafe(coro, self._loop.loop)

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
            # Stage chỉ dùng cho pipeline_propose_change (M02); đọc trạng thái không phụ thuộc stage.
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
        """Open a stage session (devices, panels, routing or sizing): checks the transition, pins the playbook, runs the stage's engines (they save one draft) and returns a brief, the engineer's feedback and accepted change proposals, and the tools usable in this session. The stage stays 'running' until stage_submit or stage_cancel. If a session for this stage is already open (lost chat, server restart) it returns that session again without re-running engines. reconcile=true re-checks a 'stale' stage against changed upstream data. On a large model the engine can take minutes: if it is not done within about 4 minutes the result is data.status='running' (no session yet); tell the engineer to wait and call stage_start again with the same arguments, which keeps waiting for the same run instead of starting a new one."""

        def call() -> ToolResult[Any]:
            target = Stage(stage)
            key = (project_id, str(stage), reconcile)
            with self._guard:
                pending = self._starting.get(key)
                if pending is None:
                    pending = self._submit(
                        self.orchestrator.open_session(project_id, target, reconcile=reconcile)
                    )
                    self._starting[key] = pending
            try:
                result = pending.result(timeout=self.start_wait_s)
            except concurrent.futures.TimeoutError:
                # V1: engine vẫn chạy (file IFC lớn); trả trước khi host AI hết giờ chờ tool
                return ToolResult[Any](
                    status="ok",
                    data={
                        "stage": str(stage),
                        "status": "running",
                        "next_step": (
                            "Engine vẫn đang chạy (file IFC lớn). Báo kỹ sư chờ, khoảng một phút "
                            "sau gọi lại stage_start với đúng tham số: lần gọi đó chờ tiếp lượt này, "
                            "không chạy lại engine."
                        ),
                    },
                )
            finally:
                with self._guard:
                    if pending.done() and self._starting.get(key) is pending:
                        del self._starting[key]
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
        """Close the open session of this stage and send its draft for review. If a new draft was saved during the session the stage becomes 'in_review' and review_url is returned: give it to the engineer, who reviews and approves in the Workbench (you cannot approve). Without a new draft (e.g. a read-only session) the stage returns to its previous status and the result is ok with an info issue NO_DRAFT_SAVED: not an error, nothing to fix."""

        def call() -> ToolResult[Any]:
            result = self._run(self.orchestrator.submit_session(project_id, Stage(stage)))
            if not result["saved"]:
                # V13: phiên chỉ đọc đóng lại không phải lỗi (không hiện "failed" ở host AI)
                return ToolResult[StageCloseOutput](
                    status="ok",
                    data=StageCloseOutput(
                        stage=Stage(stage),
                        status=result["status"],
                        saved=False,
                        next_step=(
                            "Phiên đã đóng, không có bản nháp mới (không phải lỗi). Muốn sửa thì gọi "
                            "stage_start rồi sửa bản nháp."
                        ),
                    ),
                    issues=[
                        Issue(
                            code="NO_DRAFT_SAVED",
                            severity=Severity.INFO,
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
                        "Tóm tắt kết quả và cảnh báo cho kỹ sư, đưa review_url, rồi dừng và chờ kỹ sư duyệt."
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

    def pipeline_propose_change(
        self,
        project_id: str,
        target_stage: Literal["devices", "panels", "routing", "sizing"],
        reason: str,
        evidence: list[Issue],
        suggested_actions: list[str],
    ) -> ToolResult[Any]:
        """Inside an open stage session: propose reopening an earlier (or the current) APPROVED stage when a problem cannot be solved in this stage, e.g. VOLTAGE_DROP_UNRESOLVABLE or no valid panel location. Creates a pending change proposal only; nothing changes until the engineer accepts it in the Workbench. evidence = the original issues (1-50), suggested_actions = concrete changes for the target stage (1-20), reason 10-1000 chars. Calling again with the same target and reason returns the existing pending proposal."""

        def call() -> ToolResult[Any]:
            session = self._session_for(project_id, "pipeline_propose_change")
            tools = PipelineTools(
                project_id,
                session.stage,
                projects=self.projects,
                revisions=self.backend.revisions,  # type: ignore[arg-type]
                proposals=self.backend.proposals,  # type: ignore[arg-type]
            )
            return tools.pipeline_propose_change(target_stage, reason, evidence, suggested_actions)

        return self._stage_call(project_id, target_stage, call)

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
            space_ids = {s.space_id for s in survey["spaces"]}
            accepted: list[tuple[Answer, Any]] = []
            rejected: list[Issue] = []
            seen: set[tuple[str, str | None]] = set()
            for answer in items:
                key = (answer.question_id, answer.scope_id)
                try:
                    if key in seen:
                        raise ValueError(f"{answer.question_id}: trả lời trùng trong cùng lần gọi")
                    seen.add(key)
                    accepted.append((answer, check_answer(answer, survey["snapshot"], space_ids)))
                except ValueError as error:
                    rejected.append(
                        Issue(
                            code=ErrorCode.INVALID_TOOL_CALL,
                            severity=Severity.ERROR,
                            message=str(error),
                            entity_type="question",
                            entity_id=answer.question_id,
                            data={"scope_id": answer.scope_id},
                        )
                    )
            if not accepted:
                return ToolResult[Any](status="error", issues=rejected)
            store: QuestionnaireStore = survey["store"]
            draft: QuestionnaireDraft | None = survey["draft"]
            for attempt in range(2):
                existing: list[DraftAnswer] = (
                    draft.answers if draft is not None and survey["draft_current"] else []
                )
                merged, saved, removed = merge_answers(existing, accepted)
                try:
                    row = store.save_draft(
                        project_id,
                        expected_version=draft.version if draft is not None else 0,
                        base_revision=survey["current_revision"],
                        model_revision=survey["model_revision"],
                        answers=merged,
                    )
                    break
                except VersionConflict:
                    if attempt:
                        raise
                    # một lần ghi khác vừa xen vào: đọc lại rồi ghép
                    draft = parse_draft(store.read_draft(project_id))
                    survey["draft_current"] = draft_is_current(
                        draft, survey["current_revision"], survey["model_revision"]
                    )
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
                saved=saved,
                removed=removed,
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
        """Inside an open devices session, or while devices is in_review: page the current device draft in compact rows (device_id, device_type, name, space_id, position_m, mounting_height_m, controls/linked ids, locked_fields, host_can_edit) plus counts by type, issue counts and the first errors/warnings. Filter by space_id (IfcSpace GlobalId from the brief) or entity_ids (device_id). limit 1-200. Use the returned version as expected_version for placement_modify_draft. Read-only."""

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
                page = [
                    compact_device(d, not service.is_engine_device(d))
                    for d in devices[offset : offset + limit]
                ]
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

    def placement_modify_draft(
        self, project_id: str, expected_version: int, operations: list[DraftOperation]
    ) -> ToolResult[Any]:
        """Small edits to LIGHTS and SWITCHES of the devices draft, saved as a new draft version: op set (path = position_m, host_id, orientation, name, controls_device_ids...; value = new value), add (value = placement proposal for a light or switch), remove (entity_id = device_id). Each operation needs a short reason. Works in an open devices session, or while devices is in_review (engineer feedback). Outlets, junction boxes and appliances (incl. outdoor units, water heaters, fans) belong to the engines and the engineer: refused. Fields in locked_fields belong to the engineer: LOCK_CONFLICT. expected_version must be the current draft version (placement_get_draft or pipeline_get_status): otherwise VERSION_CONFLICT. Re-running stage_start overwrites your edits; only engineer edits in the Workbench are kept."""

        def call() -> ToolResult[Any]:
            try:
                self._session_for(project_id, "placement_modify_draft")
            except TransitionError as error:
                state = self.backend.revisions.stage_state(project_id, Stage.DEVICES)  # type: ignore[union-attr]
                if state.status != StageStatus.IN_REVIEW or error.details.get("reason") not in (
                    "no_open_session",
                    "tool_not_in_stage",
                ):
                    raise
                # in_review: đi đường sửa draft của Orchestrator (kiểm tra plan/version hiện tại).
                revision = self.backend.revisions.latest(project_id, Stage.DEVICES)  # type: ignore[union-attr]
                output = self._run(
                    self.orchestrator.modify_draft(
                        project_id,
                        Stage.DEVICES,
                        str(revision["plan_id"]) if revision else "",
                        expected_version,
                        [
                            DraftOperation.model_validate(op).model_dump(mode="json")
                            for op in operations
                        ],
                        actor="agent",
                    )
                )
            else:
                _revision, service, lock = self._devices_service(project_id)
                with lock:
                    output = service.modify(expected_version, operations, "agent").model_dump(
                        mode="json"
                    )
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
            )

        return self._stage_call(project_id, "devices", call)

    def ifc_get_placement_context(self, project_id: str, space_id: str) -> ToolResult[Any]:
        """Inside an open devices session: geometry of one room (IfcSpace GlobalId from the brief) in world metres: footprint, floor/ceiling heights, bounding walls usable as hosts, ceiling host ids, doors/windows (with handle side), furniture hints and the devices already in the draft for this room. Use it to explain a position or to pick a valid point for a light/switch edit. The first call on a large model can take minutes (door geometry). Read-only."""

        def call() -> ToolResult[Any]:
            self._session_for(project_id, "ifc_get_placement_context")
            _revision, service, lock = self._devices_service(project_id)
            with lock:
                result: ToolResult[PlacementContext] = PlacementContextTools(
                    service
                ).ifc_get_placement_context(space_id)
            return result

        return self._stage_call(project_id, "devices", call)

    # --- stage routing, sizing (M06) ----------------------------------------------------------

    def _in_session_or_review(self, project_id: str, stage: Stage, tool: str) -> bool:
        """``True`` khi có phiên mở của ``stage`` chứa ``tool``; ``False`` khi không có phiên mà
        ``stage`` đang ``in_review`` (tool sửa draft đi đường của Orchestrator). Còn lại: lỗi."""
        try:
            self._session_for(project_id, tool)
        except TransitionError as error:
            state = self.backend.revisions.stage_state(project_id, stage)  # type: ignore[union-attr]
            if state.status != StageStatus.IN_REVIEW or error.details.get("reason") not in (
                "no_open_session",
                "tool_not_in_stage",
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
        """Inside an open panels session, or while panels is in_review: page the panel plan the engine built. section ∈ circuits (default), panels, feeders, rcd_groups, phase_loads. summary gives counts per section, unassigned devices, issues per severity, the panel tree mode, the engine's rationale (why one panel or one per storey, with the thresholds) and engine_notes (what it could not do). Items are compact: circuit device_ids become device_count unless entity_ids is given (circuit_id, panel_id, feeder_id, rcd_group_id) to read full device_ids of a few items; engineer locks show as locked_fields. Use the returned version as expected_version for panel_modify_draft. Read-only."""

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
        self, project_id: str, expected_version: int, operations: list[DraftOperation]
    ) -> ToolResult[Any]:
        """Small edits to the panel plan as a new version, each with a short reason given by the engineer: set on a circuit (name, phases, device_ids) or rcd_group; move_to a device into another circuit (path "circuit_id", value = target circuit_id) or a circuit into another panel (path "panel_id", value = target panel_id); add/remove a circuit or rcd_group. Panels: only set name. The panel tree, feeders, panel positions and the main panel belong to the engine and the engineer: anything else on a panel or feeder, and lock/unlock, is refused with NO_AGENT_PANEL_TREE (ask the engineer to change the panel tree mode and re-run in the Workbench). The backend recomputes currents, phases and RCD groups of affected panels. Fields in locked_fields belong to the engineer: LOCK_CONFLICT. expected_version must be the current draft version: otherwise VERSION_CONFLICT. Works in an open panels session, or while panels is in_review (engineer feedback)."""

        def call() -> ToolResult[Any]:
            ops = [DraftOperation.model_validate(op) for op in operations]
            for op in ops:
                refusal = agent_panel_refusal(op)
                if refusal is not None:
                    raise ValueError(refusal)
            in_session = self._in_session_or_review(project_id, Stage.PANELS, "panel_modify_draft")
            revisions = self.backend.revisions
            latest = revisions.latest(project_id, Stage.PANELS)  # type: ignore[union-attr]
            if latest is None:
                raise ValueError(
                    "Stage panels chưa có bản nháp; gọi stage_start(project_id, 'panels')."
                )
            dumped = [op.model_dump(mode="json") for op in ops]
            if in_session:
                panels = self.runtime.panels
                context = panels.pinned_context(project_id, latest["payload"]["context_id"])
                state = panels.state_for_revision(project_id, latest)
                service, *_ = panels.service(state, context)
                result, notes = service.modify(expected_version, dumped, "agent")
                output: dict[str, Any] = {**result.model_dump(mode="json"), "assumptions": notes}
            else:
                output = self._run(
                    self.orchestrator.modify_draft(
                        project_id,
                        Stage.PANELS,
                        str(latest["plan_id"]),
                        expected_version,
                        dumped,
                        actor="agent",
                    )
                )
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

        return self._stage_call(project_id, "panels", call)

    def routing_get_draft(
        self,
        project_id: str,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[Any]:
        """Inside an open routing session, or while routing is in_review: page the routing draft the engine saved. section ∈ routes (default), containments, risers, riser_candidates (every vertical riser the engine suggested, best first). Without entity_ids items are compact (routes: no segment coordinates, only segment_count, storey_ids, containment_ids; containments: path_points count); entity_ids filters by route_id/owner_id (circuit or feeder id), containment_id or riser_id and returns full geometry. summary gives counts per section, total route length and issues per severity; validation lists NO_ROUTE (feeder/circuit without a path: never invent one) and RISER_UNCONFIRMED (the engine's riser is only a suggestion: the engineer picks and locks the riser in the Workbench). Items carry meta.locked_fields (engineer locks). Use the returned version as expected_version for routing_modify_draft. Read-only."""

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
        self, project_id: str, expected_version: int, operations: list[DraftOperation]
    ) -> ToolResult[Any]:
        """Small edits to the routing draft as a new version, each with a short reason: op set on a circuit route stops (value = a permutation of the circuit's device ids) or via_points (value = list of {x,y,z} the route must pass, snapped to the graph), or on a containment kind (conduit | tray | trunking). The backend recomputes paths and containments. The vertical riser (riser_id) belongs to the engineer, who picks and locks it in the Workbench: refused with NO_AGENT_RISER; suggest a riser in words instead. Segment coordinates cannot be edited. Fields in locked_fields belong to the engineer: LOCK_CONFLICT. expected_version must be the current draft version: otherwise VERSION_CONFLICT. Works in an open routing session, or while routing is in_review (engineer feedback)."""

        def call() -> ToolResult[Any]:
            ops = [DraftOperation.model_validate(op) for op in operations]
            for op in ops:
                if op.entity_type == "route" and op.path == "riser_id":
                    raise ValueError(
                        "NO_AGENT_RISER: trục đứng do kỹ sư chọn và khóa trên mặt bằng "
                        "Workbench; host không đổi riser_id. Gợi ý trục cho kỹ sư bằng lời."
                    )
            in_session = self._in_session_or_review(
                project_id, Stage.ROUTING, "routing_modify_draft"
            )
            revisions = self.backend.revisions
            latest = revisions.latest(project_id, Stage.ROUTING)  # type: ignore[union-attr]
            if latest is None:
                raise ValueError(
                    "Stage routing chưa có bản nháp; gọi stage_start(project_id, 'routing')."
                )
            dumped = [op.model_dump(mode="json") for op in ops]
            if in_session:
                routing = self.runtime.routing
                state = routing.base.state_for_revision(project_id, latest)
                rows = routing.pinned_rows(project_id, latest["source_refs"])
                _tools, service = routing.build(state, rows)
                result, notes = service.modify(expected_version, dumped, "agent")
                output: dict[str, Any] = {
                    **result.model_dump(mode="json"),
                    "assumptions": notes,
                }
            else:
                output = self._run(
                    self.orchestrator.modify_draft(
                        project_id,
                        Stage.ROUTING,
                        str(latest["plan_id"]),
                        expected_version,
                        dumped,
                        actor="agent",
                    )
                )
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

        return self._stage_call(project_id, "routing", call)

    def sizing_get_draft(
        self,
        project_id: str,
        section: str | None = None,
        offset: int = 0,
        limit: int = 50,
        entity_ids: list[str] | None = None,
    ) -> ToolResult[Any]:
        """Inside an open sizing session, or while sizing is in_review: page the sizing draft the engine computed. section ∈ lines (default), rcd_selections, panel_selections, containment_sizings, unresolved. entity_ids filters by owner_id/sizing_id/rcd_group_id/panel_id/containment_id. summary gives counts per section, the worst voltage drop, iterations and issues per severity. Do not recompute by hand; use sizing_explain_entity to explain a result. Read-only."""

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
        """Inside an open sizing session: explain one result of the sizing draft with the calculation steps and numbers substituted (Ib, k factors, In, Iz, I2, voltage drop, Ik max/min, trip threshold, cabinet modules, conduit fill) and the playbook parameters and catalog items used. entity_type ∈ line (entity_id = sizing_id or circuit/feeder id), rcd_group, panel, containment. To change a result, propose it with pipeline_propose_change or ask the engineer to edit in the Workbench. Read-only."""

        def call() -> ToolResult[Any]:
            self._session_for(project_id, "sizing_explain_entity")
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

    def sizing_query_catalog(
        self,
        project_id: str,
        category: Literal["cable", "protective_device", "cabinet", "conduit", "tray", "fitting"],
        filters: dict[str, JsonValue] | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> ToolResult[Any]:
        """Inside an open sizing session: look up catalog items of the playbook pinned for this sizing draft, so you quote real catalog_ids instead of guessing them. category ∈ cable, protective_device, cabinet, conduit, tray, fitting. filters match spec keys exactly (e.g. {"kind": "mcb", "poles": 1}); suffix _min/_max bounds a numeric spec (e.g. {"in_a_min": 10}). An unknown filter key returns the valid keys. Use the ids in pipeline_propose_change or tell the engineer which item to pick in the Workbench. Read-only."""

        def call() -> ToolResult[Any]:
            self._session_for(project_id, "sizing_query_catalog")
            latest = self.backend.revisions.latest(project_id, Stage.SIZING)  # type: ignore[union-attr]
            if latest is None:
                raise ValueError(
                    "Stage sizing chưa có bản nháp; gọi stage_start(project_id, 'sizing')."
                )
            repository = self.runtime.sizing.base.playbook
            if repository is None:
                raise ValueError("Server chưa cấu hình playbook")
            snapshot = repository.load(latest["source_refs"]["playbook_revision"])
            result: ToolResult[Any] = playbook_query_catalog(
                snapshot, category, filters, offset, limit
            )
            return result

        return self._stage_call(project_id, "sizing", call)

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
            self.pipeline_propose_change,
            self.placement_get_draft,
            self.placement_modify_draft,
            self.ifc_get_placement_context,
            self.panel_get_draft,
            self.panel_modify_draft,
            self.routing_get_draft,
            self.routing_modify_draft,
            self.sizing_get_draft,
            self.sizing_explain_entity,
            self.sizing_query_catalog,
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
