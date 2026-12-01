"""Bind tool, store và provider cho stage ``panels`` (docs/architecture.md §11).

- Runner: dựng + ghim ``PanelDesignContext`` (RPC ``context_register``, bảng ``design_contexts``) từ
  approved ``devices``, rồi chạy Agent với ``TOOLSETS[panels]``. Agent lưu draft bằng
  ``panel_save_draft`` (SLD sơ bộ render ngay sau khi lưu); không lưu thì stage không sang
  ``in_review`` (``Orchestrator._finish_run``).
- Editor: kỹ sư sửa draft qua API với đúng context đã ghim của draft (``payload.context_id``).
- Applier: ``panel_apply`` sinh ``layer_panels`` + working model (base + devices + panels).
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from agent.agent import Agent
from agent.context_builder import build_panel_prompt
from agent.pipeline import TransitionError, toolset_for
from agent.runtime import PlacementBackend
from contracts.common import ErrorCode, RevisionRef, SourceRefs, Stage
from contracts.panels import PanelDesignContext
from contracts.placement import PlacedDevice, PlacementPayload
from contracts.playbook import PlaybookSnapshot
from database.context_store import ContextStore
from database.project_store import get_file_record
from ifc_engine.reader import BuildingReader
from tools.common.playbook_tools import register_playbook_tools
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase1.placement_apply import _file_id
from tools.phase2.circuits import PanelCircuitTools
from tools.phase2.load_summary import PanelTopologyTools
from tools.phase2.panel_apply import panel_apply
from tools.phase2.panel_context import build_panel_design_context
from tools.phase2.panel_drafts import PanelDraftService
from tools.phase2.panel_location import PanelLocationTools, storey_geometry
from tools.phase2.panel_sld import PanelSldRenderer
from tools.registry import ToolRegistry

log = logging.getLogger(__name__)


class PanelBackend:
    """Dịch vụ stage ``panels`` dùng chung store/provider của ``PlacementBackend``."""

    def __init__(self, base: PlacementBackend, contexts: ContextStore | None = None):
        self.base = base
        self.contexts = contexts or ContextStore(base.client)

    # --- nguồn đã duyệt / đã ghim -------------------------------------------------------

    def approved_devices(self, project_id: str) -> dict[str, Any]:
        state = self.base.revisions.stage_state(project_id, Stage.DEVICES)
        row = (
            None
            if state.approved_version is None
            else self.base.revisions.get(project_id, Stage.DEVICES, state.approved_version)
        )
        if row is None:
            raise TransitionError("Duyệt bố trí thiết bị trước khi phân tủ", reason="no_devices")
        return row

    def devices_of(self, project_id: str, context: PanelDesignContext) -> list[PlacedDevice]:
        """Thiết bị của revision ``devices`` mà context tham chiếu (``source_refs.upstream``)."""
        ref = next(r for r in context.source_refs.upstream if r.stage == Stage.DEVICES)
        row = self.base.revisions.get(project_id, Stage.DEVICES, ref.version)
        if row is None:
            raise ValueError("Không tìm thấy revision devices mà context panels tham chiếu")
        return PlacementPayload.model_validate(row["payload"]).devices

    def snapshot(self, state: dict[str, Any]) -> PlaybookSnapshot:
        if self.base.playbook is None or not state.get("playbook_revision"):
            raise ValueError("Chưa ghim playbook_revision cho lượt chạy panels")
        return self.base.playbook.load(state["playbook_revision"])

    def reader(self, state: dict[str, Any], snapshot: PlaybookSnapshot) -> BuildingReader:
        return BuildingReader(
            state["architecture_path"], state["model_revision"], snapshot.object_rules
        )

    def build_context(
        self, state: dict[str, Any], devices_row: dict[str, Any]
    ) -> PanelDesignContext:
        """Dựng và ghim context (``context_register`` idempotent theo ``context_id``)."""
        project_id = state["project_id"]
        snapshot = self.snapshot(state)
        supply = next(
            (
                s
                for s in snapshot.supply_profiles
                if s.supply_profile_id == state.get("supply_profile_id")
            ),
            None,
        )
        if supply is None:
            raise TransitionError(
                "Chưa có nguồn cấp (supply_profile_id) trong playbook đã ghim",
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                supply_profile_id=state.get("supply_profile_id"),
            )
        reader = self.reader(state, snapshot)
        refs = SourceRefs(
            project_id=project_id,
            architecture_file_id=state["architecture_file_id"],
            model_revision=state["model_revision"],
            questionnaire_revision=state.get("questionnaire_revision"),
            playbook_revision=state["playbook_revision"],
            upstream=[
                RevisionRef(
                    stage=Stage.DEVICES,
                    plan_id=str(devices_row["plan_id"]),
                    version=int(devices_row["version"]),
                    payload_hash=devices_row["payload_hash"],
                )
            ],
        )
        context = build_panel_design_context(
            source_refs=refs,
            supply=supply,
            devices=PlacementPayload.model_validate(devices_row["payload"]).devices,
            storeys=reader.storeys(),
            space_types={s.space_id: s.space_type for s in reader.spaces()},
            snapshot=snapshot,
        )
        snapshot_json = context.model_dump(mode="json")
        self.contexts.register(project_id, Stage.PANELS, context.context_id, snapshot_json, refs)
        log.info(
            "panel context pinned",
            extra={
                "project_id": project_id,
                "stage": "panels",
                "context_id": context.context_id,
                "devices": len(context.devices),
                "missing": len(context.missing_data),
            },
        )
        return context

    def pinned_context(self, project_id: str, context_id: str) -> PanelDesignContext:
        row = self.contexts.get(project_id, Stage.PANELS, context_id)
        if row is None:
            raise ValueError(f"Không tìm thấy context panels {context_id}")
        return PanelDesignContext.model_validate(row["snapshot"])

    # --- dịch vụ ------------------------------------------------------------------------

    def service(
        self, state: dict[str, Any], context: PanelDesignContext
    ) -> tuple[PanelDraftService, BuildingReader, list[PlacedDevice], PlaybookSnapshot]:
        project_id = state["project_id"]
        snapshot = self.snapshot(state)
        reader = self.reader(state, snapshot)
        devices = self.devices_of(project_id, context)
        service = PanelDraftService(
            project_id,
            context=context,
            revisions=self.base.revisions,
            storey_geometry=lambda storey_id: storey_geometry(reader, storey_id, devices),
            render_sld=PanelSldRenderer(self.base.client, project_id, self.base.revisions),
        )
        return service, reader, devices, snapshot

    def registry(self, state: dict[str, Any], context: PanelDesignContext) -> ToolRegistry:
        service, reader, devices, snapshot = self.service(state, context)
        registry = ToolRegistry()
        inspection = IfcInspection(
            state["architecture_path"], state["model_revision"], snapshot.object_rules
        )
        for tool in inspection.tools():
            registry.add(tool)
        register_playbook_tools(registry, snapshot)
        topology = PanelTopologyTools(context)
        circuits = PanelCircuitTools(context)
        for tool in (
            topology.panel_get_load_summary,
            topology.panel_suggest_topology,
            circuits.panel_propose_circuits,
            circuits.panel_calc_currents,
            circuits.panel_balance_phases,
            circuits.panel_group_rcd,
            *PanelLocationTools(context, reader, devices).tools(),
            *service.tools(),
        ):
            registry.add(tool)
        return registry

    def state_for_revision(self, project_id: str, revision: dict[str, Any]) -> dict[str, Any]:
        return self.base.state_for_revision(project_id, revision)

    def latest_plan(self, project_id: str) -> dict[str, Any] | None:
        latest = self.base.revisions.latest(project_id, Stage.PANELS)
        if latest is None:
            return None
        return {
            "plan_id": latest["plan_id"],
            "version": latest["version"],
            "review_status": latest["review_status"],
        }

    async def run_agent(self, state, context, message, *, feedback="", on_event=None):  # noqa: ANN001, ANN201
        base, project_id = self.base, state["project_id"]
        prompt = build_panel_prompt(
            {**state, "plan": await asyncio.to_thread(self.latest_plan, project_id)},
            context,
            feedback,
        )
        llm = base.llm_factory(system_prompt=prompt, settings=base.settings)
        try:
            registry = await asyncio.to_thread(self.registry, state, context)
            history = await asyncio.to_thread(base.events.turns, project_id, Stage.PANELS)
            llm.load_history(history)
            base.events.append_turn(project_id, Stage.PANELS, "user", message)
            toolset = registry.subset(toolset_for(Stage.PANELS))
            text = await Agent(llm, toolset, base.settings.max_agent_rounds).run(
                message, on_event=on_event
            )
            base.events.append_turn(project_id, Stage.PANELS, "assistant", text)
            return {"text": text}
        finally:
            await llm.close()


class PanelsRunner:
    """StageRunner cho ``panels``: ghim context rồi chạy Agent với tool ``panel_*`` (§11.1)."""

    def __init__(self, backend: PanelBackend):
        self.backend = backend

    async def run(self, context):  # noqa: ANN001, ANN201
        from agent.orchestrator import RunOutcome

        backend = self.backend
        state = await asyncio.to_thread(backend.base.runtime_state, context.project_id)
        state = {**state, "playbook_revision": context.playbook_revision}
        devices = await asyncio.to_thread(backend.approved_devices, context.project_id)
        pinned = await asyncio.to_thread(backend.build_context, state, devices)
        result = await backend.run_agent(
            state, pinned, context.message, feedback=context.feedback, on_event=context.on_event
        )
        return RunOutcome(text=result["text"], data={"context_id": pinned.context_id})


class PanelsEditor:
    """DraftEditor cho ``panels``: kỹ sư sửa draft (khóa trường đã sửa, §5.2) với context đã ghim."""

    def __init__(self, backend: PanelBackend):
        self.backend = backend

    def modify(self, project_id, stage, plan_id, version, operations, actor):  # noqa: ANN001, ANN201
        backend = self.backend
        revision = backend.base.revisions.get(project_id, Stage.PANELS, version)
        if revision is None or str(revision["plan_id"]) != str(plan_id):
            raise ValueError("Không tìm thấy draft panels cần sửa")
        context = backend.pinned_context(project_id, revision["payload"]["context_id"])
        state = backend.state_for_revision(project_id, revision)
        service, *_ = backend.service(state, context)
        output, notes = service.modify(version, operations, actor)
        return {**output.model_dump(mode="json"), "assumptions": notes}


class PanelsApplier:
    """StageApplier cho ``panels``: ``panel_apply`` sinh ``layer_panels`` + working model."""

    def __init__(self, backend: PanelBackend):
        self.backend = backend

    def apply(self, project_id, stage, revision, reviewer):  # noqa: ANN001, ANN201
        base = self.backend.base
        state = base.runtime_state(project_id)
        devices = self.backend.approved_devices(project_id)
        layer_id = _file_id(
            project_id, "layer_devices", str(devices["plan_id"]), int(devices["version"])
        )
        layer_row = get_file_record(base.client, project_id, layer_id)
        devices_layer = base._cached_file(project_id, layer_row)
        result, files = panel_apply(
            project_id,
            revision,
            client=base.client,
            base_path=Path(state["architecture_path"]),
            upstream_layers=[devices_layer],
            workdir=Path(base.settings.workspace_dir).resolve() / project_id / "apply",
        )
        log.info("panels applied", extra={"project_id": project_id, "status": result.status})
        return files
