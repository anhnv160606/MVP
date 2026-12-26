"""Bind tool và store vào một project/revision cụ thể cho stage ``devices`` (§10).

Trạng thái bền vững nằm trên Supabase: ``project_state``, ``stage_states``, ``design_revisions``,
``questionnaire_revisions``; snapshot playbook ở bucket ``playbook-snapshots``.
File IFC cục bộ chỉ là cache trong ``workspace_dir`` (kiểm SHA-256, xóa được).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

from config.settings import Settings
from contracts.common import SourceRefs, Stage
from contracts.panels import PanelPlanPayload
from contracts.questionnaire import LoadContext
from contracts.sizing import SizingPayload
from database.event_store import EventStore
from database.ifc_storage import download_ifc
from database.playbook_store import PlaybookRepository
from database.project_store import ProjectStore, get_file_record
from database.proposal_store import ProposalStore
from database.questionnaire_store import QuestionnaireStore
from database.revision_store import RevisionStore
from ifc_engine.reader import BuildingReader
from tools.common.pipeline_tools import PipelineTools, register_pipeline_tools
from tools.common.playbook_tools import register_playbook_tools
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase0.questionnaire_get_load_context import questionnaire_get_load_context
from tools.phase1.device_form import DeviceForms
from tools.phase1.device_shapes import device_shapes
from tools.phase1.lighting_tools import LightingTools
from tools.phase1.placement_apply import placement_apply
from tools.phase1.placement_context import PlacementContextTools
from tools.phase1.placement_drafts import PlacementService
from tools.phase1.playbook_tools import PlaybookPhase1Tools
from tools.phase1.room_tools import RoomTools
from tools.phase2.panel_shapes import panel_shapes
from tools.registry import ToolRegistry
from workflow.architecture_cache import ArchitectureCache
from workflow.pipeline import TransitionError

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
    ):
        self.settings, self.client, self.questionnaires = settings, client, questionnaire_store
        self.projects = projects or (ProjectStore(client) if client is not None else None)
        self.revisions = revisions or (RevisionStore(client) if client is not None else None)
        self.events = events or (EventStore(client) if client is not None else None)
        self.playbook = playbook or (PlaybookRepository(client) if client is not None else None)
        self.proposals = proposals or (ProposalStore(client) if client is not None else None)
        self.architecture = ArchitectureCache(settings.workspace_dir)  # M34: panels + routing
        self._file_guard = threading.Lock()
        self._file_locks: dict[Path, threading.Lock] = {}

    def add_pipeline_tools(self, registry: ToolRegistry, project_id: str, stage: Stage) -> None:
        """Tool chung §8.6 (``pipeline_get_status``) cho mọi stage."""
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
        # Trang mở project gọi nhiều API cùng lúc: chỉ một luồng tải, luồng khác chờ rồi dùng chung.
        with self._file_guard:
            lock = self._file_locks.setdefault(path, threading.Lock())
        with lock:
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
            unallocated=context.unallocated,
        )

    def registry(
        self,
        state: dict[str, Any],
        context: dict[str, Any] | None = None,
        service: PlacementService | None = None,
        lighting: LightingTools | None = None,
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
        project_id, revision = state["project_id"], state.get("questionnaire_revision")
        store = self.questionnaires

        def questionnaire_load_context(space_id: str | None = None) -> Any:
            """Questionnaire requirements pinned to this run (requirement_id, space, load class, count, p_w, phases), plus building-level unallocated loads and unknowns. Optional space_id filters one room."""
            return questionnaire_get_load_context(project_id, space_id, revision, store=store)

        registry.add(questionnaire_load_context, name="questionnaire_get_load_context")
        self.add_pipeline_tools(registry, project_id, Stage.DEVICES)
        return registry

    def state_for_revision(self, project_id: str, revision: dict[str, Any]) -> dict[str, Any]:
        """State với nguồn ghim của một revision (sửa/duyệt draft dùng đúng nguồn đã ghim)."""
        refs = revision["source_refs"]
        return {
            **self.runtime_state(project_id),
            "playbook_revision": refs["playbook_revision"],
            "questionnaire_revision": refs.get("questionnaire_revision"),
        }


class DevicesRunner:
    """StageRunner cho ``devices`` (M12): bốn engine đặt đèn, thiết bị điện, ổ cắm chung, công tắc trong một
    lượt và lưu một draft. Host AI chỉ giải thích kết quả và sửa nhỏ đèn/công tắc theo lời kỹ sư.

    Có ``editor``: lấy ``PlacementService`` từ cache của editor (cùng nguồn ghim) để brief và tool của host
    dùng lại hình học đã đọc."""

    def __init__(self, backend: PlacementBackend, editor: DevicesEditor | None = None):
        self.backend, self.editor = backend, editor

    async def run(self, context):  # noqa: ANN001, ANN201
        from workflow.orchestrator import RunOutcome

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
        if self.editor is None:
            service = await asyncio.to_thread(backend.service, state)
            lock: Any = contextlib.nullcontext()
        else:
            service, lock = await asyncio.to_thread(self.editor.service_for_state, state)

        def seed() -> tuple[int, list[str]]:
            with lock:
                return RoomTools(service, LightingTools(service)).seed_devices(
                    f"seed:{context.run_id}"
                )

        version, notes = await asyncio.to_thread(seed)
        text = f"Engine đã đặt thiết bị theo quy tắc, lưu bản nháp {version}."
        return RunOutcome(text="\n".join([text, *notes]), data={"version": version})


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
        return self.service_for_state(self.backend.state_for_revision(project_id, revision))

    def service_for_state(self, state: dict[str, Any]) -> tuple[PlacementService, Any]:
        """(service, khóa) theo nguồn ghim trong ``state``. ``DevicesRunner`` dùng chung cache này
        (M03): hình học IFC engine đã đọc (cửa ~70 s/phòng đầu trên ctr.ifc) không phải đọc lại cho
        brief và tool của host."""
        project_id = state["project_id"]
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

    def service_for(
        self, project_id: str, revision: dict[str, Any]
    ) -> tuple[PlacementService, Any]:
        """(service, khóa) theo nguồn đã ghim của ``revision``, dùng chung cache với form/sửa
        (brief của phiên stage, M02)."""
        return self._service(project_id, revision)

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

    def form(
        self,
        project_id: str,
        entity_id: str | None,
        values: dict[str, Any],
        entity_type: str | None = None,  # stage này chỉ có thiết bị
    ) -> dict:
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

    def modify(self, project_id, stage, plan_id, version, operations, actor, replace=None):  # noqa: ANN001, ANN201
        backend = self.backend
        revision = backend.revisions.get(project_id, Stage.DEVICES, version)
        if revision is None or str(revision["plan_id"]) != str(plan_id):
            raise ValueError("Không tìm thấy draft devices cần sửa")
        service, lock = self._service(project_id, revision)
        with lock:
            # F047: form thêm/sửa; F046: kéo ổ cắm bắt vào tường. Host AI đi cùng đường (M25).
            operations = DeviceForms(RoomTools(service)).operations(list(operations))
            return service.modify(version, operations, actor, replace).model_dump(mode="json")

    def shapes(self, project_id: str) -> dict[str, Any]:
        """Hình thiết bị và tủ của draft mới nhất cho tab 3D (§6.5, chỉ đọc)."""
        revision = self.backend.revisions.latest(project_id, Stage.DEVICES)
        if revision is None:
            return {"version": None, "shapes": {}, "items": {}}
        service, lock = self._service(project_id, revision)
        with lock:
            result = device_shapes(
                service.payload_of(revision).devices,
                service.snapshot,
                {s.space_id: s.space_type for s in service.spaces()},
                service.reader,
                service.geometry,
            )
        cabinets = self._panel_shapes(project_id)
        return {
            "version": revision["version"],
            "shapes": {**result["shapes"], **cabinets["shapes"]},
            "items": {**result["items"], **cabinets["items"]},
        }

    def _panel_shapes(self, project_id: str) -> dict[str, Any]:
        """Tủ của draft ``panels`` mới nhất; CB chỉ lấy khi bản sizing tính trên đúng version tủ đó."""
        revisions = self.backend.revisions
        row = revisions.latest(project_id, Stage.PANELS)
        if row is None:
            return {"shapes": {}, "items": {}}
        sized = revisions.latest(project_id, Stage.SIZING)
        sizing = SizingPayload.model_validate(sized["payload"]) if sized is not None else None
        if sizing is not None:
            ref = sizing.panels_ref
            if (ref.plan_id, ref.version) != (str(row["plan_id"]), int(row["version"])):
                sizing = None
        return panel_shapes(PanelPlanPayload.model_validate(row["payload"]), sizing)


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
            walls=reader,
            workdir=Path(backend.settings.workspace_dir).resolve() / project_id / "apply",
        )
        log.info("devices applied", extra={"project_id": project_id, "status": result.status})
        return files

    def questionnaire_revision(self, project_id):  # noqa: ANN001, ANN201
        revision = self.backend.questionnaires.current_revision(project_id)
        return revision or None
