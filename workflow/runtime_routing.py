"""Bind tool, store và provider cho stage ``routing`` (docs/architecture.md §12).

- ``RoutingBackend.build()``/``registry()``: dựng ``RoutingTools`` (working model kiến trúc + playbook đã
  ghim) và ``RoutingDraftService`` từ revision ``devices`` + ``panels`` đã duyệt.
- Runner (M22): ``RoutingDraftService.routing_run()`` chọn trục, đi tuyến feeder + mạch nhánh và lưu một
  draft ``created_by="system"``. Không gọi LLM.
- Editor: kỹ sư sửa draft (riser_id/stops/via_points/kind) với đúng nguồn đã ghim của draft
  (``source_refs.upstream``).
- Duyệt routing chỉ ghi DB (không có applier, không ghi IFC); Orchestrator tự chạy ``sizing``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from contracts.common import ErrorCode, RevisionRef, SourceRefs, Stage
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.routing import PlaceRiserInput, PlaceRiserOutput, RoutingPayload
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import GraphCache
from tools.common.playbook_tools import register_playbook_tools
from tools.phase3.routing_drafts import SCHEMA_VERSION, Actor, RoutingDraftService
from tools.phase3.routing_form import RoutingForms
from tools.phase3.routing_graph import routing_model
from tools.phase3.routing_tools import RoutingTools
from tools.registry import ToolRegistry
from workflow.pipeline import TransitionError
from workflow.runtime import PlacementBackend

log = logging.getLogger(__name__)

_UPSTREAM = (Stage.DEVICES, Stage.PANELS)


def _ref(stage: Stage, row: Mapping[str, Any]) -> RevisionRef:
    return RevisionRef(
        stage=stage,
        plan_id=str(row["plan_id"]),
        version=int(row["version"]),
        payload_hash=row["payload_hash"],
    )


def _blocked(error: PlaybookBlocked) -> TransitionError:
    return TransitionError(
        "Playbook thiếu dữ liệu: "
        + "; ".join(f"{m.entity_id} ({m.reason})" for m in error.missing),
        code=ErrorCode.PLAYBOOK_MISSING_DATA,
        missing=[m.model_dump(mode="json") for m in error.missing],
    )


class RoutingBackend:
    """Dịch vụ stage ``routing`` dùng chung store/provider của ``PlacementBackend``."""

    def __init__(self, base: PlacementBackend, cache: GraphCache | None = None):
        self.base = base
        self.cache = cache if cache is not None else GraphCache()

    def current_rows(self, project_id: str) -> dict[Stage, dict[str, Any]]:
        rows: dict[Stage, dict[str, Any]] = {}
        for stage in _UPSTREAM:
            state = self.base.revisions.stage_state(project_id, stage)
            row = (
                None
                if state.draft_version is None
                else self.base.revisions.get(project_id, stage, state.draft_version)
            )
            if row is None:
                raise TransitionError(
                    f"Chưa có bản nháp {stage}; hãy chạy {stage} trước khi đi tuyến",
                    reason=f"no_{stage.value}",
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
        devices = PlacementPayload.model_validate(rows[Stage.DEVICES]["payload"]).devices
        plan = PanelPlanPayload.model_validate(rows[Stage.PANELS]["payload"])
        latest = self.base.revisions.latest(project_id, Stage.ROUTING)
        routes = (
            RoutingPayload.model_validate(latest["payload"]).routes
            if latest and latest.get("schema_version") == SCHEMA_VERSION
            else []
        )
        layer_hashes = {
            "devices": rows[Stage.DEVICES]["payload_hash"],
            "panels": rows[Stage.PANELS]["payload_hash"],
        }
        reader = self.base.architecture.reader(
            state, snapshot
        )  # M34: đổi devices/panels không mở lại IFC
        model = routing_model(reader, devices, plan.panels, (), layer_hashes)
        reader.flush()
        tools = RoutingTools(
            None,
            snapshot,
            devices=devices,
            panels=plan.panels,
            feeders=plan.feeders,
            circuits=plan.circuits,
            routes=routes,
            layer_hashes=layer_hashes,
            cache=self.cache,
            model=model,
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


class RoutingRunner:
    """StageRunner cho ``routing`` (M22): engine đi tuyến cả phương án, lưu một draft."""

    def __init__(self, backend: RoutingBackend):
        self.backend = backend

    def preflight(self, project_id: str) -> None:
        """Từ chối khi panels mới chỉ có tủ tổng: chưa có mạch nào để đi tuyến."""
        latest = self.backend.base.revisions.latest(project_id, Stage.PANELS)
        if latest is not None and not (latest["payload"] or {}).get("circuits"):
            raise TransitionError(
                "Panels mới có tủ tổng, chưa chia mạch. Hãy chạy panels trước",
                reason="circuits_missing",
            )

    async def run(self, context):  # noqa: ANN001, ANN201
        from workflow.orchestrator import RunOutcome

        backend = self.backend
        state = await asyncio.to_thread(backend.base.runtime_state, context.project_id)
        state = {**state, "playbook_revision": context.playbook_revision}
        rows = await asyncio.to_thread(backend.current_rows, context.project_id)
        _tools, service = await asyncio.to_thread(backend.build, state, rows)
        latest = await asyncio.to_thread(service.latest)
        pinned = (latest or {}).get("source_refs") or {}
        # M36: playbook hoặc kiến trúc đổi thì mọi tuyến có thể đổi: đi lại tất cả (vẫn giữ khóa).
        partial = (
            context.reconcile
            and service.payload_of(latest) is not None
            and pinned.get("playbook_revision") == context.playbook_revision
            and pinned.get("model_revision") == state["model_revision"]
        )
        try:
            if partial:
                return await self.reconcile(context.project_id, service)
            result = await asyncio.to_thread(service.routing_run)
        except PlaybookBlocked as error:
            raise _blocked(error) from error
        data = result.data
        assert data is not None
        text = (
            f"Engine đi tuyến: {data.routes} tuyến, tổng {data.length_total_m:.1f} m"
            + (f", trục {', '.join(data.riser_ids)}" if data.riser_ids else "")
            + ("." if data.saved else " (không đổi so với bản nháp, không lưu bản mới).")
        )
        return RunOutcome(text=text, data=data.model_dump(mode="json"))

    @staticmethod
    async def reconcile(project_id: str, service: RoutingDraftService):  # noqa: ANN205
        """M36: chỉ đi lại tuyến bị ảnh hưởng, kiểm tra cả nhà."""
        from workflow.orchestrator import RunOutcome

        saved, report = await asyncio.to_thread(service.routing_reconcile)
        counts: dict[str, int] = {}
        for entity in report.entities:
            counts[entity.status] = counts.get(entity.status, 0) + 1
        log.info(
            "routing reconciled",
            extra={
                "project_id": project_id,
                "stage": "routing",
                "version": saved.version,
                "counts": counts,
            },
        )
        return RunOutcome(
            text=f"Đã đi lại tuyến bị ảnh hưởng: bản {saved.version} "
            f"({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))}).",
            data={
                "engine_status": "ok" if saved.validation.valid else "partial",
                "version": saved.version,
                "report": report.model_dump(mode="json"),
            },
        )


class RoutingEditor:
    """DraftEditor cho ``routing``: kỹ sư sửa draft (khóa trường đã sửa, §5.2), tính lại đường."""

    def __init__(self, backend: RoutingBackend):
        self.backend = backend

    def modify(self, project_id, stage, plan_id, version, operations, actor, replace=None):  # noqa: ANN001, ANN201
        backend = self.backend
        revision = backend.base.revisions.get(project_id, Stage.ROUTING, version)
        if revision is None or str(revision["plan_id"]) != str(plan_id):
            raise ValueError("Không tìm thấy draft routing cần sửa")
        state = backend.base.state_for_revision(project_id, revision)
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        _tools, service = backend.build(state, rows)
        # M11: form sửa tuyến → thao tác chuẩn. Host AI đi cùng đường (M25).
        operations = self._forms(revision, rows).operations(list(operations))
        output, notes = service.modify(version, operations, actor, replace)
        return {**output.model_dump(mode="json"), "assumptions": notes}

    def place_riser(
        self, project_id: str, request: PlaceRiserInput, actor: Actor = "engineer"
    ) -> PlaceRiserOutput:
        """M24, M25: kiểm tra điểm vừa chọn và (trừ ``dry_run``) lưu trục vào draft, đúng nguồn đã ghim."""
        backend = self.backend
        revision = backend.base.revisions.latest(project_id, Stage.ROUTING)
        if revision is None:
            raise KeyError("routing: chưa có draft")
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        _tools, service = backend.build(backend.base.state_for_revision(project_id, revision), rows)
        try:
            return service.place_riser(request, actor)
        except PlaybookBlocked as error:
            raise _blocked(error) from error

    @staticmethod
    def _forms(
        revision: Mapping[str, Any], rows: Mapping[Stage, Mapping[str, Any]]
    ) -> RoutingForms:
        return RoutingForms(
            RoutingPayload.model_validate(revision["payload"]),
            int(revision["version"]),
            PanelPlanPayload.model_validate(rows[Stage.PANELS]["payload"]),
            PlacementPayload.model_validate(rows[Stage.DEVICES]["payload"]).devices,
        )

    def form(
        self,
        project_id: str,
        entity_id: str | None,
        values: dict[str, Any],
        entity_type: str | None = None,
    ) -> dict[str, Any]:
        """Form sửa tuyến, ống/máng trên draft mới nhất (§8.3.1, chỉ đọc, không mở IFC)."""
        backend = self.backend
        revision = backend.base.revisions.latest(project_id, Stage.ROUTING)
        if revision is None:
            raise KeyError("routing: chưa có draft")
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        form = self._forms(revision, rows).form(entity_type, entity_id, values)
        return form.model_dump(mode="json")
