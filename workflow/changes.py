"""Ghi cả đợt sửa trong một transaction kèm danh sách thay đổi (docs/agent-flow.md §3.3, §5.2).

Mọi lần sửa bản nháp (kỹ sư, agent) và lượt tính lại đi qua đây: engine/editor ghi vào lớp revision tạm
(``database/revision_overlay.py``), rồi ``design_save_batch`` lưu revision và danh sách cùng lúc.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar

from contracts.changes import ChangeActor, ChangeBasis, DesignChange, DesignChangeSet, VersionStep
from contracts.common import Stage
from database.change_store import ChangeSetStore
from database.revision_overlay import RevisionOverlay, overlay
from database.revision_store import RevisionStore
from workflow.change_list import StageCause, entity_names, stage_changes

log = logging.getLogger(__name__)

T = TypeVar("T")


def touched_by(operations: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """entity_id bị sửa trực tiếp → lý do ghi trong thao tác."""
    return {str(op.get("entity_id") or ""): str(op.get("reason") or "") for op in operations}


class ChangeRecorder:
    def __init__(
        self,
        revisions: RevisionStore,
        store: ChangeSetStore,
        redraw: Callable[[str, Stage, str, int], None] | None = None,
    ):
        self.revisions, self.store = revisions, store
        self._redraw = redraw  # sinh lại SLD cho version vừa lưu

    def edit(
        self,
        project_id: str,
        stage: Stage,
        write: Callable[[], T],
        *,
        actor: ChangeActor,
        touched: Mapping[str, str] | None = None,
    ) -> T:
        """Chạy ``write`` trên lớp tạm rồi lưu. ``write`` không lưu gì (chỉ kiểm tra) thì không ghi."""
        with overlay(project_id) as layer:
            result = write()
        if layer.items:
            self.commit(
                layer,
                actor=actor,
                basis="own_initiative",
                causes={stage: StageCause(True, touched)},
            )
        return result

    def describe(
        self, layer: RevisionOverlay, causes: Mapping[Stage, StageCause]
    ) -> tuple[dict[Stage, VersionStep], list[DesignChange]]:
        project_id = layer.project_id
        versions: dict[Stage, VersionStep] = {}
        rows: dict[Stage, tuple[dict[str, Any] | None, dict[str, Any]]] = {}
        for stage in layer.stages:
            base = layer.base_version(stage)
            before = None if base is None else self.revisions.get(project_id, stage, base)
            after = layer.latest(stage)
            assert after is not None
            rows[stage] = (before, after)
            versions[stage] = VersionStep(before=base, after=int(after["version"]))
        names: dict[str, str] = {}
        for row in self._panel_rows(project_id, rows):
            names |= entity_names(row["payload"])
        changes: list[DesignChange] = []
        for stage, (before, after) in rows.items():
            changes += stage_changes(
                stage,
                None if before is None else before["payload"],
                after["payload"],
                causes.get(stage, StageCause(False)),
                names,
            )
        return versions, changes

    def _panel_rows(
        self,
        project_id: str,
        rows: Mapping[Stage, tuple[dict[str, Any] | None, dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        """Bản tủ để lấy tên mạch, feeder: trước rồi tới sau (tên mới thắng)."""
        if Stage.PANELS in rows:
            return [r for r in rows[Stage.PANELS] if r is not None]
        if not {Stage.ROUTING, Stage.SIZING} & set(rows):
            return []
        latest = self.revisions.latest(project_id, Stage.PANELS)
        return [] if latest is None else [latest]

    def commit(
        self,
        layer: RevisionOverlay,
        *,
        actor: ChangeActor,
        basis: ChangeBasis,
        causes: Mapping[Stage, StageCause],
        base: Mapping[str, Any] | None = None,
        request_message_id: str | None = None,
        undo_of: str | None = None,
    ) -> DesignChangeSet:
        """Lưu cả đợt. Nguồn hoặc bản nháp đã đổi → ``VersionConflict``, không lưu gì."""
        versions, changes = self.describe(layer, causes)
        saved = self.store.save_batch(
            layer,
            DesignChangeSet(
                change_set_id=str(uuid.uuid4()),
                project_id=layer.project_id,
                actor=actor,
                basis=basis,
                request_message_id=request_message_id,
                versions=versions,
                changes=changes,
                undo_of=undo_of,
            ),
            base or {},
        )
        if self._redraw is not None:
            for stage in layer.stages:
                row = layer.latest(stage)
                assert row is not None
                self._redraw(layer.project_id, stage, str(row["plan_id"]), int(row["version"]))
        return saved
