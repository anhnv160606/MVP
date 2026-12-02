"""Bind engine, store và provider cho stage ``sizing`` (docs/architecture.md §12.6, §3.4).

- Runner: đọc revision ``panels`` + ``routing`` đã duyệt, dựng ``SizingWorkspace`` (playbook đã ghim) và
  ``SizingDraftService``; engine chạy 3.3 → 3.8 và lưu draft (``created_by="system"``, tự render SLD
  hoàn chỉnh), rồi Agent làm 3.9 (giải thích, đề xuất) với ``TOOLSETS[sizing]``. Playbook thiếu dữ
  liệu → ``SizingBlocked`` (``code=PLAYBOOK_MISSING_DATA``), không lưu draft.
- Editor: kỹ sư sửa catalog (``cable.catalog_id``, ``protection.catalog_id``, ``cabinet_catalog_id``,
  ``catalog_id`` của ống/máng) với đúng nguồn đã ghim của draft (``source_refs.upstream``).
- Duyệt sizing: chưa có applier (layer IFC cuối thuộc F028).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from agent.agent import Agent
from agent.context_builder import build_sizing_prompt
from agent.pipeline import TransitionError, toolset_for
from agent.runtime import PlacementBackend
from contracts.common import RevisionRef, SourceRefs, Stage
from contracts.panels import PanelPlanPayload
from contracts.routing import RoutingPayload
from contracts.sizing import SizingWorkspace
from tools.common.playbook_tools import register_playbook_tools
from tools.phase2.panel_sld import PanelSldRenderer
from tools.phase3.sizing_drafts import SizingDraftService
from tools.registry import ToolRegistry

log = logging.getLogger(__name__)

_UPSTREAM = (Stage.PANELS, Stage.ROUTING)


def _ref(stage: Stage, row: Mapping[str, Any]) -> RevisionRef:
    return RevisionRef(
        stage=stage,
        plan_id=str(row["plan_id"]),
        version=int(row["version"]),
        payload_hash=row["payload_hash"],
    )


class SizingBackend:
    """Dịch vụ stage ``sizing`` dùng chung store/provider của ``PlacementBackend``."""

    def __init__(self, base: PlacementBackend):
        self.base = base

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
                    f"Duyệt {stage} trước khi tính sizing", reason=f"no_{stage.value}"
                )
            rows[stage] = row
        return rows

    def pinned_rows(self, project_id: str, refs: Mapping[str, Any]) -> dict[Stage, dict[str, Any]]:
        """Revision panels/routing mà một draft sizing tham chiếu (``source_refs.upstream``)."""
        rows: dict[Stage, dict[str, Any]] = {}
        for ref in refs.get("upstream") or []:
            stage = Stage(ref["stage"])
            row = self.base.revisions.get(project_id, stage, int(ref["version"]))
            if row is None:
                raise ValueError(f"Không tìm thấy revision {stage} mà draft sizing tham chiếu")
            rows[stage] = row
        missing = [s for s in _UPSTREAM if s not in rows]
        if missing:
            raise ValueError(f"Draft sizing thiếu tham chiếu upstream: {missing}")
        return rows

    def build(
        self, state: dict[str, Any], rows: Mapping[Stage, Mapping[str, Any]]
    ) -> SizingDraftService:
        project_id = state["project_id"]
        if self.base.playbook is None or not state.get("playbook_revision"):
            raise ValueError("Chưa ghim playbook_revision cho lượt chạy sizing")
        snapshot = self.base.playbook.load(state["playbook_revision"])
        routing = RoutingPayload.model_validate(rows[Stage.ROUTING]["payload"])
        workspace = SizingWorkspace(
            project_id=project_id,
            panels=PanelPlanPayload.model_validate(rows[Stage.PANELS]["payload"]),
            routing=routing,
            playbook=snapshot,
        )
        refs = SourceRefs(
            project_id=project_id,
            architecture_file_id=state["architecture_file_id"],
            model_revision=state["model_revision"],
            questionnaire_revision=state.get("questionnaire_revision"),
            playbook_revision=state["playbook_revision"],
            upstream=[_ref(stage, rows[stage]) for stage in _UPSTREAM],
            routing_graph_revision=routing.routing_graph_revision,
        )
        return SizingDraftService(
            project_id,
            workspace=workspace,
            revisions=self.base.revisions,
            source_refs=refs,
            panels_ref=_ref(Stage.PANELS, rows[Stage.PANELS]),
            routing_ref=_ref(Stage.ROUTING, rows[Stage.ROUTING]),
            render_sld=PanelSldRenderer(
                self.base.client, project_id, self.base.revisions, stage="sizing"
            ),
        )

    def registry(self, service: SizingDraftService) -> ToolRegistry:
        registry = ToolRegistry()
        register_playbook_tools(registry, service.ws.playbook)
        for tool in service.tools_list():
            registry.add(tool)
        return registry

    async def run(  # noqa: ANN201
        self,
        state,  # noqa: ANN001
        rows,  # noqa: ANN001
        message,  # noqa: ANN001
        *,
        feedback="",  # noqa: ANN001
        on_event=None,  # noqa: ANN001
    ):
        base, project_id = self.base, state["project_id"]
        service = await asyncio.to_thread(self.build, state, rows)
        result = await asyncio.to_thread(service.sizing_run)  # 3.3 → 3.8, lưu draft
        latest = await asyncio.to_thread(service.latest)
        log.info(
            "sizing engine finished",
            extra={
                "project_id": project_id,
                "status": result.status,
                "iterations_total": result.data.iterations_total if result.data else None,
            },
        )
        prompt = build_sizing_prompt(state, dict(latest or {}), feedback)
        llm = base.llm_factory(system_prompt=prompt, settings=base.settings)
        try:
            registry = self.registry(service)
            base.add_pipeline_tools(registry, project_id, Stage.SIZING)
            history = await asyncio.to_thread(base.events.turns, project_id, Stage.SIZING)
            llm.load_history(history)
            base.events.append_turn(project_id, Stage.SIZING, "user", message)
            toolset = registry.subset(toolset_for(Stage.SIZING))
            text = await Agent(llm, toolset, base.settings.max_agent_rounds).run(
                message, on_event=on_event
            )
            base.events.append_turn(project_id, Stage.SIZING, "assistant", text)
            return {"text": text, "status": result.status}
        finally:
            await llm.close()


class SizingRunner:
    """StageRunner cho ``sizing``: engine 3.3–3.8 lưu draft, Agent rà soát 3.9 (§12.6)."""

    def __init__(self, backend: SizingBackend):
        self.backend = backend

    async def run(self, context):  # noqa: ANN001, ANN201
        from agent.orchestrator import RunOutcome

        backend = self.backend
        state = await asyncio.to_thread(backend.base.runtime_state, context.project_id)
        state = {**state, "playbook_revision": context.playbook_revision}
        rows = await asyncio.to_thread(backend.approved_rows, context.project_id)
        result = await backend.run(
            state, rows, context.message, feedback=context.feedback, on_event=context.on_event
        )
        return RunOutcome(text=result["text"], data={"engine_status": result["status"]})


class SizingEditor:
    """DraftEditor cho ``sizing``: kỹ sư chọn tay catalog (tự khóa trường, kiểm tra lại 3.4–3.8)."""

    def __init__(self, backend: SizingBackend):
        self.backend = backend

    def modify(self, project_id, stage, plan_id, version, operations, actor):  # noqa: ANN001, ANN201
        backend = self.backend
        revision = backend.base.revisions.get(project_id, Stage.SIZING, version)
        if revision is None or str(revision["plan_id"]) != str(plan_id):
            raise ValueError("Không tìm thấy draft sizing cần sửa")
        state = backend.base.state_for_revision(project_id, revision)
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        service = backend.build(state, rows)
        output, notes = service.modify(version, operations, actor)
        return {**output.model_dump(mode="json"), "assumptions": notes}
