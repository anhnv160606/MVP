"""Bind tool, store và provider vào một project/revision cụ thể cho stage ``devices`` (§10).

Trạng thái bền vững nằm trên Supabase: ``project_state``, ``stage_states``, ``design_revisions``,
``questionnaire_revisions``, ``agent_turns``; snapshot playbook ở bucket ``playbook-snapshots``.
File IFC cục bộ chỉ là cache trong ``workspace_dir`` (kiểm SHA-256, xóa được).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import threading
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any

from agent.context_builder import build_device_context, room_index
from agent.pipeline import TransitionError, toolset_for
from agent.trace import run_traced_agent
from config.settings import Settings
from contracts.common import SourceRefs, Stage
from contracts.questionnaire import LoadContext
from database.agent_trace_store import AgentTraceStore
from database.event_store import EventStore
from database.ifc_storage import download_ifc
from database.playbook_store import PlaybookRepository
from database.project_store import ProjectStore, get_file_record
from database.proposal_store import ProposalStore
from database.questionnaire_store import QuestionnaireStore
from database.revision_store import RevisionStore
from ifc_engine.reader import BuildingReader
from llm.factory import create_llm
from tools.common.pipeline_tools import PipelineTools, register_pipeline_tools
from tools.common.playbook_tools import register_playbook_tools
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase0.questionnaire_get_load_context import questionnaire_get_load_context
from tools.phase1.device_form import DeviceForms
from tools.phase1.lighting_tools import LightingTools
from tools.phase1.placement_apply import placement_apply
from tools.phase1.placement_context import PlacementContextTools
from tools.phase1.placement_drafts import PlacementService
from tools.phase1.playbook_tools import PlaybookPhase1Tools
from tools.phase1.room_tools import RoomTools
from tools.registry import ToolRegistry

log = logging.getLogger(__name__)


def survey_answers(survey: dict[str, Any] | None) -> dict[tuple[str, str | None], Any]:
    """Trả lời phiếu khảo sát theo (mã câu hỏi, space_id | None); bảng hỏi dạng cũ → rỗng."""
    return {
        (str(a["question_id"]), a.get("scope_id")): a.get("value")
        for a in (survey or {}).get("answers", [])
    }


class PlacementBackend:
    def __init__(
        self,
        settings: Settings,
        client: Any,
        questionnaire_store: QuestionnaireStore | None,
        *,
        projects: ProjectStore | None = None,
        revisions: RevisionStore | None = None,
        events: EventStore | None = None,
        playbook: PlaybookRepository | None = None,
        proposals: ProposalStore | None = None,
        traces: AgentTraceStore | None = None,
        llm_factory: Any = create_llm,
    ):
        self.settings, self.client, self.questionnaires = settings, client, questionnaire_store
        self.projects = projects or (ProjectStore(client) if client is not None else None)
        self.revisions = revisions or (RevisionStore(client) if client is not None else None)
        self.events = events or (EventStore(client) if client is not None else None)
        self.playbook = playbook or (PlaybookRepository(client) if client is not None else None)
        self.proposals = proposals or (ProposalStore(client) if client is not None else None)
        # Trace + chính sách tool (§7.5, F037); None → không ghi trace, chính sách mặc định.
        self.traces = traces or (AgentTraceStore(client) if client is not None else None)
        self.llm_factory = llm_factory

    def add_pipeline_tools(self, registry: ToolRegistry, project_id: str, stage: Stage) -> None:
        """Tool chung §8.6 (``pipeline_get_status``, ``pipeline_propose_change``) cho mọi stage."""
        if self.proposals is None or self.projects is None or self.revisions is None:
            return
        register_pipeline_tools(
            registry,
            PipelineTools(
                project_id,
                stage,
                projects=self.projects,
                revisions=self.revisions,
                proposals=self.proposals,
            ),
        )

    # --- trạng thái suy ra từ Supabase --------------------------------------------------

    def _cached_file(self, project_id: str, row: dict[str, Any]) -> Path:
        """Tải IFC về cache ``workspace_dir/{project_id}/{file_id}.ifc`` nếu thiếu/sai SHA-256."""
        path = Path(self.settings.workspace_dir).resolve() / project_id / f"{row['id']}.ifc"
        if path.is_file():
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == row["sha256"]:
                    return path
        path.parent.mkdir(parents=True, exist_ok=True)
        download_ifc(self.client, row["bucket"], row["object_path"], path)
        return path

    def _working_model(self, project_id: str) -> dict[str, Any] | None:
        rows = (
            self.client.table("project_files")
            .select("*")
            .eq("project_id", project_id)
            .eq("file_kind", "working_model")
            .eq("status", "ready")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
            .data
        )
        return rows[0] if rows else None

    def runtime_state(self, project_id: str) -> dict[str, Any]:
        record = self.projects.get_state(project_id)
        architecture = get_file_record(self.client, project_id, record.architecture_file_id)
        architecture_path = str(self._cached_file(project_id, architecture))
        working = self._working_model(project_id)
        latest = self.revisions.latest(project_id, Stage.DEVICES)
        return {
            "project_id": project_id,
            "state_revision": record.state_revision,
            "phase": record.phase,
            "architecture_file_id": record.architecture_file_id,
            "architecture_path": architecture_path,
            "model_revision": record.model_revision,
            # IFC tải về: working model mới nhất (base + layer đã duyệt), nếu chưa có thì base.
            "ifc_path": str(self._cached_file(project_id, working))
            if working
            else architecture_path,
            "questionnaire_revision": record.questionnaire_revision,
            "supply_profile_id": record.supply_profile_id,
            "last_error": record.last_error,
            "plan": None
            if latest is None
            else {
                "plan_id": latest["plan_id"],
                "version": latest["version"],
                "review_status": latest["review_status"],
            },
        }

    def object_rules(self, state: dict[str, Any]) -> list:
        revision = state.get("playbook_revision")
        if self.playbook is None or not revision:
            return []
        return self.playbook.load(revision).object_rules

    def load_context(self, state: dict[str, Any]) -> dict[str, Any]:
        """LoadContext (dict) của revision bảng hỏi ghim trong state (mới nhất nếu None)."""
        return questionnaire_get_load_context(
            state["project_id"],
            questionnaire_revision=state.get("questionnaire_revision"),
            store=self.questionnaires,
        ).model_dump(mode="json")["data"]

    # --- dịch vụ đặt thiết bị ------------------------------------------------------------

    def service(self, state: dict[str, Any]) -> PlacementService:
        """``PlacementService`` ghim (model, playbook, questionnaire) của lượt chạy/draft."""
        if self.playbook is None or not state.get("playbook_revision"):
            raise ValueError(
                "Chưa ghim playbook_revision cho lượt chạy (orchestrator.playbook_source)"
            )
        snapshot = self.playbook.load(state["playbook_revision"])
        context = LoadContext.model_validate(self.load_context(state))
        reader = BuildingReader(
            state["architecture_path"], state["model_revision"], snapshot.object_rules
        )
        refs = SourceRefs(
            project_id=state["project_id"],
            architecture_file_id=state["architecture_file_id"],
            model_revision=state["model_revision"],
            questionnaire_revision=context.questionnaire_revision or None,
            playbook_revision=state["playbook_revision"],
        )
        return PlacementService(
            state["project_id"],
            reader=reader,
            snapshot=snapshot,
            revisions=self.revisions,
            source_refs=refs,
            requirements=context.requirements,
            answers=survey_answers(context.survey),
        )

    def registry(
        self,
        state: dict[str, Any],
        context: dict[str, Any] | None = None,
        service: PlacementService | None = None,
        lighting: LightingTools | None = None,
        rooms: RoomTools | None = None,
    ) -> ToolRegistry:
        service = service or self.service(state)
        registry = ToolRegistry()
        inspection = IfcInspection(
            state["architecture_path"], state["model_revision"], service.snapshot.object_rules
        )
        for tool in inspection.tools():
            registry.add(tool)
        for tool in PlaybookPhase1Tools(service.snapshot).tools():
            registry.add(tool)
        register_playbook_tools(registry, service.snapshot)
        for tool in PlacementContextTools(service).tools():
            registry.add(tool)
        for tool in service.tools():
            registry.add(tool)
        lighting = lighting or LightingTools(service)
        for tool in lighting.tools():
            registry.add(tool)
        for tool in (rooms or RoomTools(service, lighting)).tools():
            registry.add(tool)
        project_id, revision = state["project_id"], state.get("questionnaire_revision")
        store = self.questionnaires

        def questionnaire_load_context(space_id: str | None = None) -> Any:
            """Questionnaire requirements pinned to this run (requirement_id, space, load class, count, p_w, phases), plus building-level unallocated loads and unknowns. Optional space_id filters one room."""
            return questionnaire_get_load_context(project_id, space_id, revision, store=store)

        registry.add(questionnaire_load_context, name="questionnaire_get_load_context")
        self.add_pipeline_tools(registry, project_id, Stage.DEVICES)
        return registry

    async def traced_agent(  # noqa: ANN201
        self,
        llm,  # noqa: ANN001
        registry: ToolRegistry,
        toolset,  # noqa: ANN001
        message: str,
        *,
        project_id: str,
        stage: Stage,
        system_prompt: str,
        history: list[dict[str, str]],
        run_id: str | None = None,
        on_event=None,  # noqa: ANN001
    ):
        """Chạy Agent của một stage với chính sách tool + trace (dùng chung mọi stage, §7.5)."""
        return await run_traced_agent(
            llm=llm,
            registry=registry,
            toolset=toolset,
            message=message,
            project_id=project_id,
            stage=stage,
            default_max_rounds=self.settings.max_agent_rounds,
            store=self.traces,
            run_id=run_id,
            system_prompt=system_prompt,
            history=history,
            on_event=on_event,
        )

    async def run_agent(  # noqa: ANN201
        self,
        state,  # noqa: ANN001
        context,  # noqa: ANN001
        message,  # noqa: ANN001
        *,
        feedback="",  # noqa: ANN001
        on_event=None,  # noqa: ANN001
        run_id=None,  # noqa: ANN001
    ):
        project_id = state["project_id"]
        service = await asyncio.to_thread(self.service, state)
        lighting = LightingTools(service)  # dùng chung: room_index và tool đọc cùng cache
        room_tools = RoomTools(service, lighting)
        # F046, F051: ổ cắm, điều hòa, bình nóng lạnh, quạt hút do engine đặt trước khi Agent chạy.
        await asyncio.to_thread(room_tools.seed_devices, f"seed:{run_id or uuid.uuid4()}")
        skip = await asyncio.to_thread(room_tools.engine_requirement_ids)
        rooms = await asyncio.to_thread(room_index, service, lighting, skip)
        prompt = await asyncio.to_thread(
            build_device_context, state, context, feedback, rooms, service.engine_load_classes()
        )
        llm = self.llm_factory(system_prompt=prompt, settings=self.settings)
        try:
            registry = await asyncio.to_thread(
                self.registry, state, context, service, lighting, room_tools
            )
            history = await asyncio.to_thread(self.events.turns, project_id, Stage.DEVICES)
            llm.load_history(history)
            self.events.append_turn(project_id, Stage.DEVICES, "user", message)
            text = await self.traced_agent(
                llm,
                registry,
                toolset_for(Stage.DEVICES),
                message,
                project_id=project_id,
                stage=Stage.DEVICES,
                system_prompt=prompt,
                history=history,
                run_id=run_id,
                on_event=on_event,
            )
            self.events.append_turn(project_id, Stage.DEVICES, "assistant", text)
            return {"text": text}
        finally:
            await llm.close()

    def state_for_revision(self, project_id: str, revision: dict[str, Any]) -> dict[str, Any]:
        """State với nguồn ghim của một revision (sửa/duyệt draft dùng đúng nguồn đã ghim)."""
        refs = revision["source_refs"]
        return {
            **self.runtime_state(project_id),
            "playbook_revision": refs["playbook_revision"],
            "questionnaire_revision": refs.get("questionnaire_revision"),
        }


class DevicesRunner:
    """StageRunner cho ``devices``: Agent đặt thiết bị với tool ``placement_*`` (§10)."""

    def __init__(self, backend: PlacementBackend):
        self.backend = backend

    async def run(self, context):  # noqa: ANN001, ANN201
        from agent.orchestrator import RunOutcome

        backend = self.backend
        state = await asyncio.to_thread(backend.runtime_state, context.project_id)
        load = await asyncio.to_thread(
            backend.load_context, {**state, "questionnaire_revision": None}
        )
        if load.get("status") == "missing":
            raise TransitionError("Nộp bảng hỏi trước khi đặt thiết bị", reason="no_questionnaire")
        # Bảng hỏi gắn với IFC kiến trúc gốc.
        if load["model_revision"] != state["model_revision"]:
            raise TransitionError(
                "Bảng hỏi tham chiếu revision kiến trúc khác", code="STALE_SOURCE"
            )
        state = {
            **state,
            "questionnaire_revision": load["questionnaire_revision"],
            "playbook_revision": context.playbook_revision,
        }
        result = await backend.run_agent(
            state,
            load,
            context.message,
            feedback=context.feedback,
            on_event=context.on_event,
            run_id=context.run_id,
        )
        return RunOutcome(text=result["text"])


class DevicesEditor:
    """DraftEditor cho ``devices``: kỹ sư sửa draft qua API (khóa trường đã sửa, §5.2).

    ``PlacementService`` được giữ giữa các lần sửa theo nguồn đã ghim (model, playbook, bảng hỏi): chỉ
    cache hình học IFC tái tạo được, draft luôn đọc lại từ Supabase (F047). IFC lớn mất hàng phút để
    dựng hình cửa; ``form()`` đọc trước ở nền để lần lưu đầu tiên không phải chờ.
    """

    MAX_SERVICES = 3

    def __init__(self, backend: PlacementBackend):
        self.backend = backend
        self._guard = threading.Lock()
        self._services: OrderedDict[tuple[Any, ...], tuple[PlacementService, Any]] = OrderedDict()

    def _service(self, project_id: str, revision: dict[str, Any]) -> tuple[PlacementService, Any]:
        """(service, khóa): ifcopenshell không an toàn đa luồng nên mọi lượt dùng giữ khóa này."""
        state = self.backend.state_for_revision(project_id, revision)
        key = (
            project_id,
            state["architecture_file_id"],
            state["model_revision"],
            state["playbook_revision"],
            state["questionnaire_revision"],
        )
        with self._guard:
            found = self._services.get(key)
            if found is None:
                found = (self.backend.service(state), threading.RLock())
                self._services[key] = found
                while len(self._services) > self.MAX_SERVICES:
                    self._services.popitem(last=False)
            self._services.move_to_end(key)
        return found

    @staticmethod
    def _warm(service: PlacementService, lock: Any) -> None:
        """Đọc trước hình học cần cho bước kiểm tra; nhả khóa giữa các phòng để form không bị chặn."""
        try:
            for space in service.spaces():
                with lock:
                    service.openings(space.space_id)
                time.sleep(0.05)  # nhường khóa cho form/lưu đang chờ
        except Exception:  # noqa: BLE001 — chỉ là đọc trước; lần lưu sẽ báo lỗi thật nếu có
            log.warning("device editor warm-up failed", exc_info=True)

    def form(self, project_id: str, entity_id: str | None, values: dict[str, Any]) -> dict:
        """Form thêm/sửa thiết bị trên draft mới nhất (§8.3.1, chỉ đọc)."""
        revision = self.backend.revisions.latest(project_id, Stage.DEVICES)
        if revision is None:
            raise KeyError("devices: chưa có draft")
        with self._guard:
            known = set(self._services)
        service, lock = self._service(project_id, revision)
        with lock:
            result = DeviceForms(RoomTools(service)).form(entity_id, values)
        with self._guard:
            fresh = set(self._services) - known
        if fresh:
            threading.Thread(target=self._warm, args=(service, lock), daemon=True).start()
        return result.model_dump(mode="json")

    def modify(self, project_id, stage, plan_id, version, operations, actor):  # noqa: ANN001, ANN201
        backend = self.backend
        revision = backend.revisions.get(project_id, Stage.DEVICES, version)
        if revision is None or str(revision["plan_id"]) != str(plan_id):
            raise ValueError("Không tìm thấy draft devices cần sửa")
        service, lock = self._service(project_id, revision)
        with lock:
            if actor == "engineer":  # F047: form thêm/sửa; F046: kéo ổ cắm bắt vào tường
                operations = DeviceForms(RoomTools(service)).operations(list(operations))
            return service.modify(version, operations, actor).model_dump(mode="json")


class DevicesApplier:
    """StageApplier cho ``devices``: ``placement_apply`` sinh layer + working model (idempotent)."""

    def __init__(self, backend: PlacementBackend):
        self.backend = backend

    def apply(self, project_id, stage, revision, reviewer):  # noqa: ANN001, ANN201
        backend = self.backend
        state = backend.state_for_revision(project_id, revision)
        snapshot = backend.playbook.load(state["playbook_revision"])
        reader = BuildingReader(
            state["architecture_path"], state["model_revision"], snapshot.object_rules
        )
        result, files = placement_apply(
            project_id,
            revision,
            client=backend.client,
            base_path=Path(state["architecture_path"]),
            snapshot=snapshot,
            space_types={s.space_id: s.space_type for s in reader.spaces()},
            workdir=Path(backend.settings.workspace_dir).resolve() / project_id / "apply",
        )
        log.info("devices applied", extra={"project_id": project_id, "status": result.status})
        return files

    def questionnaire_revision(self, project_id):  # noqa: ANN001, ANN201
        revision = self.backend.questionnaires.current_revision(project_id)
        return revision or None
