"""State machine toàn pipeline (docs/architecture.md §3). LLM không bao giờ tự duyệt/áp dụng.

- Một ``asyncio.Lock`` mỗi project; mọi chuyển trạng thái kiểm tra ``workflow.pipeline.check_transition``.
- Nguồn sự thật là ``stage_states`` (Supabase); ``project_state.phase`` = ``derive_phase(...)``
  được ghi lại sau mỗi chuyển trạng thái (optimistic ``state_revision``).
- Chỉ sang ``IN_REVIEW`` khi ``stage_states.draft_version`` tăng (đọc từ DB, không tin text LLM).
- Duyệt một lần ở cuối: RPC ghi ``APPLYING`` trước tác dụng phụ; applier idempotent; gọi lại
  ``finalize`` sau crash cho cùng kết quả.

Runner/applier/editor/exporter là giao diện để Phase 2/3 cắm vào sau.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from config.logging import log_context
from contracts.approval import DesignApproval, FinalizeInput
from contracts.changes import ChangeActor, EditRequest, UndoOutput
from contracts.common import ErrorCode, RevisionRef, SourceRefs, Stage, ValidationReport
from contracts.editing import DraftHistory
from contracts.events import PipelineEvent
from contracts.panels import PlaceMainPanelInput, PlaceMainPanelOutput
from contracts.routing import PlaceRiserInput, PlaceRiserOutput
from database.approval_store import ApprovalStore
from database.change_store import ChangeSetStore
from database.errors import StoreConflict, VersionConflict
from database.event_store import EventStore
from database.project_store import ProjectStore
from database.proposal_store import ProposalStore
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore, StageStateRecord
from database.stage_session_store import StageSession, StageSessionStore
from workflow.changes import ChangeRecorder, touched_by
from workflow.draft_history import draft_history, payload_diff
from workflow.pipeline import (
    DESIGN_STAGES,
    STAGE_ORDER,
    Action,
    StageStatus,
    TransitionError,
    bundle_status,
    check_transition,
    current_stage,
    derive_phase,
    source_status,
)
from workflow.recompute import Recomputer

log = logging.getLogger(__name__)

EventCallback = Callable[[dict[str, Any]], Awaitable[None] | None] | None


@dataclass
class RunContext:
    project_id: str
    stage: Stage
    run_id: str
    message: str = ""
    feedback: str = ""
    reconcile: bool = False
    on_event: EventCallback = None
    playbook_revision: str | None = None  # snapshot playbook ghim khi stage bắt đầu (§14.2.4)
    options: Mapping[str, Any] = field(default_factory=dict)  # lựa chọn của kỹ sư cho lượt chạy


@dataclass
class RunOutcome:
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)


class StageRunner(Protocol):
    async def run(self, context: RunContext) -> RunOutcome: ...


class StageApplier(Protocol):
    def apply(
        self, project_id: str, stage: Stage, revision: dict[str, Any], reviewer: str
    ) -> Sequence[Mapping[str, Any]]:
        """Ghi layer IFC sau duyệt cuối. Phải idempotent; trả file cho
        ``design_finalize_done`` dạng ``{kind, file_id, content_hash?}``."""
        ...


class DraftEditor(Protocol):
    def modify(
        self,
        project_id: str,
        stage: Stage,
        plan_id: str,
        version: int,
        operations: Sequence[Mapping[str, Any]],
        actor: str,
    ) -> dict[str, Any]: ...

    # Tùy chọn: ``form(project_id, entity_id, values, entity_type)`` (§8.3.1) và ``restored(project_id, plan_id,
    # version)`` — sinh lại artifact phụ sau Undo/Redo (§8.3.2).


# (project_id) -> ExportManifest dạng JSON (F029 ``ProjectExporter``); kết quả khác dict bị bỏ qua.
Exporter = Callable[[str], Any]


async def emit(callback: EventCallback, event: dict[str, Any]) -> None:
    if callback:
        result = callback(event)
        if inspect.isawaitable(result):
            await result


def _now() -> str:
    return datetime.now(UTC).isoformat()


# M00: stage chưa có engine báo rõ việc phải làm (409 INVALID_TRANSITION, không phải 500).
NO_RUNNER_MESSAGES: dict[Stage, str] = {
    Stage.ROUTING: "Stage Đi tuyến chưa có engine trong cấu hình server này (engine đi tuyến: M22).",
}


def no_runner_error(stage: Stage) -> TransitionError:
    message = NO_RUNNER_MESSAGES.get(stage, f"Chưa có runner cho stage {stage}")
    return TransitionError(message, reason="no_runner")


class Orchestrator:
    def __init__(
        self,
        projects: ProjectStore,
        revisions: RevisionStore,
        *,
        events: EventStore | None = None,
        proposals: ProposalStore | None = None,
        runners: Mapping[Stage, StageRunner] | None = None,
        appliers: Mapping[Stage, StageApplier] | None = None,
        editors: Mapping[Stage, DraftEditor] | None = None,
        exporter: Exporter | None = None,
        questionnaire_source: Callable[[str], int | None] | None = None,
        playbook_source: Callable[[str], str] | None = None,
        sessions: StageSessionStore | None = None,
    ):
        self.projects, self.revisions = projects, revisions
        self.events, self.proposals = events, proposals
        self.runners = dict(runners or {})
        self.appliers = dict(appliers or {})
        self.editors = dict(editors or {})
        self.exporter = exporter
        self.questionnaire_source = questionnaire_source
        # project_id → playbook_revision (PlaybookRepository.snapshot) khi stage bắt đầu.
        self.playbook_source = playbook_source
        # Phiên stage do host điều khiển (M02, docs/mcp-architecture.md §4); None: không hỗ trợ.
        self.sessions = sessions
        # M37: mọi lần sửa và lượt tính lại lưu cả đợt kèm danh sách thay đổi.
        self.changes = ChangeSetStore(revisions.client)
        self.approvals = ApprovalStore(revisions.client)
        self.recorder = ChangeRecorder(revisions, self.changes, self._redraw)
        self.recomputer = Recomputer(self)
        self.locks: dict[str, asyncio.Lock] = {}
        self.running: dict[str, asyncio.Task[RunOutcome]] = {}
        self._cancel_requested: set[str] = set()
        # Nhận mọi PipelineEvent (JSON) của mọi lượt chạy, kể cả lượt tự kích hoạt (API: WebSocket).
        self.event_sink: EventCallback = None
        self.background: dict[str, asyncio.Task[Any]] = {}

    # --- trạng thái -------------------------------------------------------------

    def _lock(self, project_id: str) -> asyncio.Lock:
        return self.locks.setdefault(project_id, asyncio.Lock())

    def _states(self, project_id: str) -> dict[Stage, StageStateRecord]:
        return self.revisions.stage_states(project_id)

    def _sync_phase(self, project_id: str, **patch: Any) -> None:
        """Cập nhật "cần cập nhật" theo version ghim, rồi ghi ``phase`` suy ra (và patch khác) với
        optimistic concurrency; thử lại khi xung đột."""
        self._refresh_sources(project_id, patch.get("questionnaire_revision"))
        for _ in range(3):
            record = self.projects.get_state(project_id)
            phase = derive_phase(self._states(project_id))
            try:
                self.projects.save_state(
                    project_id, record.state_revision, {"phase": phase, **patch}
                )
                return
            except VersionConflict:
                continue
        raise VersionConflict("project_state thay đổi liên tục; thử lại sau")

    def _refresh_sources(self, project_id: str, questionnaire_revision: int | None = None) -> None:
        """Đặt ``stale`` cho stage còn ghim nguồn cũ, bỏ ``stale`` cho stage đã khớp lại
        (docs/agent-flow.md §3.2). Phiên bị hủy mà đã lưu bản nháp thì stage là "có bản nháp". Suy ra lại ở mỗi lần đổi trạng thái nên không có cờ để quên."""
        states = self._states(project_id)
        versions = {
            stage: state.draft_version
            for stage, state in states.items()
            if stage is not Stage.QUESTIONNAIRE and state.draft_version is not None
        }
        if not versions:
            return
        record = self.projects.get_state(project_id)
        heads = self.revisions.heads(project_id, versions)
        found = source_status(
            states,
            {stage: row["source_refs"] or {} for stage, row in heads.items()},
            model_revision=record.model_revision,
            questionnaire_revision=questionnaire_revision or record.questionnaire_revision,
            playbook_revision=self.revisions.engine_playbook(project_id, heads),
        )
        for stage, reason in found.items():
            state = states[stage]
            current = StageStatus(state.status)
            if reason is not None:
                if current in (StageStatus.RUNNING, StageStatus.APPLYING, StageStatus.FAILED):
                    continue
                target = StageStatus.STALE
            elif current is StageStatus.STALE or (
                current in (StageStatus.APPROVED, StageStatus.NOT_STARTED)
                and state.has_pending_draft
            ):
                # Hồ sơ xuất không có bước duyệt riêng: xuất xong là "đã xuất".
                pending = state.has_pending_draft and stage is not Stage.EXPORT
                target = StageStatus.IN_REVIEW if pending else StageStatus.APPROVED
            else:
                continue
            if target is current and state.stale_reason == reason:
                continue
            try:
                self.revisions.set_stage_status(
                    project_id, stage, target, expected=current, stale_reason=reason
                )
            except VersionConflict:  # tiến trình khác vừa đổi stage; lần đồng bộ sau tính lại
                log.info("stage status changed elsewhere", extra={"stage": str(stage)})

    def state_view(self, project_id: str) -> dict[str, Any]:
        project = self.projects.get_project(project_id)
        record = self.projects.get_state(project_id)
        stages = self._states(project_id)
        latest = self.revisions.latest(project_id, Stage.DEVICES)
        return {
            "project_id": project_id,
            "name": project["name"],
            "phase": record.phase,
            "state_revision": record.state_revision,
            "model_revision": record.model_revision,
            "architecture_file_id": record.architecture_file_id,
            "questionnaire_revision": record.questionnaire_revision,
            "last_error": record.last_error,
            "current_stage": str(current_stage(stages, record.current_stage)),
            "bundle": self.bundle(project_id),
            "approval": self._approval_view(project_id),
            # Bản nháp devices hiện tại (tương thích frontend Phase 1).
            "plan": None
            if latest is None
            else {
                "plan_id": latest["plan_id"],
                "version": latest["version"],
                "review_status": latest["review_status"],
            },
            "stages": [
                {
                    "stage": str(stage),
                    "status": stages[stage].status,
                    "draft_version": stages[stage].draft_version,
                    "approved_version": stages[stage].approved_version,
                    "agreed_version": stages[stage].agreed_version,
                    "stale_reason": stages[stage].stale_reason,
                }
                for stage in STAGE_ORDER
            ],
            # M07: phiên host đang mở (Workbench hiện dải "phiên đang mở" + nút Hủy phiên).
            "sessions": [
                {"stage": str(s.stage), "run_id": s.run_id, "opened_at": s.opened_at}
                for s in sorted(self.open_sessions(project_id), key=lambda s: str(s.stage))
            ],
        }

    def _approval_view(self, project_id: str) -> dict[str, Any] | None:
        """Lượt duyệt gần nhất: ``applying`` là đang ghi dở, bấm duyệt lại để chạy tiếp."""
        latest = self.approvals.latest(project_id)
        return None if latest is None else latest.model_dump(mode="json")

    def bundle(self, project_id: str) -> dict[str, Any]:
        """Bộ bốn bản nháp hiện tại: version, cần cập nhật, số lỗi, lý do chưa duyệt cuối được."""
        states = self._states(project_id)
        record = self.projects.get_state(project_id)
        versions = {s: v for s in DESIGN_STAGES if (v := states[s].draft_version) is not None}
        heads = self.revisions.heads(project_id, versions, validation=True)
        return bundle_status(
            states,
            heads,
            model_revision=record.model_revision,
            questionnaire_revision=record.questionnaire_revision,
            playbook_revision=self.revisions.engine_playbook(project_id, heads),
        )

    async def agree(self, project_id: str, stage: Stage, version: int) -> dict[str, Any]:
        """ "Đồng ý, đi tiếp" (docs/agent-flow.md §2.2): ghi mốc cho bản nháp đang nhìn thấy và chuyển
        phase đang làm. Không khóa gì, không phải duyệt cuối; còn lỗi hay cần cập nhật vẫn đi được."""
        if stage not in DESIGN_STAGES:
            raise TransitionError(f"Stage {stage} không có bước đi tiếp", reason="unknown_stage")
        async with self._lock(project_id):
            states = self._states(project_id)
            check_transition(
                Action.AGREE,
                stage,
                states,
                plan_id=states[stage].draft_plan_id,
                version=version,
            )
            following = DESIGN_STAGES[min(DESIGN_STAGES.index(stage) + 1, len(DESIGN_STAGES) - 1)]
            await asyncio.to_thread(
                lambda: self.revisions.advance(project_id, following, agreed=(stage, version))
            )
            return self.state_view(project_id)

    def _entering(self, project_id: str, stage: Stage, previous: StageStateRecord) -> None:
        """Chạy lần đầu một stage thì đó là phase đang làm, kể cả khi kỹ sư chưa bấm đi tiếp."""
        if previous.draft_version is None and stage in DESIGN_STAGES:
            self.revisions.advance(project_id, stage)

    def change_marker(self, project_id: str) -> list[Any]:
        """Dấu thay đổi gọn của project cho WebSocket Workbench (M07): trạng thái, version mỗi stage
        và phiên đang mở. Đổi khi tiến trình khác (MCP server) lưu draft, mở hoặc đóng phiên."""
        stages = self._states(project_id)
        return [
            [
                [
                    str(stage),
                    str(stages[stage].status),
                    stages[stage].draft_version,
                    stages[stage].approved_version,
                    stages[stage].agreed_version,
                ]
                for stage in STAGE_ORDER
            ],
            sorted([str(s.stage), s.run_id] for s in self.open_sessions(project_id)),
        ]

    async def _event(
        self,
        context: RunContext,
        seq: list[int],
        event: Mapping[str, Any],
        listener: EventCallback = None,
    ) -> None:
        """Lưu ``pipeline_events`` (seq tăng dần trong một run) rồi phát ``PipelineEvent`` (§16.1).

        Payload chỉ là bản tóm tắt (``tool_result`` không mang toàn bộ dữ liệu)."""
        payload = _summary({k: v for k, v in event.items() if k != "type"})
        envelope = PipelineEvent(
            project_id=context.project_id,
            run_id=context.run_id,
            seq=seq[0],
            type=event["type"],
            payload=payload,
            created_at=_now(),
        ).model_dump(mode="json")
        seq[0] += 1
        if self.events is not None:
            try:
                self.events.append(
                    context.project_id, context.run_id, envelope["seq"], event["type"], payload
                )
            except Exception:
                log.warning("pipeline event not persisted", exc_info=True)
        for callback in (listener, self.event_sink):
            try:
                await emit(callback, envelope)
            except Exception:  # noqa: BLE001 — client WebSocket rớt không được làm hỏng lượt chạy
                log.warning("pipeline event not delivered", exc_info=True)

    # --- questionnaire (stage của kỹ sư) ----------------------------------------

    def sync_questionnaire(self, project_id: str, supply_profile_id: str | None = None) -> None:
        """Sau khi nộp bảng hỏi: ``questionnaire`` → ``approved``, ghim revision vào
        ``project_state``; stage sau có bản nháp chuyển ``stale`` khi revision đổi (§9.1)."""
        if self.questionnaire_source is None:
            return
        revision = self.questionnaire_source(project_id)
        if revision is None:
            return
        record = self.projects.get_state(project_id)
        states = self._states(project_id)
        questionnaire = states[Stage.QUESTIONNAIRE]
        if questionnaire.status != StageStatus.APPROVED:
            self.revisions.set_stage_status(
                project_id, Stage.QUESTIONNAIRE, StageStatus.APPROVED, expected=questionnaire.status
            )
        elif record.questionnaire_revision not in (None, revision):
            for stage in STAGE_ORDER[1:]:
                current = states[stage].status
                if current in (StageStatus.APPROVED, StageStatus.IN_REVIEW):
                    self.revisions.set_stage_status(
                        project_id,
                        stage,
                        StageStatus.STALE,
                        expected=current,
                        stale_reason={"changed_stage": "questionnaire", "revision": revision},
                    )
        self._sync_phase(
            project_id, questionnaire_revision=revision, supply_profile_id=supply_profile_id
        )

    # --- run / reconcile / cancel ----------------------------------------------

    async def run_stage(
        self,
        project_id: str,
        stage: Stage,
        message: str = "",
        *,
        feedback: str = "",
        on_event: EventCallback = None,
        reconcile: bool = False,
        run_id: str | None = None,
        options: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """``on_event`` nhận ``PipelineEvent`` (JSON) của lượt này; mọi sự kiện đi qua ``_event`` nên
        được lưu ``pipeline_events`` với seq tăng dần."""
        run_id = run_id or str(uuid.uuid4())
        seq = [0]
        context = RunContext(
            project_id, stage, run_id, message, feedback, reconcile, options=dict(options or {})
        )

        async def forward(event: dict[str, Any]) -> None:
            await self._event(context, seq, event, on_event)

        context.on_event = forward
        with log_context(project_id=project_id, run_id=run_id, stage=str(stage)):
            async with self._lock(project_id):
                states = self._states(project_id)
                action = Action.RECONCILE if reconcile else Action.RUN_STAGE
                check_transition(action, stage, states)
                runner = self.runners.get(stage)
                if runner is None:
                    raise no_runner_error(stage)
                if not reconcile:
                    await asyncio.to_thread(self._preflight, project_id, stage)
                accepted = self._accepted_feedback(project_id, stage)
                context.feedback = proposal_feedback(feedback, accepted)
                if self.playbook_source is not None:
                    # Ghim snapshot playbook trước khi chạy: mọi tool trong lượt đọc cùng revision.
                    context.playbook_revision = await asyncio.to_thread(
                        self.playbook_source, project_id
                    )
                    log.info(
                        "playbook pinned",
                        extra={"playbook_revision": context.playbook_revision},
                    )
                previous = states[stage]
                self.revisions.set_stage_status(
                    project_id, stage, StageStatus.RUNNING, expected=previous.status
                )
                self._entering(project_id, stage, previous)
                self._sync_phase(project_id, last_error=None)
                await forward({"type": "stage_status", "stage": str(stage), "status": "running"})
                started = time.perf_counter()
                task = asyncio.create_task(runner.run(context))
                self.running[project_id] = task
                try:
                    outcome = await task
                except BaseException as error:
                    cancelled = project_id in self._cancel_requested
                    self._finish_run(project_id, stage, previous, error)
                    await forward(
                        {
                            "type": "error",
                            "code": _error_code(error),
                            "message": _error_message(error),
                        }
                    )
                    if cancelled and isinstance(error, asyncio.CancelledError):
                        return {
                            "state": self.state_view(project_id),
                            "text": "",
                            "run_id": run_id,
                            "cancelled": True,
                        }
                    raise
                finally:
                    self.running.pop(project_id, None)
                    self._cancel_requested.discard(project_id)
                status = self._finish_run(project_id, stage, previous, None)
                self._consume_feedback(project_id, stage, previous, accepted, run_id)
                log.info(
                    "stage run finished",
                    extra={"duration_ms": round((time.perf_counter() - started) * 1000)},
                )
                await forward({"type": "done", "stage": str(stage), "status": str(status)})
                view = self.state_view(project_id)
        return {"state": view, "text": outcome.text, "run_id": run_id, "data": outcome.data}

    def start_stage(
        self,
        project_id: str,
        stage: Stage,
        message: str = "",
        *,
        feedback: str = "",
        reconcile: bool = False,
        options: Mapping[str, Any] | None = None,
    ) -> str:
        """Chạy nền (§16.1 ``POST .../run``): kiểm tra chuyển trạng thái ngay (lỗi → 409), trả
        ``run_id``; tiến trình phát qua ``event_sink`` và lưu ``pipeline_events``."""
        states = self._states(project_id)
        check_transition(Action.RECONCILE if reconcile else Action.RUN_STAGE, stage, states)
        if stage not in self.runners:
            raise no_runner_error(stage)
        current = self.background.get(project_id)
        if current is not None and not current.done():
            raise TransitionError("Project đang có lượt chạy khác", reason="busy")
        if not reconcile:
            self._preflight(project_id, stage)
        run_id = str(uuid.uuid4())

        async def runner() -> None:
            try:
                await self.run_stage(
                    project_id,
                    stage,
                    message,
                    feedback=feedback,
                    reconcile=reconcile,
                    run_id=run_id,
                    options=options,
                )
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — lỗi đã ghi last_error + sự kiện error
                log.warning("background stage run failed", exc_info=True)

        self.background[project_id] = asyncio.create_task(runner())
        return run_id

    def _preflight(self, project_id: str, stage: Stage) -> None:
        """Runner có thể từ chối trước khi stage sang ``RUNNING`` (panels: chưa đặt tủ tổng)."""
        check = getattr(self.runners.get(stage), "preflight", None)
        if check is not None:
            check(project_id)

    def _finish_run(
        self,
        project_id: str,
        stage: Stage,
        previous: StageStateRecord,
        error: BaseException | None,
    ) -> StageStatus:
        current = self.revisions.stage_state(project_id, stage)
        saved = (current.draft_version or 0) > (previous.draft_version or 0)
        status = StageStatus.IN_REVIEW if saved else StageStatus(previous.status)
        if saved:
            self.revisions.set_stage_status(
                project_id, stage, status, expected=StageStatus.RUNNING, stale_reason=None
            )
        else:
            self.revisions.set_stage_status(project_id, stage, status, expected=StageStatus.RUNNING)
        last_error: dict[str, Any] | None = None
        if error is not None:
            last_error = {
                "code": _error_code(error),
                "stage": str(stage),
                "message": _error_message(error),
            }
            if not isinstance(error, asyncio.CancelledError):
                log.error(
                    "stage run failed", exc_info=error, extra={"error_code": last_error["code"]}
                )
        elif not saved:
            last_error = {"code": "NO_DRAFT_SAVED", "stage": str(stage)}
        self._sync_phase(project_id, last_error=last_error)
        # Nguồn có thể đã đổi trong lúc chạy: bản vừa lưu có khi đã "cần cập nhật".
        return StageStatus(self.revisions.stage_state(project_id, stage).status)

    async def cancel(self, project_id: str, stage: Stage) -> dict[str, Any]:
        """Huỷ lượt chạy: draft đã lưu vẫn giữ; stage về ``IN_REVIEW`` nếu có draft mới.

        Stage có phiên do host mở (M02): đóng phiên, stage về trạng thái trước khi mở (nút Hủy của
        Workbench là "Hủy phiên", docs/mcp-architecture.md §4)."""
        check_transition(Action.CANCEL, stage, self._states(project_id))
        if self.sessions is not None:
            session = await asyncio.to_thread(self.sessions.current, project_id, stage)
            if session is not None:
                view: dict[str, Any] = (await self.cancel_session(project_id, stage))["state"]
                return view
        task = self.running.get(project_id)
        if task is not None and not task.done():
            self._cancel_requested.add(project_id)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return self.state_view(project_id)

    def recover(self, project_id: str) -> list[Stage]:
        """Sau khi khởi động lại: stage kẹt ``RUNNING`` về trạng thái hợp lệ với
        ``last_error = INTERRUPTED`` (RELIABILITY §6.2). ``APPLYING`` giữ nguyên để bấm
        duyệt cuối lại (idempotent, §6.3). Stage có phiên host đang mở (M02) giữ ``RUNNING``: host
        gọi lại ``stage_start`` để làm tiếp, hoặc kỹ sư bấm Hủy ở Workbench."""
        if project_id in self.running:
            return []
        hosted: set[Stage] = set()
        if self.sessions is not None:
            hosted = {s.stage for s in self.sessions.open_sessions(project_id)}
        recovered: list[Stage] = []
        for stage, state in self._states(project_id).items():
            if state.status != StageStatus.RUNNING or stage in hosted:
                continue
            if state.has_pending_draft:
                status = StageStatus.IN_REVIEW
            elif state.stale_reason is not None:
                status = StageStatus.STALE
            elif state.approved_version is not None:
                status = StageStatus.APPROVED
            else:
                status = StageStatus.NOT_STARTED
            self.revisions.set_stage_status(project_id, stage, status, expected=StageStatus.RUNNING)
            recovered.append(stage)
        if recovered:
            self._sync_phase(
                project_id, last_error={"code": "INTERRUPTED", "stage": str(recovered[0])}
            )
        return recovered

    # --- phiên stage do host điều khiển (M02, docs/mcp-architecture.md §4) ---------------

    def _require_sessions(self) -> StageSessionStore:
        if self.sessions is None:
            raise TransitionError("Server chưa bật phiên stage", reason="no_sessions")
        return self.sessions

    def open_sessions(self, project_id: str) -> list[StageSession]:
        return [] if self.sessions is None else self.sessions.open_sessions(project_id)

    async def open_session(
        self, project_id: str, stage: Stage, *, reconcile: bool = False
    ) -> dict[str, Any]:
        """``stage_start``: kiểm transition → ghim playbook → mở phiên (stage ``RUNNING``, chụp trạng
        thái và ``draft_version`` trước khi chạy) → chạy engine của stage. Stage giữ ``RUNNING`` cho
        tới ``submit_session``/``cancel_session``.

        Đã có phiên mở cho stage này: trả lại phiên đó (``created=False``), không chạy engine lại.
        Engine lỗi: đóng phiên như ``_finish_run`` (có draft mới → ``IN_REVIEW``, không → trạng thái
        trước), ghi ``last_error`` rồi ném lỗi."""
        sessions = self._require_sessions()
        run_id = str(uuid.uuid4())
        seq = [0]
        context = RunContext(project_id, stage, run_id, reconcile=reconcile)

        async def forward(event: dict[str, Any]) -> None:
            await self._event(context, seq, event)

        context.on_event = forward
        with log_context(project_id=project_id, run_id=run_id, stage=str(stage)):
            async with self._lock(project_id):
                existing = await asyncio.to_thread(sessions.current, project_id, stage)
                if existing is not None:
                    return {"session": existing, "created": False, "text": "", "data": {}}
                states = self._states(project_id)
                check_transition(Action.RECONCILE if reconcile else Action.RUN_STAGE, stage, states)
                runner = self.runners.get(stage)
                if runner is None:
                    raise no_runner_error(stage)
                if not reconcile:
                    await asyncio.to_thread(self._preflight, project_id, stage)
                accepted = self._accepted_feedback(project_id, stage)
                context.feedback = proposal_feedback("", accepted)
                if self.playbook_source is not None:
                    context.playbook_revision = await asyncio.to_thread(
                        self.playbook_source, project_id
                    )
                previous = states[stage]
                opened = await asyncio.to_thread(
                    lambda: sessions.open(
                        project_id,
                        stage,
                        run_id=run_id,
                        playbook_revision=context.playbook_revision,
                        reconcile=reconcile,
                        feedback=context.feedback,
                        expected_status=previous.status,
                    )
                )
                if not opened.created:  # tiến trình khác vừa mở phiên
                    return {"session": opened.session, "created": False, "text": "", "data": {}}
                self._entering(project_id, stage, previous)
                self._sync_phase(project_id, last_error=None)
                await forward({"type": "stage_status", "stage": str(stage), "status": "running"})
                started = time.perf_counter()
                try:
                    outcome = await runner.run(context)
                except BaseException as error:
                    self._close_failed(opened.session, stage, error)
                    await forward(
                        {
                            "type": "error",
                            "code": _error_code(error),
                            "message": _error_message(error),
                        }
                    )
                    raise
                self._consume_feedback(project_id, stage, previous, accepted, run_id)
                log.info(
                    "stage session opened",
                    extra={"duration_ms": round((time.perf_counter() - started) * 1000)},
                )
        return {
            "session": opened.session,
            "created": True,
            "text": outcome.text,
            "data": outcome.data,
        }

    def _close_failed(self, session: StageSession, stage: Stage, error: BaseException) -> None:
        last_error = {
            "code": _error_code(error),
            "stage": str(stage),
            "message": _error_message(error),
        }
        if not isinstance(error, asyncio.CancelledError):
            log.error(
                "stage session run failed", exc_info=error, extra={"error_code": last_error["code"]}
            )
        try:
            self._require_sessions().close(session.session_id, "submit")
        except StoreConflict:  # Workbench đã hủy phiên trong lúc engine chạy
            log.warning("stage session already closed", exc_info=True)
        self._sync_phase(session.project_id, last_error=last_error)

    async def _close_session(
        self, project_id: str, stage: Stage, action: Literal["submit", "cancel"]
    ) -> dict[str, Any]:
        sessions = self._require_sessions()
        async with self._lock(project_id):
            session = await asyncio.to_thread(sessions.current, project_id, stage)
            if session is None:
                raise TransitionError(
                    f"Không có phiên mở cho stage {stage}. Gọi stage_start trước",
                    reason="no_open_session",
                    stage=str(stage),
                )
            closed = await asyncio.to_thread(sessions.close, session.session_id, action)
            last_error: dict[str, Any] | None = None
            if action == "submit" and not closed.saved:
                last_error = {"code": "NO_DRAFT_SAVED", "stage": str(stage)}
            self._sync_phase(project_id, last_error=last_error)
            status = str(self.revisions.stage_state(project_id, stage).status)
            # Sự kiện tiếp nối lượt engine cùng run_id (có thể do tiến trình khác ghi).
            seq = [0]
            if self.events is not None:
                rows = await asyncio.to_thread(self.events.events, project_id, session.run_id)
                seq = [max((int(row["seq"]) for row in rows), default=-1) + 1]
            await self._event(
                RunContext(project_id, stage, session.run_id),
                seq,
                {"type": "done", "stage": str(stage), "status": status},
            )
            return {
                "session": closed.session,
                "status": status,
                "saved": closed.saved,
                "state": self.state_view(project_id),
            }

    async def submit_session(self, project_id: str, stage: Stage) -> dict[str, Any]:
        """``stage_submit``: có draft mới hơn lúc mở phiên → ``IN_REVIEW``; không có → trạng thái
        trước và ``last_error = NO_DRAFT_SAVED``. Đóng phiên."""
        return await self._close_session(project_id, stage, "submit")

    async def cancel_session(self, project_id: str, stage: Stage) -> dict[str, Any]:
        """``stage_cancel`` (và nút Hủy của Workbench): draft đã lưu vẫn giữ (stage là "có
        bản nháp"); chưa lưu gì thì về trạng thái trước khi mở phiên. Đóng phiên."""
        return await self._close_session(project_id, stage, "cancel")

    # --- draft / approve / reopen ---------------------------------------------

    async def modify_draft(
        self,
        project_id: str,
        stage: Stage,
        plan_id: str,
        version: int,
        operations: Sequence[Mapping[str, Any]],
        *,
        actor: ChangeActor = "engineer",
        request: EditRequest | None = None,
    ) -> dict[str, Any]:
        async with self._lock(project_id):
            check_transition(
                Action.MODIFY_DRAFT,
                stage,
                self._states(project_id),
                plan_id=plan_id,
                version=version,
            )
            editor = self.editors.get(stage)
            if editor is None:
                raise TransitionError(f"Chưa có editor cho stage {stage}", reason="no_editor")
            result = await asyncio.to_thread(
                self.edit_now, project_id, stage, plan_id, version, operations, actor, request
            )
            self._drafts_edited(project_id, [stage])
            return result

    def edit_now(
        self,
        project_id: str,
        stage: Stage,
        plan_id: str,
        version: int,
        operations: Sequence[Mapping[str, Any]],
        actor: ChangeActor,
        request: EditRequest | None = None,
    ) -> dict[str, Any]:
        """Sửa và lưu kèm danh sách thay đổi, không kiểm trạng thái stage. Dùng thẳng khi agent sửa
        trong phiên của chính nó (stage đang ``running``)."""
        self.check_agent_scope(project_id, stage, actor, request)
        editor = self.editors[stage]
        return self.recorder.edit(
            project_id,
            stage,
            lambda: editor.modify(project_id, stage, plan_id, version, operations, actor),
            actor=actor,
            touched=touched_by(operations),
            request=request,
        )

    def check_agent_scope(
        self, project_id: str, stage: Stage, actor: ChangeActor, request: EditRequest | None
    ) -> None:
        """AI tự ý chỉ sửa giai đoạn đang làm (§5.3); giai đoạn trước cần kỹ sư yêu cầu hoặc đề xuất."""
        if actor != "agent" or (request or EditRequest()).basis != "own_initiative":
            return
        stored = self.projects.get_state(project_id).current_stage
        current = current_stage(self._states(project_id), stored)
        if current in DESIGN_STAGES and DESIGN_STAGES.index(stage) < DESIGN_STAGES.index(current):
            raise TransitionError(
                f"Đang làm giai đoạn {current}; không tự ý sửa giai đoạn trước ({stage})",
                code=ErrorCode.PROPOSAL_REQUIRED,
                reason="earlier_stage",
                current_stage=str(current),
            )

    def place_riser_now(
        self,
        project_id: str,
        request: PlaceRiserInput,
        actor: ChangeActor,
        edit: EditRequest | None = None,
    ) -> Any:
        if not request.dry_run:
            self.check_agent_scope(project_id, Stage.ROUTING, actor, edit)
        editor: Any = self.editors[Stage.ROUTING]
        return self.recorder.edit(
            project_id,
            Stage.ROUTING,
            lambda: editor.place_riser(project_id, request, actor),
            actor=actor,
            touched={},  # chỉ trục là đặt tay; tuyến qua trục là tính lại theo
            request=edit,
        )

    def _drafts_edited(self, project_id: str, stages: Sequence[Stage], **patch: Any) -> None:
        """Bản nháp có version mới: stage đã duyệt hoặc lỗi trở lại "có bản nháp"; stage ghim nguồn cũ
        và các stage sau thành ``stale``, stage đã khớp lại thì hết (``_refresh_sources``)."""
        states = self._states(project_id)
        for stage in stages:
            state = states[stage]
            if (
                state.status in (StageStatus.APPROVED, StageStatus.FAILED)
                and state.has_pending_draft
            ):
                self.revisions.set_stage_status(
                    project_id, stage, StageStatus.IN_REVIEW, expected=state.status
                )
        self._sync_phase(project_id, **patch)

    def _redraw(self, project_id: str, stage: Stage, plan_id: str, version: int) -> None:
        """SLD gắn theo version: vẽ lại sau khi version đã nằm trong DB. Lỗi không làm mất revision (§8.4)."""
        restored = getattr(self.editors.get(stage), "restored", None)
        if restored is None:
            return
        try:
            restored(project_id, plan_id, version)
        except Exception:  # noqa: BLE001
            log.exception("artifact after save failed", extra={"stage": str(stage)})

    # --- tính lại, hoàn tác theo đợt (M37) ---------------------------------------------------

    async def recompute(self, project_id: str) -> dict[str, Any]:
        return await self.recomputer.recompute(project_id)

    async def undo_changes(self, project_id: str, change_set_id: str) -> UndoOutput:
        return await self.recomputer.undo(project_id, change_set_id)

    def start_proceed(self, project_id: str, stage: Stage) -> bool:
        """Việc nền sau ``agree``. Đang có lượt chạy khác thì thôi."""
        current = self.background.get(project_id)
        if current is not None and not current.done():
            return False
        self.background[project_id] = asyncio.create_task(
            self.recomputer.proceed(project_id, stage)
        )
        return True

    async def place_main_panel(
        self,
        project_id: str,
        request: PlaceMainPanelInput,
        *,
        actor: ChangeActor = "engineer",
        edit: EditRequest | None = None,
    ) -> PlaceMainPanelOutput:
        """M20, M25: kỹ sư hoặc host AI đặt hoặc dời tủ tổng. ``dry_run`` chỉ kiểm tra. Bản còn ghim
        thiết bị cũ vẫn là ``STALE`` để không duyệt được."""
        stage = Stage.PANELS
        place = getattr(self.editors.get(stage), "place_main_panel", None)
        if place is None:
            raise TransitionError("Chưa có editor đặt tủ tổng", reason="no_editor")
        async with self._lock(project_id):
            states = self._states(project_id)
            check_transition(Action.PLACE_MAIN_PANEL, stage, states)
            result: PlaceMainPanelOutput = await asyncio.to_thread(
                lambda: self.recorder.edit(
                    project_id,
                    stage,
                    lambda: place(project_id, request, actor),
                    actor=actor,
                    request=edit,
                )
            )
            if result.saved:
                current = states[stage].status
                if current not in (StageStatus.STALE, StageStatus.IN_REVIEW):
                    self.revisions.set_stage_status(
                        project_id, stage, StageStatus.IN_REVIEW, expected=current
                    )
                self._sync_phase(project_id, last_error=None)
            return result

    async def place_riser(
        self,
        project_id: str,
        request: PlaceRiserInput,
        *,
        actor: ChangeActor = "engineer",
        edit: EditRequest | None = None,
    ) -> PlaceRiserOutput:
        """M24, M25: kỹ sư hoặc host AI đặt trục đứng trên bản nháp routing hiện tại."""
        stage = Stage.ROUTING
        place = getattr(self.editors.get(stage), "place_riser", None)
        if place is None:
            raise TransitionError("Chưa có editor đặt trục đứng", reason="no_editor")
        async with self._lock(project_id):
            latest = self.revisions.latest(project_id, stage)
            if latest is None:
                raise KeyError(f"{stage}: chưa có draft")
            check_transition(
                Action.MODIFY_DRAFT,
                stage,
                self._states(project_id),
                plan_id=str(latest["plan_id"]),
                version=request.expected_version,
            )
            result: PlaceRiserOutput = await asyncio.to_thread(
                self.place_riser_now, project_id, request, actor, edit
            )
            if result.saved:
                self._drafts_edited(project_id, [stage])
            return result

    def edit_form(
        self,
        project_id: str,
        stage: Stage,
        entity_id: str | None,
        values: dict[str, Any],
        entity_type: str | None = None,
    ) -> dict[str, Any]:
        """Form thêm/sửa phần tử của draft (§8.3.1); stage chưa có form → ``TransitionError``."""
        form = getattr(self.editors.get(stage), "form", None)
        if form is None:
            raise TransitionError(f"Stage {stage} chưa có form sửa", reason="no_form")
        return form(project_id, entity_id, values, entity_type)

    def device_shapes(self, project_id: str) -> dict[str, Any]:
        """Hình 3D của thiết bị trong draft (§6.5); không có editor hỗ trợ → rỗng."""
        shapes = getattr(self.editors.get(Stage.DEVICES), "shapes", None)
        return shapes(project_id) if shapes else {"version": None, "shapes": {}, "items": {}}

    def draft_history(self, project_id: str, stage: Stage) -> DraftHistory:
        return draft_history(self.revisions.edit_log(project_id, stage))

    async def restore_draft(
        self,
        project_id: str,
        stage: Stage,
        expected_version: int,
        direction: Literal["undo", "redo"],
    ) -> dict[str, Any]:
        """Undo/Redo lần kỹ sư sửa gần nhất (§8.3.2): lưu version mới mang payload của version nguồn."""
        async with self._lock(project_id):
            latest = self.revisions.latest(project_id, stage)
            if latest is None:
                raise KeyError(f"{stage}: chưa có draft")
            check_transition(
                Action.MODIFY_DRAFT,
                stage,
                self._states(project_id),
                plan_id=str(latest["plan_id"]),
                version=expected_version,
            )
            history = self.draft_history(project_id, stage)
            source_version = history.undo_version if direction == "undo" else history.redo_version
            if source_version is None:
                raise TransitionError(
                    "Không còn thao tác nào để hoàn tác"
                    if direction == "undo"
                    else "Không còn thao tác nào để làm lại",
                    reason=f"nothing_to_{direction}",
                )
            source = self.revisions.get(project_id, stage, source_version)
            if source is None:
                raise KeyError(f"{stage} v{source_version}")
            row = revision_to_row(
                request_id=f"{direction}:{expected_version}:{source_version}",
                payload=source["payload"],
                schema_version=int(source["schema_version"]),
                source_refs=SourceRefs.model_validate(source["source_refs"]),
                validation=ValidationReport.model_validate(source["validation"]),
                diff=payload_diff(latest["payload"], source["payload"], expected_version),
                created_by="engineer",
                restored_from=RevisionRef(
                    stage=stage,
                    plan_id=str(source["plan_id"]),
                    version=source_version,
                    payload_hash=source["payload_hash"],
                ),
            )
            saved = (
                await asyncio.to_thread(
                    lambda: self.recorder.edit(
                        project_id,
                        stage,
                        lambda: self.revisions.save(project_id, stage, row, expected_version),
                        actor="engineer",
                    )
                )
            )["row"]
            self._drafts_edited(project_id, [stage])
            version = int(saved["version"])
            log.info(
                "draft restored",
                extra={"project_id": project_id, "stage": str(stage), "version": version},
            )
            return {
                "plan_id": str(saved["plan_id"]),
                "version": version,
                "restored_from": source_version,
                "validation": row["validation"],
                "diff": row["diff"],
                "history": self.draft_history(project_id, stage).model_dump(mode="json"),
            }

    async def finalize(
        self, project_id: str, request: FinalizeInput, reviewer: str
    ) -> dict[str, Any]:
        """Duyệt cuối (docs/agent-flow.md §3.4): chốt bộ bốn version rồi ghi IFC. Chỉ API của Workbench gọi.

        Tiến trình chết hay mất mạng giữa lúc ghi: bốn stage giữ ``applying``, bấm lại thì chạy tiếp
        và cho cùng kết quả. Lỗi chắc chắn lặp lại (tủ thiếu vị trí, IFC không hợp lệ): đóng lượt
        duyệt để kỹ sư sửa tiếp; bộ đã duyệt trước đó giữ nguyên."""
        with log_context(project_id=project_id, run_id=str(request.request_id)):
            async with self._lock(project_id):
                self._require_acknowledged(project_id, request)
                approval = self.approvals.finalize(
                    project_id,
                    request.bundle,
                    reviewer=reviewer,
                    request_id=str(request.request_id),
                    acknowledged=[str(code) for code in request.acknowledged],
                )
                self._sync_phase(project_id)
                if approval.status == "applying":
                    await self._apply_bundle(project_id, approval)
                self._sync_phase(project_id, last_error=None)
                return self.state_view(project_id)

    def _require_acknowledged(self, project_id: str, request: FinalizeInput) -> None:
        """Cảnh báo trục chưa xác nhận và số liệu playbook chưa duyệt: kỹ sư phải tick mới duyệt được.
        Bộ chưa đủ điều kiện hoặc đang ghi dở thì để RPC trả đúng lý do."""
        bundle = self.bundle(project_id)
        if not bundle["can_finalize"]:
            return
        codes = {code for item in bundle["stages"] for code in item["confirm"]}
        missing = sorted(codes - {str(code) for code in request.acknowledged})
        if missing:
            raise TransitionError(
                f"Cần xác nhận đã đọc các cảnh báo: {', '.join(missing)}",
                reason="warnings_not_acknowledged",
                codes=missing,
            )

    async def _apply_bundle(self, project_id: str, approval: DesignApproval) -> None:
        """Ghi IFC theo thứ tự xuôi: layer của sizing gộp trên layer devices."""
        started = time.perf_counter()
        stage = Stage.DEVICES
        try:
            files: dict[Stage, Sequence[Mapping[str, Any]]] = {}
            for stage in DESIGN_STAGES:
                applier = self.appliers.get(stage)
                if applier is None:
                    continue
                row = self.revisions.get(project_id, stage, approval.bundle[stage].version)
                if row is None:
                    raise KeyError(f"{stage} v{approval.bundle[stage].version}")
                files[stage] = await asyncio.to_thread(
                    applier.apply, project_id, stage, row, approval.reviewer
                )
            self.approvals.done(project_id, approval.approval_id, files=files)
        except Exception as error:
            failure = {
                "code": _error_code(error),
                "stage": str(stage),
                "message": _error_message(error),
            }
            log.error("finalize failed", exc_info=True, extra={"error_code": failure["code"]})
            if isinstance(error, _PERMANENT_ERRORS):
                self.approvals.done(project_id, approval.approval_id, error=failure)
            self._sync_phase(project_id, last_error=failure)
            raise
        log.info(
            "design finalized",
            extra={"duration_ms": round((time.perf_counter() - started) * 1000)},
        )

    async def reconcile(self, project_id: str, stage: Stage, **kwargs: Any) -> dict[str, Any]:
        """Đối soát stage ``STALE`` (§5.4): runner chạy với ``RunContext.reconcile=True``
        (panels: ``PanelsRunner.reconcile`` → ``engines/reconcile/merge.py``)."""
        return await self.run_stage(project_id, stage, reconcile=True, **kwargs)

    # --- change proposals (§5.5) -------------------------------------------------

    def _accepted_feedback(self, project_id: str, stage: Stage) -> list[dict[str, Any]]:
        if self.proposals is None:
            return []
        return self.proposals.pending_feedback(project_id, stage)

    def _consume_feedback(
        self,
        project_id: str,
        stage: Stage,
        previous: StageStateRecord,
        accepted: Sequence[Mapping[str, Any]],
        run_id: str,
    ) -> None:
        """Feedback của proposal chỉ coi là đã dùng khi lượt chạy lưu được draft mới."""
        if not accepted or self.proposals is None:
            return
        current = self.revisions.stage_state(project_id, stage)
        if (current.draft_version or 0) <= (previous.draft_version or 0):
            return
        self.proposals.mark_consumed(project_id, [str(p["id"]) for p in accepted], run_id, _now())

    async def accept_proposal(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        """§3.4 ``accept_proposal(P)``: P ``pending`` → ``accepted``; không đổi bản nháp nào.

        ``P.suggested_actions`` thành feedback cho lượt ``run_stage(P.target_stage)`` kế tiếp
        (``proposal_feedback``), đánh dấu đã dùng khi lượt đó lưu được draft.
        """
        if self.proposals is None:
            raise TransitionError("Chưa cấu hình ProposalStore", reason="no_proposal_store")
        async with self._lock(project_id):
            proposal = self.proposals.get(project_id, proposal_id)
            target = Stage(proposal["target_stage"])
            check_transition(
                Action.ACCEPT_PROPOSAL,
                target,
                self._states(project_id),
                proposal_status=proposal["status"],
            )
            self.proposals.decide(project_id, proposal_id, "accepted", _now())
            log.info(
                "proposal accepted",
                extra={"project_id": project_id, "proposal_id": proposal_id, "stage": str(target)},
            )
            return self.state_view(project_id)

    async def reject_proposal(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        """Kỹ sư từ chối proposal ``pending``; không đổi ``stage_states``."""
        if self.proposals is None:
            raise TransitionError("Chưa cấu hình ProposalStore", reason="no_proposal_store")
        async with self._lock(project_id):
            proposal = self.proposals.get(project_id, proposal_id)
            if proposal["status"] != "pending":
                raise TransitionError(
                    "Chỉ từ chối được proposal đang chờ",
                    reason="proposal_not_pending",
                    status=proposal["status"],
                )
            return self.proposals.decide(project_id, proposal_id, "rejected", _now())

    async def export(self, project_id: str) -> dict[str, Any]:
        """``export`` → RUNNING → APPROVED từ bộ đã duyệt gần nhất, không từ bản nháp; exporter (``export_build``)
        lỗi → FAILED + ``last_error``. Trả state view kèm ``export`` (manifest) nếu exporter trả dict."""
        async with self._lock(project_id):
            states = self._states(project_id)
            check_transition(Action.EXPORT, Stage.EXPORT, states)
            if self.approvals.latest(project_id, "applied") is None:
                raise TransitionError("Duyệt cuối trước khi xuất hồ sơ", reason="not_finalized")
            if self.exporter is None:
                raise TransitionError("Chưa cấu hình exporter", reason="no_exporter")
            self.revisions.set_stage_status(
                project_id, Stage.EXPORT, StageStatus.RUNNING, expected=states[Stage.EXPORT].status
            )
            self._sync_phase(project_id, last_error=None)
            try:
                result = await asyncio.to_thread(self.exporter, project_id)
            except Exception as error:
                self.revisions.set_stage_status(
                    project_id, Stage.EXPORT, StageStatus.FAILED, expected=StageStatus.RUNNING
                )
                self._sync_phase(
                    project_id, last_error={"code": _error_code(error), "stage": "export"}
                )
                raise
            self.revisions.set_stage_status(
                project_id, Stage.EXPORT, StageStatus.APPROVED, expected=StageStatus.RUNNING
            )
            self._sync_phase(project_id)
            view = self.state_view(project_id)
            if isinstance(result, Mapping):
                view = {**view, "export": dict(result)}
            return view


def proposal_feedback(feedback: str, accepted: Sequence[Mapping[str, Any]]) -> str:
    """Ghép feedback của kỹ sư với ``suggested_actions`` của proposal đã chấp nhận (§3.4)."""
    parts = [feedback] if feedback else []
    for proposal in accepted:
        actions = "\n".join(f"- {action}" for action in proposal.get("suggested_actions") or [])
        parts.append(
            f"Đề xuất {proposal['id']} (từ stage {proposal['source_stage']}) đã được kỹ sư chấp "
            f"nhận. Lý do: {proposal['reason']}\nHành động cần làm:\n{actions}"
        )
    return "\n\n".join(parts)


# Chạy lại vẫn lỗi như cũ: đóng lượt duyệt thay vì khóa bốn stage ở ``applying``.
_PERMANENT_ERRORS = (StoreConflict, ValueError, LookupError, TypeError)


def _error_code(error: BaseException) -> str:
    if isinstance(error, asyncio.CancelledError):
        return "INTERRUPTED"
    code = getattr(error, "code", None)
    if isinstance(code, str) and code:
        return code
    return ErrorCode.TOOL_FAILED.value if isinstance(error, Exception) else type(error).__name__


def _error_message(error: BaseException) -> str:
    """Thông điệp cho kỹ sư: lỗi có mã (miền) giữ nguyên văn; lỗi khác chỉ lộ tên lớp."""
    if isinstance(error, asyncio.CancelledError):
        return "Lượt chạy bị hủy"
    if isinstance(getattr(error, "code", None), str):
        return str(error)[:2000]
    return f"{type(error).__name__} (xem log backend)"


def _summary(payload: dict[str, Any]) -> dict[str, Any]:
    """Không lưu toàn bộ dữ liệu tool vào pipeline_events (§16.1): chỉ tóm tắt."""
    result = payload.get("result")
    if hasattr(result, "model_dump"):
        result = result.model_dump(mode="json")
    if isinstance(result, dict):
        payload = {
            **payload,
            "result": {"status": result.get("status"), "issues": len(result.get("issues", []))},
        }
    return payload
