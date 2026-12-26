"""Bind engine, store và provider cho stage ``sizing`` (docs/architecture.md §12.6, §3.4).

- Runner: đọc revision ``panels`` + ``routing`` đã duyệt, dựng ``SizingWorkspace`` (playbook đã ghim) và
  ``SizingDraftService``; engine chạy 3.3 → 3.8 và lưu draft (``created_by="system"``, tự render SLD
  hoàn chỉnh). Bước 3.9 (giải thích, đề xuất) do host AI làm qua MCP. Playbook thiếu dữ liệu → ``SizingBlocked`` (``code=PLAYBOOK_MISSING_DATA``), không lưu draft.
- Editor: kỹ sư sửa catalog (``cable.catalog_id``, ``protection.catalog_id``, ``cabinet_catalog_id``,
  ``catalog_id`` của ống/máng) với đúng nguồn đã ghim của draft (``source_refs.upstream``).
- Applier (F028): ``design_apply`` sinh ``layer_panels`` cuối + ``layer_routing`` từ revision sizing đã
  duyệt và đúng revision panels/routing/devices mà nó ghim (``source_refs.upstream``).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from contracts.common import RevisionRef, SourceRefs, Stage
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.routing import RoutingPayload
from contracts.sizing import SizingWorkspace
from database.project_store import get_file_record
from tools.common.playbook_tools import register_playbook_tools
from tools.phase1.placement_apply import _file_id
from tools.phase2.panel_sld import PanelSldRenderer
from tools.phase3.design_apply import design_apply
from tools.phase3.sizing_drafts import SizingDraftService
from tools.phase3.sizing_form import SizingForms
from tools.registry import ToolRegistry
from workflow.pipeline import TransitionError
from workflow.runtime import PlacementBackend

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
                    f"Chưa có bản nháp {stage}; hãy chạy {stage} trước khi tính sizing",
                    reason=f"no_{stage.value}",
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


class SizingRunner:
    """StageRunner cho ``sizing``: engine 3.3–3.8 lưu draft; host AI rà soát 3.9 qua MCP (§12.6)."""

    def __init__(self, backend: SizingBackend):
        self.backend = backend

    async def run(self, context):  # noqa: ANN001, ANN201
        from workflow.orchestrator import RunOutcome

        backend = self.backend
        state = await asyncio.to_thread(backend.base.runtime_state, context.project_id)
        state = {**state, "playbook_revision": context.playbook_revision}
        rows = await asyncio.to_thread(backend.current_rows, context.project_id)
        service = await asyncio.to_thread(backend.build, state, rows)
        latest = await asyncio.to_thread(service.latest)
        pinned = ((latest or {}).get("source_refs") or {}).get("playbook_revision")
        # Playbook đổi thì mọi hệ số có thể đổi: tính lại tất cả (vẫn giữ trường khóa).
        if context.reconcile and service.payload_of(latest) and pinned == context.playbook_revision:
            return await self.reconcile(context.project_id, service)
        result = await asyncio.to_thread(service.sizing_run)  # 3.3 → 3.8, lưu draft
        log.info(
            "sizing engine finished",
            extra={
                "project_id": context.project_id,
                "status": result.status,
                "iterations_total": result.data.iterations_total if result.data else None,
            },
        )
        return RunOutcome(text="Engine đã tính sizing.", data={"engine_status": result.status})

    @staticmethod
    async def reconcile(project_id: str, service: SizingDraftService):  # noqa: ANN205
        """M35: chọn lại cáp/CB của tuyến bị ảnh hưởng, kiểm tra cả hệ thống."""
        from workflow.orchestrator import RunOutcome

        saved, report = await asyncio.to_thread(service.sizing_reconcile)
        counts: dict[str, int] = {}
        for entity in report.entities:
            counts[entity.status] = counts.get(entity.status, 0) + 1
        log.info(
            "sizing reconciled",
            extra={
                "project_id": project_id,
                "stage": "sizing",
                "version": saved.version,
                "counts": counts,
            },
        )
        return RunOutcome(
            text=f"Đã tính lại sizing: lưu bản {saved.version} "
            f"({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))}).",
            data={
                "engine_status": "ok" if saved.validation.valid else "partial",
                "version": saved.version,
                "report": report.model_dump(mode="json"),
            },
        )


class SizingEditor:
    """DraftEditor cho ``sizing``: kỹ sư chọn tay catalog (tự khóa trường, kiểm tra lại 3.4–3.8)."""

    def __init__(self, backend: SizingBackend):
        self.backend = backend

    def modify(self, project_id, stage, plan_id, version, operations, actor, replace=None):  # noqa: ANN001, ANN201
        backend = self.backend
        revision = backend.base.revisions.get(project_id, Stage.SIZING, version)
        if revision is None or str(revision["plan_id"]) != str(plan_id):
            raise ValueError("Không tìm thấy draft sizing cần sửa")
        state = backend.base.state_for_revision(project_id, revision)
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        service = backend.build(state, rows)
        # M11: form chọn catalog → thao tác chuẩn. Host AI đi cùng đường (M25).
        operations = SizingForms(service).operations(list(operations))
        output, notes = service.modify(version, operations, actor, replace)
        return {**output.model_dump(mode="json"), "assumptions": notes}

    def form(
        self,
        project_id: str,
        entity_id: str | None,
        values: dict[str, Any],
        entity_type: str | None = None,
    ) -> dict[str, Any]:
        """Form chọn cáp, CB, vỏ tủ, ống/máng trên draft mới nhất (§8.3.1, chỉ đọc)."""
        backend = self.backend
        revision = backend.base.revisions.latest(project_id, Stage.SIZING)
        if revision is None:
            raise KeyError("sizing: chưa có draft")
        state = backend.base.state_for_revision(project_id, revision)
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        form = SizingForms(backend.build(state, rows)).form(entity_type, entity_id, values)
        return form.model_dump(mode="json")

    def restored(self, project_id: str, plan_id: str, version: int) -> None:
        """Undo/Redo (§8.3.2): SLD gắn theo version nên phải render lại cho version mới."""
        base = self.backend.base
        PanelSldRenderer(base.client, project_id, base.revisions, stage="sizing").render(
            plan_id, version
        )


class SizingApplier:
    """StageApplier cho ``sizing`` (§12.6 bước 3.10): ``design_apply`` sinh layer cuối (idempotent)."""

    def __init__(self, backend: SizingBackend):
        self.backend = backend

    def devices_row(self, project_id: str, panels_row: Mapping[str, Any]) -> dict[str, Any]:
        """Revision ``devices`` mà bản panels đã ghim; thiếu tham chiếu → bản devices đã duyệt."""
        revisions = self.backend.base.revisions
        ref = next(
            (
                r
                for r in (panels_row.get("source_refs") or {}).get("upstream") or []
                if r.get("stage") == Stage.DEVICES
            ),
            None,
        )
        version = (
            int(ref["version"])
            if ref is not None
            else revisions.stage_state(project_id, Stage.DEVICES).approved_version
        )
        row = None if version is None else revisions.get(project_id, Stage.DEVICES, version)
        if row is None:
            raise TransitionError("Chưa có bố trí thiết bị đã duyệt", reason="no_devices")
        return row

    def apply(self, project_id, stage, revision, reviewer):  # noqa: ANN001, ANN201
        backend = self.backend
        base = backend.base
        state = base.state_for_revision(project_id, revision)
        rows = backend.pinned_rows(project_id, revision["source_refs"])
        devices = self.devices_row(project_id, rows[Stage.PANELS])
        layer_id = _file_id(
            project_id, "layer_devices", str(devices["plan_id"]), int(devices["version"])
        )
        devices_layer = base._cached_file(
            project_id, get_file_record(base.client, project_id, layer_id)
        )
        if base.playbook is None:
            raise ValueError("Chưa cấu hình playbook cho design_apply")
        result, files = design_apply(
            project_id,
            revision,
            client=base.client,
            base_path=Path(state["architecture_path"]),
            devices_layer=devices_layer,
            placement=PlacementPayload.model_validate(devices["payload"]),
            panels=PanelPlanPayload.model_validate(rows[Stage.PANELS]["payload"]),
            routing=RoutingPayload.model_validate(rows[Stage.ROUTING]["payload"]),
            snapshot=base.playbook.load(state["playbook_revision"]),
            workdir=Path(base.settings.workspace_dir).resolve() / project_id / "apply",
        )
        log.info("sizing applied", extra={"project_id": project_id, "status": result.status})
        return files
