"""Bind tools, storage and providers to a single project's current IFC revision.

Trạng thái bền vững nằm trên Supabase (F002): ``project_state``, ``stage_states``,
``design_revisions``, ``agent_turns``. File IFC cục bộ chỉ là cache trong ``workspace_dir``.
"""

import asyncio
import hashlib
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from agent.agent import Agent
from agent.context_builder import build_device_context
from agent.pipeline import toolset_for
from config.settings import Settings
from contracts.common import (
    RevisionDiff,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from database.event_store import EventStore
from database.ifc_storage import download_ifc
from database.playbook_store import PlaybookRepository
from database.project_store import ProjectStore, get_file_record, snapshot_from_dict
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from ifc_engine.reader import read_spaces
from llm.factory import create_llm
from tools import ifc_write, playbook
from tools.calc_preliminary_load import calc_preliminary_load, load_catalog_from_snapshot
from tools.ifc_read import (
    ifc_get_placement_context,
    ifc_list_placed_devices,
    playbook_client_context,
)
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase0.questionnaire_get_load_context import questionnaire_get_load_context
from tools.registry import ToolRegistry

log = logging.getLogger(__name__)


class PlacementBackend:
    def __init__(
        self,
        settings: Settings,
        client,
        questionnaire_store,
        *,
        projects: ProjectStore | None = None,
        revisions: RevisionStore | None = None,
        events: EventStore | None = None,
        llm_factory=create_llm,
    ):
        self.settings, self.client, self.questionnaires = settings, client, questionnaire_store
        self.projects = projects or (ProjectStore(client) if client is not None else None)
        self.revisions = revisions or (RevisionStore(client) if client is not None else None)
        self.playbook = PlaybookRepository(client) if client is not None else None
        self.events = events or (EventStore(client) if client is not None else None)
        self.llm_factory = llm_factory
        # Con trỏ draft của lượt chạy hiện tại (cache tiến trình; nguồn sự thật là Supabase).
        self.saved_plans: dict[str, dict] = {}

    # --- trạng thái suy ra từ Supabase ---------------------------------------

    def _cached_file(self, project_id: str, row: dict) -> Path:
        """Tải IFC về cache ``workspace_dir/{project_id}/{file_id}.ifc`` nếu thiếu/sai SHA-256."""
        path = Path(self.settings.workspace_dir).resolve() / project_id / f"{row['id']}.ifc"
        if path.is_file():
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == row["sha256"]:
                    return path
        path.parent.mkdir(parents=True, exist_ok=True)
        download_ifc(self.client, row["bucket"], row["object_path"], path)
        return path

    @staticmethod
    def legacy_pointer(revision: dict | None) -> dict | None:
        """Con trỏ tới bản ghi ``phien_ban_phuong_an_bo_tri`` của revision ``devices``."""
        if not revision:
            return None
        payload = revision["payload"]
        return {"plan_id": payload["legacy_plan_id"], "version": payload["legacy_version"]}

    def runtime_state(self, project_id: str) -> dict[str, Any]:
        """Dựng state dạng dict cũ từ ``project_state`` + ``design_revisions`` + cache IFC."""
        record = self.projects.get_state(project_id)
        architecture = get_file_record(self.client, project_id, record.architecture_file_id)
        current = ifc_write._current_file(self.client, project_id, record.architecture_file_id)
        latest = self.revisions.latest(project_id, Stage.DEVICES)
        return {
            "project_id": project_id,
            "state_revision": record.state_revision,
            "phase": record.phase,
            "architecture_file_id": record.architecture_file_id,
            "architecture_path": str(self._cached_file(project_id, architecture)),
            "architecture_revision": record.model_revision,
            "model_revision": record.model_revision,
            "ifc_path": str(self._cached_file(project_id, current)),
            "source_file_id": current["id"],
            "questionnaire_revision": record.questionnaire_revision,
            "last_error": record.last_error,
            "plan": self.legacy_pointer(latest),
            "draft": None
            if latest is None
            else {
                "plan_id": latest["plan_id"],
                "version": latest["version"],
                "review_status": latest["review_status"],
            },
        }

    def record_draft(self, state: dict, context: dict, pointer: dict) -> dict:
        """Ghi bản nháp Phase 1 cũ thành revision ``devices`` (cập nhật ``stage_states.draft_*``).

        TODO(F010): placement_save_draft ghi thẳng design_revisions; bỏ bảng cũ.
        """
        project_id = state["project_id"]
        row = ifc_write.get_placement_plan(project_id, pointer["plan_id"], pointer["version"])
        payload = {
            "legacy_plan_id": row["plan_id"],
            "legacy_version": row["version"],
            "source_file_id": row["source_file_id"],
            "proposals": row["proposals"],
            "legacy_validation": row["validation_result"],
        }
        playbook_revision = state.get("playbook_revision")
        if not playbook_revision:
            raise ValueError(
                "Chưa ghim playbook_revision cho lượt chạy (orchestrator.playbook_source)"
            )
        refs = SourceRefs(
            project_id=project_id,
            architecture_file_id=state["architecture_file_id"],
            model_revision=state["model_revision"],
            questionnaire_revision=context.get("questionnaire_revision"),
            playbook_revision=playbook_revision,
        )
        latest = self.revisions.latest(project_id, Stage.DEVICES)
        payload_hash = canonical_hash(payload)
        saved = self.revisions.save(
            project_id,
            Stage.DEVICES,
            revision_to_row(
                plan_id=row["plan_id"] if latest is None else latest["plan_id"],
                request_id=f"placement:{row['plan_id']}:v{row['version']}",
                payload=payload,
                schema_version=1,
                source_refs=refs,
                validation=ValidationReport(
                    valid=bool(row["validation_result"].get("valid")),
                    validated_payload_hash=payload_hash,
                    checked_rules=["legacy.engine_validate_placements"],
                ),
                diff=RevisionDiff(base_version=None if latest is None else latest["version"]),
                created_by="agent",
            ),
            None if latest is None else latest["version"],
        )
        log.info(
            "placement draft recorded",
            extra={"project_id": project_id, "stage": "devices"},
        )
        return saved["row"]

    def object_rules(self, state: dict) -> list:
        """Quy tắc nhận diện không gian từ snapshot playbook đã ghim (rỗng nếu chưa ghim)."""
        revision = state.get("playbook_revision")
        if self.playbook is None or not revision:
            return []
        return self.playbook.load(revision).object_rules

    def load_context(self, state) -> dict:
        """LoadContext (dict) của revision bảng hỏi ghim trong state (mới nhất nếu None)."""
        return questionnaire_get_load_context(
            state["project_id"],
            questionnaire_revision=state.get("questionnaire_revision"),
            store=self.questionnaires,
        ).model_dump(mode="json")["data"]

    def registry(self, state: dict, context: dict) -> ToolRegistry:
        @contextmanager
        def storage_context():
            with (
                ifc_write.placement_storage_context(self.client),
                playbook_client_context(self.client),
            ):
                yield

        registry = ToolRegistry(context_factory=storage_context)
        path, project_id = state["ifc_path"], state["project_id"]
        inspection = IfcInspection(
            path, state.get("model_revision") or "", self.object_rules(state)
        )
        for tool in inspection.tools():
            registry.add(tool)
        registry.add(ifc_get_placement_context, bound={"ifc_file_path": path})
        registry.add(ifc_list_placed_devices, bound={"ifc_file_path": path})
        for name in playbook.__all__:
            registry.add(getattr(playbook, name))

        def requirements(space_id: str | None = None) -> dict:
            """Read questionnaire requirements pinned to this agent run's revision. Optional space_id is a room GlobalId; includes unknowns and unallocated loads."""
            return questionnaire_get_load_context(
                project_id, space_id, context["questionnaire_revision"], store=self.questionnaires
            ).model_dump(mode="json")

        def validate(proposals: list[dict], rules: dict | None = None) -> dict:
            """Check proposed world-metre positions against this project's current IFC. orientation is yaw degrees. Returns valid/errors/warnings; bbox checks require engineer review."""
            previous = state.get("plan")
            applied = (
                ifc_write._applied_row(self.client, project_id, previous["plan_id"])
                if previous
                else None
            )
            managed = (
                {
                    spec.guid
                    for spec in ifc_write._specs(
                        project_id, previous["plan_id"], applied["proposals"]
                    ).values()
                }
                if applied
                else set()
            )
            return ifc_write._run_validator(
                proposals, Path(path), rules or {}, managed, removing=bool(applied)
            )

        def save(proposals: list[dict]) -> dict:
            """Save the COMPLETE placement proposal as the next durable pending-review revision. Backend recomputes validation; no approval/IFC write occurs. Omitted previous proposals request removal. Keep proposed_id stable."""
            validation = validate(proposals)
            for proposal in proposals:
                # Check the writer contract before an engineer spends time reviewing.
                from ifc_engine.writer import device_spec, resolve_device_mount

                resolve_device_mount(inspection.model, device_spec(project_id, "draft", proposal))
            previous = self.saved_plans.get(project_id) or state.get("plan")
            result = ifc_write.draft_save_placements(
                project_id,
                proposals,
                validation,
                plan_id=previous["plan_id"] if previous else None,
                expected_version=previous["version"] if previous else None,
                source_file_id=state["source_file_id"],
            )
            self.saved_plans[project_id] = result
            self.record_draft(state, context, result)
            return {**result, "validation_result": validation}

        def modify(device_id: str, changes: dict) -> dict:
            """Stage device edits into a NEW draft revision and revalidate. device_id is the draft UUID, not IFC GlobalId. Changes do not modify the approved IFC until review."""
            return edit(device_id, changes=changes)

        def remove(device_id: str, reason: str) -> dict:
            """Stage removal of one draft device UUID with a reason. Referenced IFC devices may block removal; only an approved revision can remove the model object."""
            return edit(device_id, reason=reason)

        def edit(device_id, *, changes=None, reason=None):
            plan = self.saved_plans.get(project_id) or state.get("plan")
            if not plan:
                raise ValueError("Save a draft first")
            with ifc_write.placement_review_context(project_id, plan["plan_id"], plan["version"]):
                result = (
                    ifc_write.ifc_modify_device(device_id, changes)
                    if changes is not None
                    else ifc_write.ifc_remove_device(device_id, reason)
                )
            if result["status"] == "pending_review":
                self.saved_plans[project_id] = {**plan, "version": result["version"]}
                self.record_draft(state, context, self.saved_plans[project_id])
            return result

        def current_plan(offset: int = 0, limit: int = 10) -> dict:
            """Page the current draft with stable device UUIDs, coordinates, validation and version. Read every page before saving a revised COMPLETE plan; use device UUIDs for edit tools."""
            plan = self.saved_plans.get(project_id) or state.get("plan")
            if (
                type(offset) is not int
                or offset < 0
                or type(limit) is not int
                or not 1 <= limit <= 50
            ):
                raise ValueError("offset must be nonnegative; limit must be 1..50")
            if not plan:
                return {"status": "no_draft"}
            row = ifc_write.get_placement_plan(project_id, plan["plan_id"], plan["version"])
            proposals = row["proposals"]
            return {
                **row,
                "proposals": proposals[offset : offset + limit],
                "total": len(proposals),
                "offset": offset,
            }

        def load(scope_type: str, scope_id: str, snapshot: dict) -> dict:
            """Calculate preliminary room/floor/zone load from a revision-pinned snapshot with placements/requirements. Include load_id, room_id, load_class_id, kind and sourced input_W/VA; socket ratings are not consumption. Unknowns remain explicit."""
            revision = state.get("playbook_revision")
            if self.playbook is None or not revision:
                raise ValueError("Chưa ghim playbook_revision cho lượt chạy")
            model = read_spaces(path)
            data = snapshot_from_dict(snapshot, model)
            return calc_preliminary_load(
                data.plan_id,
                data.plan_revision,
                scope_type,
                scope_id,
                snapshot=data,
                playbook=load_catalog_from_snapshot(self.playbook.load(revision)),
            )

        registry.add(requirements, name="questionnaire_get_load_context")
        registry.add(validate, name="engine_validate_placements")
        registry.add(save, name="draft_save_placements")
        registry.add(current_plan, name="draft_get_placements")
        registry.add(modify, name="ifc_modify_device")
        registry.add(remove, name="ifc_remove_device")
        registry.add(load, name="calc_preliminary_load")
        if self.settings.enable_ifcmcp:
            from tools.ifcmcp_read import READ_TOOLS, IfcMCPReader

            reader = IfcMCPReader(path)
            for name in sorted(READ_TOOLS):
                registry.add(
                    getattr(reader.session, name),
                    description=(
                        "Read-only IfcMCP query on the current project's pinned IFC. STEP IDs are model-local; use GlobalIds for placements. "
                        + (getattr(reader.session, name).__doc__ or name)
                    ),
                )
        return registry

    def latest_plan(self, project_id):
        return self.legacy_pointer(self.revisions.latest(project_id, Stage.DEVICES))

    async def run_agent(self, state, context, message, *, feedback="", on_event=None):
        project_id = state["project_id"]
        self.saved_plans.pop(project_id, None)
        rules = await asyncio.to_thread(self.object_rules, state)
        prompt = await asyncio.to_thread(
            build_device_context, {**state, "object_rules": rules}, context, feedback
        )
        llm = self.llm_factory(system_prompt=prompt, settings=self.settings)
        try:
            registry = await asyncio.to_thread(self.registry, state, context)
            history = await asyncio.to_thread(self.events.turns, project_id, Stage.DEVICES)
            llm.load_history(history)
            self.events.append_turn(project_id, Stage.DEVICES, "user", message)
            toolset = registry.subset(toolset_for(Stage.DEVICES))
            text = await Agent(llm, toolset, self.settings.max_agent_rounds).run(
                message, on_event=on_event
            )
            self.events.append_turn(project_id, Stage.DEVICES, "assistant", text)
            return {"text": text, "plan": self.saved_plans.get(project_id)}
        finally:
            await llm.close()

    def approve_and_apply(self, state, reviewer_id):
        plan = state["plan"]
        with ifc_write.placement_storage_context(self.client):
            ifc_write.approve_placement_plan(
                state["project_id"], plan["plan_id"], plan["version"], reviewer_id=reviewer_id
            )
            return ifc_write.ifc_apply_placements_batch(
                plan["plan_id"], plan["version"], state["project_id"]
            )


class DevicesRunner:
    """StageRunner cho ``devices``: bọc Agent Phase 1 (tool cũ tới F010)."""

    def __init__(self, backend: PlacementBackend):
        self.backend = backend

    async def run(self, context):
        from agent.orchestrator import RunOutcome
        from agent.pipeline import TransitionError

        backend = self.backend
        state = await asyncio.to_thread(backend.runtime_state, context.project_id)
        load = await asyncio.to_thread(
            backend.load_context, {**state, "questionnaire_revision": None}
        )
        if load.get("status") == "missing":
            raise TransitionError("Nộp bảng hỏi trước khi đặt thiết bị", reason="no_questionnaire")
        # Questionnaire được ghim vào IFC kiến trúc gốc.
        if load["model_revision"] != state["architecture_revision"]:
            raise TransitionError(
                "Bảng hỏi tham chiếu revision kiến trúc khác", code="STALE_SOURCE"
            )
        state = {
            **state,
            "questionnaire_revision": load["questionnaire_revision"],
            "playbook_revision": context.playbook_revision,
        }
        result = await backend.run_agent(
            state, load, context.message, feedback=context.feedback, on_event=context.on_event
        )
        return RunOutcome(text=result["text"])


class DevicesApplier:
    """StageApplier cho ``devices``: duyệt + ghi IFC qua writer cũ (idempotent)."""

    def __init__(self, backend: PlacementBackend):
        self.backend = backend

    def apply(self, project_id, stage, revision, reviewer):
        backend = self.backend
        state = {
            **backend.runtime_state(project_id),
            "plan": backend.legacy_pointer(revision),
        }
        result = backend.approve_and_apply(state, reviewer)
        if result["status"] not in {"applied", "already_applied"}:
            raise ValueError("; ".join(result.get("errors", [])) or "IFC application failed")
        return [{"kind": "ifc_layer", "file_id": result["model_version"]}]

    def questionnaire_revision(self, project_id):
        load = self.backend.load_context({"project_id": project_id, "questionnaire_revision": None})
        return load.get("questionnaire_revision") if load.get("status") != "missing" else None
