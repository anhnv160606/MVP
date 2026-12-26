"""Bind tool, store và provider cho stage ``panels`` (docs/architecture.md §11).

- Runner (M20): dựng + ghim ``PanelDesignContext`` (RPC ``context_register``, bảng ``design_contexts``)
  từ approved ``devices``, gọi ``build_panel_plan`` rồi lưu một draft ``origin=rule`` (SLD sơ bộ render
  ngay sau khi lưu). Không gọi LLM. Chưa có tủ tổng do kỹ sư đặt thì từ chối trước khi chạy.
- Editor: kỹ sư đặt tủ tổng và sửa draft qua API với đúng context đã ghim của draft
  (``payload.context_id``).
- Applier: ``panel_apply`` sinh ``layer_panels`` + working model (base + devices + panels).
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from contracts.common import ErrorCode, RevisionRef, SourceRefs, Stage
from contracts.panels import (
    PanelDesignContext,
    PanelPlanPayload,
    PlaceMainPanelInput,
    PlaceMainPanelOutput,
)
from contracts.placement import PlacedDevice, PlacementPayload
from contracts.playbook import PlaybookSnapshot
from database.context_store import ContextStore
from database.project_store import get_file_record
from engines.circuits.common import PlaybookBlocked
from engines.location.panel_location import StoreyGeometry
from engines.panels.attach import attach_to_reconcile
from engines.panels.main_panel import check_main_panel
from engines.panels.plan import BuiltPlan, build_panel_plan
from engines.panels.pool import main_panel
from engines.reconcile.changeset import device_changeset
from engines.reconcile.merge import reconcile_panels
from ifc_engine.reader import BuildingReader
from tools.common.playbook_tools import register_playbook_tools
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase1.placement_apply import _file_id
from tools.phase2.circuits import PanelCircuitTools
from tools.phase2.load_summary import PanelTopologyTools
from tools.phase2.panel_apply import panel_apply
from tools.phase2.panel_context import build_panel_design_context
from tools.phase2.panel_drafts import Actor, PanelDraftService
from tools.phase2.panel_form import PanelForms
from tools.phase2.panel_location import PanelLocationTools, spaces_near, storey_geometry
from tools.phase2.panel_sld import PanelSldRenderer
from tools.registry import ToolRegistry
from workflow.pipeline import TransitionError
from workflow.runtime import PlacementBackend

log = logging.getLogger(__name__)

CACHED_MODELS = 3
MAIN_CHECK_RADIUS_M = 2.0  # đọc hình các phòng quanh điểm bấm, không đọc cả tầng


def _blocked(error: PlaybookBlocked) -> TransitionError:
    return TransitionError(
        "Playbook thiếu dữ liệu: "
        + "; ".join(f"{m.entity_id} ({m.reason})" for m in error.missing),
        code=ErrorCode.PLAYBOOK_MISSING_DATA,
        missing=[m.model_dump(mode="json") for m in error.missing],
    )


class PanelBackend:
    """Dịch vụ stage ``panels`` dùng chung store/provider của ``PlacementBackend``."""

    def __init__(self, base: PlacementBackend, contexts: ContextStore | None = None):
        self.base = base
        self.contexts = contexts or ContextStore(base.client)
        # Đọc hình một tầng IFC Revit mất khoảng một phút nên giữ lại theo (model, playbook).
        self._readers: OrderedDict[tuple[str, str], BuildingReader] = OrderedDict()
        self._geometry: OrderedDict[tuple[str, ...], StoreyGeometry] = OrderedDict()
        self._ifc_lock = threading.RLock()

    # --- nguồn đã duyệt / đã ghim -------------------------------------------------------

    def current_devices(self, project_id: str) -> dict[str, Any]:
        """Bản nháp devices hiện tại (docs/agent-flow.md §3.1): panels không đợi devices được duyệt."""
        row = self.base.revisions.latest(project_id, Stage.DEVICES)
        if row is None:
            raise TransitionError(
                "Chưa có bản nháp devices; hãy chạy devices trước khi phân tủ", reason="no_devices"
            )
        return row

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
        key = (str(state["model_revision"]), str(state["playbook_revision"]))
        with self._ifc_lock:
            if key not in self._readers:
                self._readers[key] = BuildingReader(
                    state["architecture_path"], state["model_revision"], snapshot.object_rules
                )
            return _recent(self._readers, key, CACHED_MODELS)

    def geometry(
        self,
        state: dict[str, Any],
        context: PanelDesignContext,
        reader: BuildingReader,
        devices: list[PlacedDevice],
    ) -> Callable[[str], StoreyGeometry]:
        ref = next(r for r in context.source_refs.upstream if r.stage == Stage.DEVICES)

        def load(storey_id: str) -> StoreyGeometry:
            key = (
                str(state["model_revision"]),
                str(state["playbook_revision"]),
                ref.payload_hash,
                storey_id,
            )
            with self._ifc_lock:
                if key not in self._geometry:
                    self._geometry[key] = storey_geometry(reader, storey_id, devices)
                return _recent(self._geometry, key, CACHED_MODELS * 5)

        return load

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
            storey_geometry=self.geometry(state, context, reader, devices),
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
        self.base.add_pipeline_tools(registry, state["project_id"], Stage.PANELS)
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


def _recent[K, V](cache: OrderedDict[K, V], key: K, size: int) -> V:
    cache.move_to_end(key)
    while len(cache) > size:
        cache.popitem(last=False)
    return cache[key]


class PanelsRunner:
    """StageRunner cho ``panels``: engine dựng phương án (M20) hoặc đối soát (§5.4), không gọi LLM."""

    def __init__(self, backend: PanelBackend):
        self.backend = backend

    def preflight(self, project_id: str) -> None:
        """Từ chối trước khi chạy nếu kỹ sư chưa đặt tủ tổng."""
        latest = self.backend.base.revisions.latest(project_id, Stage.PANELS)
        payload = PanelPlanPayload.model_validate(latest["payload"]) if latest else None
        if main_panel(payload) is None:
            raise TransitionError(
                "Chưa đặt tủ tổng. Hãy đặt tủ tổng lên tường trên mặt bằng rồi chạy lại",
                reason="main_panel_missing",
            )

    async def run(self, context):  # noqa: ANN001, ANN201
        backend = self.backend
        state = await asyncio.to_thread(backend.base.runtime_state, context.project_id)
        state = {**state, "playbook_revision": context.playbook_revision}
        devices = await asyncio.to_thread(backend.current_devices, context.project_id)
        pinned = await asyncio.to_thread(backend.build_context, state, devices)
        if context.reconcile:
            return await self.reconcile(context, state, devices, pinned)
        return await asyncio.to_thread(self.build, context, state, pinned)

    def build(self, context, state, pinned):  # noqa: ANN001, ANN201
        """``build_panel_plan`` → lưu draft (kể cả khi còn lỗi, kèm danh sách lỗi)."""
        from workflow.orchestrator import RunOutcome

        service, _, _, snapshot = self.backend.service(state, pinned)
        previous = service.payload_of(service.latest())
        main = main_panel(previous)
        if previous is None or main is None:
            raise TransitionError("Chưa đặt tủ tổng trên mặt bằng", reason="main_panel_missing")
        if main.storey_id not in {s.storey_id for s in pinned.storeys}:
            raise TransitionError(
                "Tầng đặt tủ tổng không còn trong model; hãy đặt lại tủ tổng",
                reason="main_panel_missing",
            )
        mode = context.options.get("panel_tree_mode") or "auto"
        try:
            built = build_panel_plan(pinned, previous, mode, service.storey, snapshot.catalog)
        except PlaybookBlocked as error:
            raise _blocked(error) from error
        saved = service.save_built(built, f"panels:run:{context.run_id}")
        data = _summary(pinned, built, saved.validation.model_dump(mode="json"))
        log.info(
            "panel plan built",
            extra={
                "project_id": context.project_id,
                "stage": "panels",
                "version": saved.version,
                "panels": len(built.payload.panels),
                "circuits": len(built.payload.circuits),
            },
        )
        return RunOutcome(
            text="\n".join(
                [
                    f"Đã dựng {len(built.payload.panels)} tủ, {len(built.payload.circuits)} mạch "
                    f"(bản {saved.version}).",
                    *built.payload.rationale,
                ]
            ),
            data={"context_id": pinned.context_id, "version": saved.version, **data},
        )

    async def reconcile(self, context, state, devices_row, pinned):  # noqa: ANN001, ANN201
        """§5.4: đối soát bản nháp panels (đang STALE) với bản nháp devices hiện tại.

        Lưu draft ``origin=reconcile`` (giữ thực thể có fingerprint không đổi). Thiết bị mới được gán
        mạch bằng engine; cái không gán được nằm trong ``report.unassigned_ids`` cho kỹ sư.
        """
        from workflow.orchestrator import RunOutcome

        backend, project_id = self.backend, context.project_id
        revisions = backend.base.revisions
        prev_row = await asyncio.to_thread(revisions.latest, project_id, Stage.PANELS)
        if prev_row is None:
            raise TransitionError("Chưa có bản nháp panels để đối soát", reason="no_draft")
        previous = PanelPlanPayload.model_validate(prev_row["payload"])
        if not previous.circuits:  # mới đặt tủ tổng: chưa có gì để đối soát, dựng luôn
            return await asyncio.to_thread(self.build, context, state, pinned)
        old_context = await asyncio.to_thread(
            backend.pinned_context, project_id, previous.context_id
        )
        base_ref = next(
            (r for r in old_context.source_refs.upstream if r.stage == Stage.DEVICES), None
        )
        target_ref = next(
            (r for r in pinned.source_refs.upstream if r.stage == Stage.DEVICES), None
        )
        changes = device_changeset(
            old_context.devices, pinned.devices, base=base_ref, target=target_ref
        )
        service, *_ = await asyncio.to_thread(backend.service, state, pinned)
        result = reconcile_panels(previous, old_context, pinned, changes)
        # Thiết bị mới được engine đưa vào mạch còn chỗ hoặc mở mạch mới (attach_new_devices, M20).
        result = await asyncio.to_thread(attach_to_reconcile, pinned, result, service.storey)
        request_id = (
            f"reconcile:{prev_row['version']}:{devices_row['plan_id']}:{devices_row['version']}"
        )
        saved = await asyncio.to_thread(service.save_reconciled, result, previous, request_id)
        counts: dict[str, int] = {}
        for entity in result.report.entities:
            counts[entity.status] = counts.get(entity.status, 0) + 1
        log.info(
            "panels reconciled",
            extra={
                "project_id": project_id,
                "stage": "panels",
                "version": saved.version,
                "counts": counts,
                "unassigned": len(result.report.unassigned_ids),
            },
        )
        report = result.report.model_dump(mode="json")
        text = (
            f"Đối soát panels: lưu bản {saved.version} "
            f"({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))})."
        )
        if result.report.unassigned_ids:
            text += f"\nCòn thiết bị chưa gán mạch: {', '.join(result.report.unassigned_ids)}."
        return RunOutcome(
            text=text,
            data={"context_id": pinned.context_id, "version": saved.version, "report": report},
        )


def _summary(
    context: PanelDesignContext, built: BuiltPlan, validation: dict[str, Any]
) -> dict[str, Any]:
    names = {s.storey_id: s.name for s in context.storeys}
    payload = built.payload
    loads = {p.panel_id: p for p in payload.phase_loads}
    return {
        "panels": [
            {
                "name": p.name,
                "role": p.role,
                "storey": names.get(p.storey_id),
                "circuits": sum(
                    c.panel_id == p.panel_id and c.kind != "spare" for c in payload.circuits
                ),
                "spares": sum(
                    c.panel_id == p.panel_id and c.kind == "spare" for c in payload.circuits
                ),
                "unbalance_pct": loads[p.panel_id].unbalance_pct if p.panel_id in loads else None,
                "located": p.location is not None,
            }
            for p in payload.panels
        ],
        "rationale": payload.rationale,
        "unassigned": len(payload.unassigned_device_ids),
        "valid": validation["valid"],
        "missing": [m.model_dump(mode="json") for m in built.missing],
    }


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
        service, _reader, devices, _snapshot = backend.service(state, context)
        # M11: form thêm/sửa tủ, mạch → thao tác chuẩn. Host AI đi cùng đường (M25).
        with backend._ifc_lock:
            try:
                operations = PanelForms(service, devices).operations(list(operations))
            except PlaybookBlocked as error:
                raise _blocked(error) from error
        output, notes = service.modify(version, operations, actor)
        return {**output.model_dump(mode="json"), "assumptions": notes}

    def form(
        self,
        project_id: str,
        entity_id: str | None,
        values: dict[str, Any],
        entity_type: str | None = None,
    ) -> dict[str, Any]:
        """Form thêm/sửa tủ, mạch, nhóm RCD trên draft mới nhất (§8.3.1, chỉ đọc)."""
        backend = self.backend
        revision = backend.base.revisions.latest(project_id, Stage.PANELS)
        if revision is None:
            raise KeyError("panels: chưa có draft")
        context = backend.pinned_context(project_id, revision["payload"]["context_id"])
        state = backend.state_for_revision(project_id, revision)
        service, _reader, devices, _snapshot = backend.service(state, context)
        with backend._ifc_lock:
            try:
                result = PanelForms(service, devices).form(entity_type, entity_id, values)
            except PlaybookBlocked as error:
                raise _blocked(error) from error
        return result.model_dump(mode="json")

    def place_main_panel(
        self, project_id: str, request: PlaceMainPanelInput, actor: Actor = "engineer"
    ) -> PlaceMainPanelOutput:
        """M20, M25: kiểm tra điểm vừa chọn và (trừ ``dry_run``) lưu tủ tổng vào draft."""
        backend, revisions = self.backend, self.backend.base.revisions
        latest = revisions.latest(project_id, Stage.PANELS)
        devices_row = backend.current_devices(project_id)
        context, state = None, None
        if latest is not None:
            payload = PanelPlanPayload.model_validate(latest["payload"])
            pinned = backend.pinned_context(project_id, payload.context_id)
            ref = next(r for r in pinned.source_refs.upstream if r.stage == Stage.DEVICES)
            # Phương án đã có mạch thì sửa trên đúng context của nó; bản chỉ có tủ tổng thì theo
            # bản devices hiện tại.
            if payload.circuits or ref.version == int(devices_row["version"]):
                context, state = pinned, backend.state_for_revision(project_id, latest)
        if context is None or state is None:
            state = backend.base.runtime_state(project_id)
            if backend.base.playbook is not None:
                snapshot = backend.base.playbook.snapshot(project_id)
                state = {**state, "playbook_revision": snapshot.playbook_revision}
            context = backend.build_context(state, devices_row)
        if request.storey_id not in {s.storey_id for s in context.storeys}:
            raise ValueError("Tầng không có trong model")
        service, reader, devices, _ = backend.service(state, context)
        previous = service.payload_of(service.latest())
        with backend._ifc_lock:
            near = spaces_near(
                reader, request.storey_id, request.x_m, request.y_m, MAIN_CHECK_RADIUS_M
            )
            geometry = storey_geometry(reader, request.storey_id, devices, near)
        others = [p for p in previous.panels if p.role != "main"] if previous else []
        geometry = replace(geometry, panels=[p for p in others if p.storey_id == request.storey_id])
        try:
            check = check_main_panel(
                context,
                request.storey_id,
                request.x_m,
                request.y_m,
                request.mounting,
                geometry,
            )
        except PlaybookBlocked as error:
            raise _blocked(error) from error
        if request.dry_run:
            return PlaceMainPanelOutput(check=check)
        saved, moved = service.place_main_panel(check, request.expected_version, actor)
        return PlaceMainPanelOutput(
            check=check,
            saved=True,
            plan_id=saved.plan_id,
            version=saved.version,
            needs_rerun=moved,
        )

    def restored(self, project_id: str, plan_id: str, version: int) -> None:
        """Undo/Redo (§8.3.2): SLD gắn theo version nên phải render lại cho version mới."""
        base = self.backend.base
        row = base.revisions.get(project_id, Stage.PANELS, version)
        if row is not None and not row["payload"].get("circuits"):
            return  # bản chỉ có tủ tổng: chưa có gì để vẽ
        PanelSldRenderer(base.client, project_id, base.revisions).render(plan_id, version)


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
