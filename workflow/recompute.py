"""Tính lại phần "cần cập nhật" và hoàn tác theo đợt (docs/agent-flow.md §4.3, §5.2, M37).

Tính lại chạy đúng runner của từng stage với ``reconcile=True`` trên lớp revision tạm, **ngoài khóa
project** để kỹ sư vẫn sửa được. Lúc lưu, RPC so nguồn với lúc bắt đầu: đã đổi thì bỏ kết quả và tính lại
từ bản mới, tối đa hai lần nữa; vẫn đổi thì để nguyên "cần cập nhật".
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from contracts.changes import DesignChangeSet, UndoOutput
from contracts.common import RevisionRef, SourceRefs, Stage, ValidationReport
from database.errors import VersionConflict
from database.revision_overlay import RevisionOverlay, overlay
from database.revision_rows import revision_to_row
from workflow.change_list import StageCause, entity_names, restore_entities
from workflow.draft_history import payload_diff
from workflow.pipeline import DESIGN_STAGES, UPSTREAM, StageStatus, TransitionError

if TYPE_CHECKING:
    from workflow.orchestrator import Orchestrator

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # lần đầu + hai lần tính lại khi nguồn đổi giữa lượt
_BUSY = (StageStatus.RUNNING, StageStatus.APPLYING)


@dataclass
class StageRuns:
    causes: dict[Stage, StageCause] = field(default_factory=dict)
    failed: Stage | None = None
    error: Exception | None = None


class Recomputer:
    def __init__(self, orchestrator: Orchestrator):
        self.orch = orchestrator

    # --- chạy các stage trên lớp tạm -------------------------------------------------------

    def _targets(self, project_id: str, changed: Stage | None = None) -> list[Stage]:
        """Stage cần tính lại, theo thứ tự xuôi. ``changed``: coi như stage này vừa đổi."""
        states = self.orch._states(project_id)
        found: list[Stage] = []
        for stage in DESIGN_STAGES[1:]:
            if states[stage].draft_version is None or stage not in self.orch.runners:
                continue
            upstream = UPSTREAM[stage]
            if (
                states[stage].status == StageStatus.STALE
                or changed in upstream
                or set(found) & set(upstream)
            ):
                found.append(stage)
        busy = [str(s) for s in found if states[s].status in _BUSY]
        if busy:
            raise TransitionError(
                f"Chưa tính lại được: {busy} đang chạy", reason="stage_busy", stages=busy
            )
        return found

    async def _run(self, project_id: str, stages: list[Stage], playbook: str | None) -> StageRuns:
        """Chạy xuôi; một stage lỗi thì dừng, giữ kết quả các stage trước nó."""
        from workflow.orchestrator import RunContext

        runs = StageRuns()
        for stage in stages:
            context = RunContext(
                project_id, stage, str(uuid.uuid4()), reconcile=True, playbook_revision=playbook
            )
            try:
                outcome = await self.orch.runners[stage].run(context)
            except Exception as error:  # noqa: BLE001 — ghi vào last_error, stage vẫn "cần cập nhật"
                log.warning("recompute stage failed", exc_info=True, extra={"stage": str(stage)})
                runs.failed, runs.error = stage, error
                break
            runs.causes[stage] = StageCause(False, report=outcome.data.get("report") or {})
        return runs

    async def _playbook(self, project_id: str) -> str | None:
        source = self.orch.playbook_source
        return None if source is None else await asyncio.to_thread(source, project_id)

    def _base(self, project_id: str) -> dict[str, Any]:
        record = self.orch.projects.get_state(project_id)
        states = self.orch._states(project_id)
        return {
            "versions": {str(s): states[s].draft_version for s in DESIGN_STAGES},
            "model_revision": record.model_revision,
            "questionnaire_revision": record.questionnaire_revision,
        }

    # --- tính lại ---------------------------------------------------------------------------

    async def recompute(self, project_id: str) -> dict[str, Any]:
        """``status``: ``current`` (không có gì cần cập nhật), ``updated``, ``partial`` (một stage lỗi, các
        stage trước nó đã lưu), ``failed``, ``source_changed`` (nguồn đổi liên tục, giữ "cần cập nhật")."""
        orch = self.orch
        async with orch._lock(project_id):
            await asyncio.to_thread(orch._sync_phase, project_id)
        devices = (await asyncio.to_thread(orch._states, project_id))[Stage.DEVICES]
        if devices.status == StageStatus.STALE:
            raise TransitionError(
                "Đầu vào của thiết bị đã đổi (bảng hỏi, mặt bằng hoặc playbook); hãy chạy lại stage "
                "devices trước",
                reason="devices_outdated",
            )
        for attempt in range(1, MAX_ATTEMPTS + 1):
            base = await asyncio.to_thread(self._base, project_id)
            targets = await asyncio.to_thread(self._targets, project_id)
            if not targets:
                return self._result(project_id, "current")
            playbook = await self._playbook(project_id)
            with overlay(project_id) as layer:
                runs = await self._run(project_id, targets, playbook)
            if not layer.items:
                return await self._failed(project_id, runs)
            try:
                async with orch._lock(project_id):
                    saved = await asyncio.to_thread(
                        lambda layer=layer, runs=runs, base=base: orch.recorder.commit(
                            layer, actor="system", basis="recompute", causes=runs.causes, base=base
                        )
                    )
                    self._after_save(project_id, layer, runs)
            except VersionConflict as conflict:
                log.info(
                    "recompute source changed",
                    extra={"attempt": attempt, "details": conflict.details},
                )
                continue
            status = "updated" if runs.error is None else "partial"
            return self._result(project_id, status, saved, runs)
        async with orch._lock(project_id):
            await asyncio.to_thread(orch._sync_phase, project_id)
        return self._result(project_id, "source_changed")

    def _after_save(self, project_id: str, layer: RevisionOverlay, runs: StageRuns) -> None:
        from workflow.orchestrator import _error_code, _error_message

        error = None
        if runs.error is not None:
            error = {
                "code": _error_code(runs.error),
                "stage": str(runs.failed),
                "message": _error_message(runs.error),
            }
        self.orch._drafts_edited(project_id, layer.stages, last_error=error)

    async def _failed(self, project_id: str, runs: StageRuns) -> dict[str, Any]:
        if runs.error is None:
            return self._result(project_id, "current")
        async with self.orch._lock(project_id):
            await asyncio.to_thread(self._after_save, project_id, RevisionOverlay(project_id), runs)
        return self._result(project_id, "failed", None, runs)

    def _result(
        self,
        project_id: str,
        status: str,
        saved: DesignChangeSet | None = None,
        runs: StageRuns | None = None,
    ) -> dict[str, Any]:
        view = self.orch.state_view(project_id)
        return {
            "status": status,
            "change_set": None if saved is None else saved.model_dump(mode="json"),
            "failed_stage": None if runs is None or runs.failed is None else str(runs.failed),
            "error": view["last_error"] if runs is not None and runs.error is not None else None,
            "state": view,
        }

    # --- hoàn tác ---------------------------------------------------------------------------

    async def undo(self, project_id: str, change_set_id: str) -> UndoOutput:
        """Kỹ sư hoàn tác một đợt sửa (của agent hoặc của mình) bằng version mới.

        Bản nháp chưa đổi từ đợt đó: trả nguyên nội dung cũ. Đã có sửa tiếp: chỉ trả phần tử còn đúng
        giá trị của đợt, phần tử khác giữ và nêu trong ``kept``. Trước khi hoàn tác bộ bản nháp khớp nhau
        thì các stage sau được tính lại trong cùng transaction để bộ vẫn khớp."""
        orch = self.orch
        found = await asyncio.to_thread(orch.changes.get, project_id, change_set_id)
        if found is None:
            raise KeyError(change_set_id)
        self._check_undoable(found)
        async with orch._lock(project_id):
            await asyncio.to_thread(orch._sync_phase, project_id)
            base = await asyncio.to_thread(self._base, project_id)
            consistent = (await asyncio.to_thread(orch.bundle, project_id))["consistent"]
            stages = [s for s in DESIGN_STAGES if s in found.versions]
            states = orch._states(project_id)
            busy = [str(s) for s in stages if states[s].status in _BUSY]
            if busy:
                raise TransitionError(
                    f"Chưa hoàn tác được: {busy} đang chạy", reason="stage_busy", stages=busy
                )
            exact = all(states[s].draft_version == found.versions[s].after for s in stages)
            kept: list[str] = []
            with overlay(project_id) as layer:
                for stage in stages:
                    if exact or states[stage].draft_version == found.versions[stage].after:
                        if exact or self._edited(found, stage):
                            await asyncio.to_thread(self._put_back, layer, found, stage)
                    elif self._edited(found, stage):
                        kept += await asyncio.to_thread(self._merge_back, project_id, found, stage)
                if not layer.items:
                    raise TransitionError(
                        "Không còn gì để hoàn tác: mọi phần tử của đợt này đã được sửa tiếp",
                        reason="nothing_to_undo",
                        kept=kept,
                    )
                causes = {s: StageCause(True) for s in layer.stages}
                runs = StageRuns()
                if consistent:
                    # nội dung cũ về đúng chỗ, stage sau ghim lại version mới và đi lại phần đã đổi
                    targets = self._after(project_id, layer.stages[0])
                    runs = await self._run(project_id, targets, await self._playbook(project_id))
                    if runs.error is not None:
                        raise runs.error
            saved = await asyncio.to_thread(
                lambda: orch.recorder.commit(
                    layer,
                    actor="engineer",
                    basis="own_initiative",
                    causes={**runs.causes, **causes},
                    base=base,
                    undo_of=change_set_id,
                )
            )
            orch._drafts_edited(project_id, layer.stages)
        return UndoOutput(change_set=saved, kept=kept)

    def _after(self, project_id: str, first: Stage) -> list[Stage]:
        return [s for s in self._targets(project_id, first) if s != first]

    @staticmethod
    def _check_undoable(found: DesignChangeSet) -> None:
        if found.undone:
            raise TransitionError("Đợt này đã được hoàn tác", reason="already_undone")
        if found.basis == "recompute":
            raise TransitionError(
                "Đây là kết quả tính lại; hãy hoàn tác lần sửa đã gây ra nó", reason="not_undoable"
            )
        if any(step.before is None for step in found.versions.values()):
            raise TransitionError(
                "Đợt này tạo bản nháp đầu tiên nên không có bản trước để trở về",
                reason="not_undoable",
            )

    @staticmethod
    def _edited(found: DesignChangeSet, stage: Stage) -> bool:
        """Stage được sửa trực tiếp trong đợt (không chỉ tính lại theo)."""
        if len(found.versions) == 1:
            return True
        return any(c.stage == stage and c.cause == "direct" for c in found.changes)

    def _rows(self, project_id: str, found: DesignChangeSet, stage: Stage) -> list[dict[str, Any]]:
        step = found.versions[stage]
        rows = [
            self.orch.revisions.get(project_id, stage, version)
            for version in (step.before, step.after)
            if version is not None
        ]
        if len(rows) != 2 or any(row is None for row in rows):
            raise LookupError(f"Không tìm thấy bản {stage} của đợt thay đổi")
        return [row for row in rows if row is not None]

    def _put_back(self, layer: RevisionOverlay, found: DesignChangeSet, stage: Stage) -> None:
        source, current = self._rows(layer.project_id, found, stage)
        version = int(current["version"])
        row = revision_to_row(
            request_id=f"restore:{found.change_set_id}",
            payload=source["payload"],
            schema_version=int(source["schema_version"]),
            source_refs=SourceRefs.model_validate(source["source_refs"]),
            validation=ValidationReport.model_validate(source["validation"]),
            diff=payload_diff(current["payload"], source["payload"], version),
            created_by="engineer",
            restored_from=RevisionRef(
                stage=stage,
                plan_id=str(source["plan_id"]),
                version=int(source["version"]),
                payload_hash=source["payload_hash"],
            ),
        )
        self.orch.revisions.save(layer.project_id, stage, row, version)

    def _merge_back(self, project_id: str, found: DesignChangeSet, stage: Stage) -> list[str]:
        """Trả từng phần tử qua editor của stage (tính lại số liệu, kiểm tra như một lần sửa)."""
        before, after = self._rows(project_id, found, stage)
        current = self.orch.revisions.latest(project_id, stage)
        assert current is not None
        panels = self.orch.revisions.latest(project_id, Stage.PANELS)
        restore = restore_entities(
            stage,
            before["payload"],
            after["payload"],
            current["payload"],
            entity_names(None if panels is None else panels["payload"]),
        )
        if restore.entities:
            editor: Any = self.orch.editors[stage]
            editor.modify(
                project_id,
                stage,
                str(current["plan_id"]),
                int(current["version"]),
                [],
                "engineer",
                restore.entities,
            )
        return restore.kept

    # --- đồng ý, đi tiếp --------------------------------------------------------------------

    def _unstarted(self, project_id: str, stage: Stage) -> bool:
        """Chưa có bản nháp; panels mới đặt tủ tổng (chưa có mạch) cũng tính là chưa chạy."""
        row = self.orch.revisions.latest(project_id, stage)
        if row is None:
            return True
        return stage == Stage.PANELS and not (row["payload"] or {}).get("circuits")

    async def proceed(self, project_id: str, stage: Stage) -> None:
        """Việc nền sau "Đồng ý, đi tiếp": cập nhật phần cũ rồi chạy stage kế nếu chưa có bản nháp.
        Thiếu đầu vào (chưa đặt tủ tổng...) thì dừng ở đó, không phải lỗi."""
        try:
            if stage in self.orch.runners and await asyncio.to_thread(
                self._unstarted, project_id, stage
            ):
                await self._first_run(project_id, stage)
            else:
                await self.recompute(project_id)
        except TransitionError as error:
            log.info("proceed stopped", extra={"stage": str(stage), "reason": str(error)})
        except Exception:  # noqa: BLE001 — lỗi stage đã nằm trong last_error
            log.warning("proceed failed", exc_info=True, extra={"stage": str(stage)})

    async def _first_run(self, project_id: str, stage: Stage) -> None:
        states = await asyncio.to_thread(self.orch._states, project_id)
        if any(states[s].status == StageStatus.STALE for s in DESIGN_STAGES[1:] if s != stage):
            await self.recompute(project_id)
        await self.orch.run_stage(project_id, stage, f"Đi tiếp: chạy {stage}")
