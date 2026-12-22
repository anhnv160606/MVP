"""Brief của phiên stage cho host AI (M02, docs/mcp-architecture.md §4).

Brief dựng lại mỗi lần ``stage_start`` từ draft hiện tại và nguồn đã ghim của phiên (quyết định người
dùng 2026-12-21: không lưu brief trong ``stage_sessions``). Gọi lại sau khi mất chat vì vậy thấy cả
những chỗ đã sửa trong phiên.
"""

from __future__ import annotations

from typing import Any

from contracts.common import Stage
from database.stage_session_store import StageSession
from workflow.assembly import Runtime
from workflow.briefs import device_brief, panel_brief, room_index, sizing_brief
from workflow.runtime import DevicesEditor, PlacementBackend


class StageBriefs:
    def __init__(self, backend: PlacementBackend, runtime: Runtime):
        self.backend, self.runtime = backend, runtime

    def brief(self, project_id: str, session: StageSession) -> dict[str, Any]:
        view = self.runtime.orchestrator.state_view(project_id)
        if session.stage == Stage.DEVICES:
            return self._devices(project_id, view, session)
        if session.stage == Stage.PANELS:
            return self._panels(project_id, view, session)
        if session.stage == Stage.SIZING:
            draft = self.backend.revisions.latest(project_id, Stage.SIZING) or {}  # type: ignore[union-attr]
            return sizing_brief(view, draft, session.feedback)
        return {"project_id": project_id, "engineer_feedback": session.feedback}

    def _devices(
        self, project_id: str, view: dict[str, Any], session: StageSession
    ) -> dict[str, Any]:
        revision = self.backend.revisions.latest(project_id, Stage.DEVICES)  # type: ignore[union-attr]
        if revision is None:
            return {
                "project_id": project_id,
                "current_plan": None,
                "engineer_feedback": session.feedback,
            }
        editor = self.runtime.orchestrator.editors[Stage.DEVICES]
        if not isinstance(
            editor, DevicesEditor
        ):  # pragma: no cover - build_runtime luôn dùng DevicesEditor
            raise TypeError("devices editor không hỗ trợ brief")
        service, lock = editor.service_for(project_id, revision)
        with lock:
            return device_brief(
                view,
                service.payload_of(revision),
                room_index(service),
                session.feedback,
                service.answers,
            )

    def _panels(
        self, project_id: str, view: dict[str, Any], session: StageSession
    ) -> dict[str, Any]:
        panels = self.runtime.panels
        state = {
            **self.backend.runtime_state(project_id),
            "playbook_revision": session.playbook_revision,
        }
        context = panels.build_context(state, panels.approved_devices(project_id))
        return panel_brief(view, context, session.feedback)
