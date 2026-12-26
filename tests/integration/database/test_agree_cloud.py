"""M33 — RPC ``stage_advance``, ``agreed_version``, ``current_stage`` trên Supabase project test."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict
from tests.integration.database.test_orchestrator_cloud import env  # noqa: F401

pytestmark = pytest.mark.cloud


def test_advance_checks_the_draft_version_and_moves_current_stage(env):  # noqa: F811
    revisions, projects, pid = env.revisions, env.projects, env.pid
    with pytest.raises(StoreConflict) as missing:
        revisions.advance(pid, Stage.PANELS, agreed=(Stage.DEVICES, 1))
    assert missing.value.code == ErrorCode.INVALID_TRANSITION
    env.save(Stage.DEVICES, "v1")
    env.save(Stage.DEVICES, "v2")
    with pytest.raises(StoreConflict) as stale:
        revisions.advance(pid, Stage.PANELS, agreed=(Stage.DEVICES, 1))
    assert stale.value.code == ErrorCode.VERSION_CONFLICT
    assert projects.get_state(pid).current_stage is None  # từ chối thì không ghi gì

    before = projects.get_state(pid).state_revision
    revisions.advance(pid, Stage.PANELS, agreed=(Stage.DEVICES, 2))
    state = revisions.stage_state(pid, Stage.DEVICES)
    assert (state.agreed_version, state.approved_version) == (2, None)
    after = projects.get_state(pid)
    assert (after.current_stage, after.state_revision) == ("panels", before)
    revisions.advance(pid, Stage.ROUTING)
    assert projects.get_state(pid).current_stage == "routing"
    assert revisions.stage_state(pid, Stage.DEVICES).agreed_version == 2
    with pytest.raises(StoreConflict) as unknown:
        revisions.advance(pid, Stage.EXPORT)
    assert unknown.value.code == ErrorCode.INVALID_TOOL_CALL


def test_heads_and_engine_playbook_read_the_real_tables(env):  # noqa: F811
    env.save(Stage.DEVICES, "v1")
    env.save(Stage.DEVICES, "v2")
    env.save(Stage.PANELS, "v1")
    heads = env.revisions.heads(env.pid, {Stage.DEVICES: 2, Stage.PANELS: 1}, validation=True)
    assert {s: r["version"] for s, r in heads.items()} == {Stage.DEVICES: 2, Stage.PANELS: 1}
    assert (
        heads[Stage.PANELS]["validation"]["valid"] is True and "payload" not in heads[Stage.PANELS]
    )
    assert env.revisions.engine_playbook(env.pid, heads) == "c" * 64
