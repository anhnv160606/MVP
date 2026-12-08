"""Chế độ dev/test (F044, docs/architecture.md §10.9): xem ứng viên ổ cắm và slot LLM đã chọn.

Chỉ đọc. Nguồn ghim: draft devices mới nhất nếu có (đúng playbook/model LLM đã thấy), chưa có draft
thì snapshot playbook hiện tại của project.
"""

from __future__ import annotations

from typing import Any

from contracts.common import Stage
from tools.phase1.candidate_view import candidate_view
from tools.phase1.room_tools import RoomTools


class DevCandidates:
    def __init__(self, backend: Any, traces: Any = None):
        self.backend = backend
        self.traces = traces

    def _state(self, project_id: str) -> dict[str, Any]:
        latest = self.backend.revisions.latest(project_id, Stage.DEVICES)
        if latest is not None:
            return self.backend.state_for_revision(project_id, latest)
        state = self.backend.runtime_state(project_id)
        state["playbook_revision"] = self.backend.playbook.snapshot(project_id).playbook_revision
        return state

    def _tools(self, project_id: str) -> RoomTools:
        return RoomTools(self.backend.service(self._state(project_id)))

    def rooms(self, project_id: str) -> list[dict[str, Any]]:
        service = self._tools(project_id).service
        return [
            {
                "space_id": s.space_id,
                "name": s.long_name or s.name,
                "storey_id": s.storey_id,
            }
            for s in sorted(service.spaces(), key=lambda s: (s.storey_id, s.long_name or s.name))
        ]

    def view(self, project_id: str, space_id: str) -> dict[str, Any]:
        tools = self._tools(project_id)
        view = candidate_view(tools, space_id)
        latest = tools.service.latest()
        view["draft"] = (
            None if latest is None else {"plan_id": latest["plan_id"], "version": latest["version"]}
        )
        view["agent_run_id"] = None
        if self.traces is not None:
            runs = self.traces.list_runs(project_id=project_id, stage=Stage.DEVICES, limit=1)
            view["agent_run_id"] = runs[0].id if runs else None
        return view
