"""Bind tool, store và provider cho stage ``routing`` (docs/architecture.md §12).

- Runner: đọc revision ``devices`` + ``panels`` đã duyệt, dựng ``RoutingTools`` (working model kiến
  trúc + playbook đã ghim) và ``RoutingDraftService``, rồi chạy Agent với ``TOOLSETS[routing]``.
  Agent lưu draft bằng ``routing_save_draft``; không lưu thì stage không sang ``in_review``.
- Editor: kỹ sư sửa draft (riser_id/stops/via_points/kind) với đúng nguồn đã ghim của draft
  (``source_refs.upstream``).
- Duyệt routing chỉ ghi DB (không có applier, không ghi IFC); Orchestrator tự chạy ``sizing``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from agent.context_builder import build_routing_prompt
from agent.pipeline import TransitionError, toolset_for
from agent.runtime import PlacementBackend
from contracts.common import RevisionRef, SourceRefs, Stage
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.routing import RoutingPayload
from engines.routing.graph import GraphCache
from ifc_engine.reader import BuildingReader
from tools.common.playbook_tools import register_playbook_tools
from tools.phase3.routing_drafts import SCHEMA_VERSION, RoutingDraftService
from tools.phase3.routing_tools import RoutingTools
from tools.registry import ToolRegistry

log = logging.getLogger(__name__)

_UPSTREAM = (Stage.DEVICES, Stage.PANELS)


def _ref(stage: Stage, row: Mapping[str, Any]) -> RevisionRef:
    return RevisionRef(
        stage=stage,
        plan_id=str(row["plan_id"]),
        version=int(row["version"]),
        payload_hash=row["payload_hash"],
    )


class RoutingBackend:
    """Dịch vụ stage ``routing`` dùng chung store/provider của ``PlacementBackend``."""

    def __init__(self, base: PlacementBackend, cache: GraphCache | None = None):
        self.base = base
        self.cache = cache if cache is not None else GraphCache()

    def approved_rows(self, project_id: str) -> dict[Stage, dict[str, Any]]:
        rows: dict[Stage, dict[str, Any]] = {}
        for stage in _UPSTREAM:
            state = self.base.revisions.stage_state(project_id, stage)
            row = (
                None
                if state.approved_version is None
                else self.base.revisions.get(project_id, stage, state.approved_version)
            )
            if row is None:
                raise TransitionError(
                    f"Duyệt {stage} trước khi đi tuyến", reason=f"no_{stage.value}"
                )
            rows[stage] = row
        return rows

    def pinned_rows(self, project_id: str, refs: Mapping[str, Any]) -> dict[Stage, dict[str, Any]]:
        """Revision devices/panels mà một draft routing tham chiếu (``source_refs.upstream``)."""
        rows: dict[Stage, dict[str, Any]] = {}
        for ref in refs.get("upstream") or []:
            stage = Stage(ref["stage"])
            row = self.base.revisions.get(project_id, stage, int(ref["version"]))
            if row is None:
                raise ValueError(f"Không tìm thấy revision {stage} mà draft routing tham chiếu")
            rows[stage] = row
        missing = [s for s in _UPSTREAM if s not in rows]
        if missing:
            raise ValueError(f"Draft routing thiếu tham chiếu upstream: {missing}")
        return rows

    def build(
        self, state: dict[str, Any], rows: Mapping[Stage, Mapping[str, Any]]
    ) -> tuple[RoutingTools, RoutingDraftService]:
        project_id = state["project_id"]
        if self.base.playbook is None or not state.get("playbook_revision"):
            raise ValueError("Chưa ghim playbook_revision cho lượt chạy routing")
        snapshot = self.base.playbook.load(state["playbook_revision"])
        reader = BuildingReader(
            state["architecture_path"], state["model_revision"], snapshot.object_rules
        )
        devices = PlacementPayload.model_validate(rows[Stage.DEVICES]["payload"]).devices
        plan = PanelPlanPayload.model_validate(rows[Stage.PANELS]["payload"])
        latest = self.base.revisions.latest(project_id, Stage.ROUTING)
        routes = (
            RoutingPayload.model_validate(latest["payload"]).routes
            if latest and latest.get("schema_version") == SCHEMA_VERSION
            else []
        )
        tools = RoutingTools(
            reader,
            snapshot,
            devices=devices,
            panels=plan.panels,
            feeders=plan.feeders,
            circuits=plan.circuits,
            routes=routes,
            layer_hashes={
                "devices": rows[Stage.DEVICES]["payload_hash"],
                "panels": rows[Stage.PANELS]["payload_hash"],
            },
            cache=self.cache,
        )
        refs = SourceRefs(
            project_id=project_id,
            architecture_file_id=state["architecture_file_id"],
            model_revision=state["model_revision"],
            questionnaire_revision=state.get("questionnaire_revision"),
            playbook_revision=state["playbook_revision"],
            upstream=[_ref(stage, rows[stage]) for stage in _UPSTREAM],
        )
        service = RoutingDraftService(
            project_id, tools=tools, revisions=self.base.revisions, source_refs=refs
        )
        return tools, service

    def registry(self, tools: RoutingTools, service: RoutingDraftService) -> ToolRegistry:
        registry = ToolRegistry()
        register_playbook_tools(registry, tools.snapshot)
        for tool in (*tools.tools(), *service.tools_list()):
            registry.add(tool)
        return registry

    def latest_plan(self, project_id: str) -> dict[str, Any] | None:
        latest = self.base.revisions.latest(project_id, Stage.ROUTING)
        if latest is None:
            return None
        return {
            "plan_id": latest["plan_id"],
            "version": latest["version"],
            "review_status": latest["review_status"],
        }

    async def run_agent(  # noqa: ANN201
        self,
        state,  # noqa: ANN001
        rows,  # noqa: ANN001
        message,  # noqa: ANN001
        *,
        feedback="",  # noqa: ANN001
        on_event=None,  # noqa: ANN001
        run_id=None,  # noqa: ANN001
    ):
        base, project_id = self.base, state["project_id"]
        prompt = build_routing_prompt(
            {**state, "plan": await asyncio.to_thread(self.latest_plan, project_id)},
            rows[Stage.PANELS]["payload"],
            feedback,
        )
        llm = base.llm_factory(system_prompt=prompt, settings=base.settings)
        try:
            tools, service = await asyncio.to_thread(self.build, state, rows)
            registry = self.registry(tools, service)
            base.add_pipeline_tools(registry, project_id, Stage.ROUTING)
            history = await asyncio.to_thread(base.events.turns, project_id, Stage.ROUTING)
            llm.load_history(history)
            base.events.append_turn(project_id, Stage.ROUTING, "user", message)
            text = await base.traced_agent(
                llm,
                registry,
                toolset_for(Stage.ROUTING),
                message,
                project_id=project_id,
                stage=Stage.ROUTING,
                system_prompt=prompt,
                history=history,
                run_id=run_id,
                on_event=on_event,
            )
            base.events.append_turn(project_id, Stage.ROUTING, "assistant", text)
            return {"text": text}
        finally:
            await llm.close()


class RoutingRunner:
    """StageRunner cho ``routing``: Agent đi tuyến với tool ``routing_*`` (§12.1)."""

    def __init__(self, backend: RoutingBackend):
        self.backend = backend

    async def run(self, context):  # noqa: ANN001, ANN201
        from agent.orchestrator import RunOutcome

        backend = self.backend
        state = await asyncio.to_thread(backend.base.runtime_state, context.project_id)
        state = {**state, "playbook_revision": context.playbook_revision}
        rows = await asyncio.to_thread(backend.approved_rows, context.project_id)
        result = await backend.run_agent(
            state,
            rows,
            context.message,
            feedback=context.feedback,
            on_event=context.on_event,
            run_id=context.run_id,
        )
        return RunOutcome(text=result["text"])


class RoutingEditor:
    """DraftEditor cho ``routing``: kỹ sư sửa draft (khóa trường đã sửa, §5.2), tính lại đường."""

    def __init__(self, backend: RoutingBackend):
        self.backend = backend

    def modify(self, project_id, stage, plan_id, version, operations, actor):  # noqa: ANN001, ANN201
        backend = self.backend
        revision = backend.base.revisions.get(project_id, Stage.ROUTING, version)
        if revision is None or str(revision["plan_id"]) != str(plan_id):
            raise ValueError("Không tìm thấy draft routing cần sửa")
        state = backend.base.state_for_revision(project_id, revision)
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        _tools, service = backend.build(state, rows)
        output, notes = service.modify(version, operations, actor)
        return {**output.model_dump(mode="json"), "assumptions": notes}
