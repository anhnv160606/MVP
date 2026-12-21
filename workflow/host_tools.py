"""Tool chỉ đọc cho host AI qua MCP (M01, docs/mcp-architecture.md §5).

Khác ``ToolRegistry`` dựng theo lượt chạy (``workflow/runtime*.py``, tham số bind sẵn), registry ở
đây **cố định** và mọi tool theo project nhận ``project_id`` tường minh: host có thể giữ danh sách
tool cũ, nên không ẩn/hiện tool theo stage. Server kiểm tra project tồn tại ở mọi lần gọi; project
không tồn tại trả ``ToolResult`` lỗi ``INVALID_TOOL_CALL`` (không phải stack trace).

``mcp_server/`` chỉ chuyển đổi registry này sang tool MCP (``mcp_server/adapter.py``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar
from uuid import UUID

from config.settings import Settings
from contracts.common import ErrorCode, Issue, Severity, Stage, ToolResult
from contracts.pipeline import PipelineStatusOutput, ProjectSummary, WorkbenchLink
from contracts.playbook import ObjectRule
from contracts.project import BuildingSummary, Space
from database.project_store import ProjectStore
from database.questionnaire_store import QuestionnaireStore
from database.supabase_client import get_supabase_client
from tools.common.pipeline_tools import PipelineTools
from tools.phase0.ifc_inspect import IfcInspection
from tools.registry import ToolRegistry, is_forbidden_agent_tool
from workflow.runtime import PlacementBackend

log = logging.getLogger(__name__)

T = TypeVar("T")

# Tool chỉ đọc (annotation ``readOnlyHint=true``); tool khác được coi là tool ghi.
READ_ONLY_TOOLS = frozenset(
    {
        "project_list",
        "workbench_open",
        "pipeline_get_status",
        "ifc_get_building_summary",
        "ifc_get_spaces",
    }
)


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


class HostTools:
    """Năm tool chỉ đọc của M01 trên một ``PlacementBackend``."""

    MAX_MODELS = 3  # IfcInspection giữ model ifcopenshell trong RAM; cache tái tạo được

    def __init__(self, backend: PlacementBackend, settings: Settings):
        if backend.projects is None or backend.revisions is None or backend.proposals is None:
            raise ValueError("HostTools cần backend có ProjectStore, RevisionStore, ProposalStore")
        self.backend, self.settings = backend, settings
        self.projects: ProjectStore = backend.projects
        self._guard = threading.Lock()
        self._models: OrderedDict[tuple[str, ...], tuple[IfcInspection, threading.RLock]] = (
            OrderedDict()
        )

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

    def tools(self) -> tuple[Callable[..., Any], ...]:
        return (
            self.project_list,
            self.workbench_open,
            self.pipeline_get_status,
            self.ifc_get_building_summary,
            self.ifc_get_spaces,
        )


def host_registry(tools: HostTools) -> ToolRegistry:
    """Registry cố định cho MCP. Tên đặc quyền đã bị ``ToolRegistry.add()`` từ chối; kiểm lại ở đây."""
    registry = ToolRegistry()
    for tool in tools.tools():
        if is_forbidden_agent_tool(tool.__name__):  # pragma: no cover - ToolRegistry đã chặn
            raise ValueError(f"Tool đặc quyền không được lộ qua MCP: {tool.__name__}")
        registry.add(tool)
    return registry
