"""Dựng ``Orchestrator`` với runner/applier/editor của mọi stage (dùng chung Workbench và MCP).

Workbench (``api/app.py``) và MCP server (``workflow/host_tools.py``) có thể chạy ở hai tiến trình;
cả hai dựng Orchestrator từ đây để cùng runner và cùng bảng ``stage_sessions`` (M02).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from contracts.common import Stage
from database.proposal_store import ProposalStore
from database.stage_session_store import StageSessionStore
from workflow.orchestrator import Orchestrator
from workflow.runtime import DevicesApplier, DevicesEditor, DevicesRunner
from workflow.runtime_export import ProjectExporter
from workflow.runtime_panels import PanelBackend, PanelsApplier, PanelsEditor, PanelsRunner
from workflow.runtime_routing import RoutingBackend, RoutingEditor, RoutingRunner
from workflow.runtime_sizing import SizingApplier, SizingBackend, SizingEditor, SizingRunner


@dataclass
class Runtime:
    orchestrator: Orchestrator
    panels: PanelBackend
    routing: RoutingBackend
    sizing: SizingBackend


def build_runtime(backend: Any) -> Runtime:
    devices_applier = DevicesApplier(backend)
    devices_editor = DevicesEditor(backend)  # runner dùng chung cache hình học (M03)
    panels = PanelBackend(backend)
    routing = RoutingBackend(backend)
    sizing = SizingBackend(backend)
    client = getattr(backend, "client", None)
    orchestrator = Orchestrator(
        backend.projects,
        backend.revisions,
        events=backend.events,
        proposals=getattr(backend, "proposals", None) or ProposalStore(client),
        runners={
            Stage.DEVICES: DevicesRunner(backend, devices_editor),
            Stage.PANELS: PanelsRunner(panels),
            Stage.ROUTING: RoutingRunner(routing),  # M22: engine đi tuyến, không LLM
            Stage.SIZING: SizingRunner(sizing),
        },
        # Chạy sau duyệt cuối. routing không có file riêng: design_apply của sizing ghi layer_routing (§12.6)
        appliers={
            Stage.DEVICES: devices_applier,
            Stage.PANELS: PanelsApplier(panels),
            Stage.SIZING: SizingApplier(sizing),
        },
        editors={
            Stage.DEVICES: devices_editor,
            Stage.PANELS: PanelsEditor(panels),
            Stage.ROUTING: RoutingEditor(routing),
            Stage.SIZING: SizingEditor(sizing),
        },
        exporter=ProjectExporter(sizing),  # export_build (§12.6)
        questionnaire_source=devices_applier.questionnaire_revision,
        playbook_source=None
        if getattr(backend, "playbook", None) is None
        else lambda project_id: backend.playbook.snapshot(project_id).playbook_revision,
        playbook_parameters=None
        if getattr(backend, "playbook", None) is None
        else lambda revision: list(backend.playbook.load(revision).parameters.values()),
        sessions=None if client is None else StageSessionStore(client),
    )
    return Runtime(orchestrator, panels, routing, sizing)
