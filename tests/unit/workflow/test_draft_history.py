"""F047 — suy ra Undo/Redo từ lịch sử revision (``workflow/draft_history.py``)."""

from __future__ import annotations

import pytest

from contracts.common import (
    ErrorCode,
    RevisionDiff,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from database.revision_rows import revision_to_row
from tests.unit.workflow.test_pipeline_transitions import (  # noqa: F401
    FILE_ID,
    approve_latest,
    env,
    run,
)
from workflow.draft_history import draft_history, payload_diff
from workflow.pipeline import TransitionError


def rows(*kinds):
    made = []
    for version, kind in enumerate(kinds, start=1):
        by = (
            "engineer" if kind in ("modify", "sizing:modify", "undo", "redo", "reopen") else "agent"
        )
        made.append({"version": version, "created_by": by, "request_id": f"{kind}:{version}"})
    return made


def state(*kinds):
    h = draft_history(rows(*kinds))
    return h.undo_version, h.redo_version


def test_undo_redo_walks_engineer_edits_only():
    assert state("placement") == (None, None)  # chưa sửa gì
    assert state("placement", "modify", "modify") == (2, None)
    assert state("placement", "modify", "modify", "undo") == (1, 3)
    assert state("placement", "modify", "modify", "undo", "undo") == (None, 2)
    assert state("placement", "modify", "modify", "undo", "undo", "redo") == (1, 3)
    assert state("placement", "modify", "undo", "redo") == (1, None)


def test_new_edit_after_undo_drops_redo_branch():
    # v3 bị hoàn tác, sửa mới ở v5: undo phải về nội dung v2 chứ không phải bản undo v4
    assert state("placement", "modify", "modify", "undo", "modify") == (2, None)


def test_agent_run_and_reopen_are_new_baselines():
    assert state("placement", "modify", "placement") == (None, None)
    assert state("placement", "modify", "undo", "outlets") == (None, None)
    assert state("placement", "modify", "reopen") == (None, None)
    assert state("placement", "modify", "reopen", "modify") == (3, None)
    agent_edit = [
        *rows("placement"),
        {"version": 2, "created_by": "agent", "request_id": "modify:x"},
    ]
    assert draft_history(agent_edit).undo_version is None
    assert state("sizing", "sizing:modify") == (1, None)


def test_payload_diff_ignores_meta():
    before = {"devices": [{"device_id": "a", "x": 1, "meta": 1}, {"device_id": "b", "x": 1}]}
    after = {"devices": [{"device_id": "a", "x": 1, "meta": 2}, {"device_id": "c", "x": 1}]}
    diff = payload_diff(before, after, 4)
    assert diff.base_version == 4
    assert [(c.entity_id, c.change) for c in diff.changes] == [("b", "removed"), ("c", "added")]
    moved = payload_diff(before, {"devices": [{"device_id": "a", "x": 2}, before["devices"][1]]}, 1)
    assert [(c.entity_id, c.fields) for c in moved.changes] == [("a", ["x"])]


def engineer_edit(env, stage, payload):  # noqa: F811
    latest = env.revisions.latest(env.pid, stage)
    row = revision_to_row(
        request_id=f"modify:{latest['version']}",
        payload=payload,
        schema_version=1,
        source_refs=SourceRefs(
            project_id=env.pid,
            architecture_file_id=FILE_ID,
            model_revision="m1",
            playbook_revision="c" * 64,
        ),
        validation=ValidationReport(valid=True, validated_payload_hash=canonical_hash(payload)),
        diff=RevisionDiff(base_version=latest["version"]),
        created_by="engineer",
    )
    env.revisions.save(env.pid, stage, row, latest["version"])


class RestoringEditor:
    """Editor giai đoạn Tủ & mạch: ghi lại lời gọi render SLD sau undo/redo."""

    def __init__(self, error=None):
        self.calls, self.error = [], error

    def restored(self, project_id, plan_id, version):
        self.calls.append((project_id, plan_id, version))
        if self.error:
            raise self.error


def test_restore_works_for_other_stages_and_rerenders_sld(env):  # noqa: F811
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "go"))
    approve_latest(env, Stage.DEVICES)
    run(env.orch.run_stage(env.pid, Stage.PANELS, "go"))
    original = env.revisions.latest(env.pid, Stage.PANELS)["payload"]
    edited = {"circuits": [{"circuit_id": "c1", "name": "Đèn"}]}
    engineer_edit(env, Stage.PANELS, edited)
    editor = env.orch.editors[Stage.PANELS] = RestoringEditor()

    undone = run(env.orch.restore_draft(env.pid, Stage.PANELS, 2, "undo"))
    latest = env.revisions.latest(env.pid, Stage.PANELS)
    assert (undone["version"], undone["restored_from"]) == (3, 1)
    assert latest["payload"] == original and latest["created_by"] == "engineer"
    assert undone["diff"]["changes"][0]["change"] == "removed"
    assert editor.calls == [(env.pid, str(latest["plan_id"]), 3)]  # SLD đúng version mới

    # Render SLD lỗi không làm mất bước làm lại.
    env.orch.editors[Stage.PANELS] = RestoringEditor(OSError("storage"))
    assert run(env.orch.restore_draft(env.pid, Stage.PANELS, 3, "redo"))["version"] == 4
    assert env.revisions.latest(env.pid, Stage.PANELS)["payload"] == edited

    with pytest.raises(TransitionError, match="làm lại"):
        run(env.orch.restore_draft(env.pid, Stage.PANELS, 4, "redo"))
    with pytest.raises(TransitionError) as stale:
        run(env.orch.restore_draft(env.pid, Stage.PANELS, 2, "undo"))
    assert stale.value.code == ErrorCode.VERSION_CONFLICT
    # Đã duyệt vẫn hoàn tác được bản nháp; bản đã duyệt giữ nguyên (docs/agent-flow.md §2.3).
    approve_latest(env, Stage.PANELS)
    run(env.orch.restore_draft(env.pid, Stage.PANELS, 4, "undo"))
    assert env.revisions.stage_state(env.pid, Stage.PANELS).status == "in_review"
    assert env.revisions.get(env.pid, Stage.PANELS, 4)["review_status"] == "approved"
