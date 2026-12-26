"""M37 — RPC ``design_save_batch`` và bảng ``design_change_sets`` trên Supabase project test."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from postgrest.exceptions import APIError

from contracts.changes import DesignChangeSet, VersionStep
from contracts.common import ErrorCode, Stage
from database.change_store import ChangeSetStore
from database.errors import StoreConflict, VersionConflict
from database.revision_overlay import overlay
from tests.integration.database.test_orchestrator_cloud import env  # noqa: F401

pytestmark = pytest.mark.cloud


def batch(env, *stages: Stage, basis: str = "recompute", undo_of: str | None = None):  # noqa: F811
    """Lớp tạm có một version mới cho mỗi stage, kèm dòng thay đổi tương ứng."""
    with overlay(env.pid) as layer:
        for stage in stages:
            env.save(stage, uuid.uuid4().hex)
    versions = {
        s: VersionStep(before=layer.base_version(s), after=layer.latest(s)["version"])
        for s in layer.stages
    }
    change_set = DesignChangeSet(
        change_set_id=str(uuid.uuid4()),
        project_id=env.pid,
        actor="system",
        basis=basis,
        versions=versions,
        undo_of=undo_of,
    )
    return layer, change_set


def draft_versions(env) -> list[int | None]:  # noqa: F811
    states = env.revisions.stage_states(env.pid)
    return [states[s].draft_version for s in (Stage.DEVICES, Stage.PANELS)]


def test_batch_saves_revisions_and_change_set_together_and_is_idempotent(env):  # noqa: F811
    store = ChangeSetStore(env.revisions.client)
    layer, change_set = batch(env, Stage.DEVICES, Stage.PANELS)
    assert draft_versions(env) == [None, None]  # lớp tạm không chạm DB
    base = {"versions": {"devices": None, "panels": None}}
    saved = store.save_batch(layer, change_set, base)
    assert draft_versions(env) == [1, 1]
    assert saved.versions[Stage.PANELS] == VersionStep(before=None, after=1)
    row = env.revisions.latest(env.pid, Stage.PANELS)
    assert row["payload_hash"] == layer.latest(Stage.PANELS)["payload_hash"]
    again = store.save_batch(layer, change_set, base)  # gọi lại cùng id: không ghi thêm
    assert again.change_set_id == saved.change_set_id and draft_versions(env) == [1, 1]
    assert [c.change_set_id for c in store.list(env.pid)] == [saved.change_set_id]


def test_the_quoted_request_is_kept_with_the_change_set(env):  # noqa: F811
    store = ChangeSetStore(env.revisions.client)
    env.save(Stage.DEVICES, "v1")
    layer, change_set = batch(env, Stage.DEVICES, basis="engineer_request")
    asked = change_set.model_copy(update={"actor": "agent", "request_quote": "dời ổ cắm này"})
    assert store.save_batch(layer, asked, {}).request_quote == "dời ổ cắm này"
    [listed] = store.list(env.pid)
    assert (listed.basis, listed.request_quote) == ("engineer_request", "dời ổ cắm này")


def test_changed_source_or_stale_item_saves_nothing(env):  # noqa: F811
    store = ChangeSetStore(env.revisions.client)
    env.save(Stage.DEVICES, "v1")
    layer, change_set = batch(env, Stage.PANELS)
    env.save(Stage.DEVICES, "v2")  # kỹ sư sửa trong lúc đang tính
    with pytest.raises(VersionConflict) as changed:
        store.save_batch(layer, change_set, {"versions": {"devices": 1}})
    assert changed.value.details["reason"] == "source_changed"
    assert changed.value.details["current_version"] == 2
    with pytest.raises(VersionConflict) as model:
        store.save_batch(layer, change_set, {"model_revision": "khác"})
    assert model.value.details["stage"] == "model"

    # item thứ hai lệch version: item thứ nhất cũng không được giữ
    layer, change_set = batch(env, Stage.DEVICES, Stage.PANELS)
    env.save(Stage.PANELS, "người khác")
    with pytest.raises(VersionConflict):
        store.save_batch(layer, change_set, {})
    assert draft_versions(env) == [2, 1] and store.list(env.pid) == []


def test_two_writers_at_the_same_time_only_one_wins(env):  # noqa: F811
    store = ChangeSetStore(env.revisions.client)
    env.save(Stage.DEVICES, "v1")
    batches = [batch(env, Stage.DEVICES, Stage.PANELS) for _ in range(2)]

    def save(item):
        try:
            return store.save_batch(item[0], item[1], {"versions": {"devices": 1}}).change_set_id
        except VersionConflict:
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, batches))
    winners = [r for r in results if r is not None]
    assert len(winners) == 1
    assert draft_versions(env) == [2, 1]
    assert [c.change_set_id for c in store.list(env.pid)] == winners


def test_recompute_refuses_a_running_stage_but_a_session_edit_does_not(env):  # noqa: F811
    store = ChangeSetStore(env.revisions.client)
    env.save(Stage.DEVICES, "v1")
    status = env.revisions.stage_state(env.pid, Stage.DEVICES).status
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "running", expected=status)
    layer, change_set = batch(env, Stage.DEVICES)
    with pytest.raises(StoreConflict) as busy:
        store.save_batch(layer, change_set, {})
    assert busy.value.code == ErrorCode.INVALID_TRANSITION
    assert busy.value.details["reason"] == "stage_busy"
    layer, change_set = batch(env, Stage.DEVICES, basis="own_initiative")
    store.save_batch(layer, change_set, {})
    assert draft_versions(env)[0] == 2


def test_a_change_set_is_undone_at_most_once_and_history_is_append_only(env):  # noqa: F811
    store = ChangeSetStore(env.revisions.client)
    env.save(Stage.DEVICES, "v1")
    layer, change_set = batch(env, Stage.DEVICES, basis="own_initiative")
    first = store.save_batch(layer, change_set, {}).change_set_id
    layer, change_set = batch(env, Stage.DEVICES, basis="own_initiative", undo_of=first)
    store.save_batch(layer, change_set, {})
    assert store.get(env.pid, first).undone is True
    layer, change_set = batch(env, Stage.DEVICES, basis="own_initiative", undo_of=first)
    with pytest.raises(StoreConflict) as twice:
        store.save_batch(layer, change_set, {})
    assert twice.value.details["reason"] == "already_undone"
    table = env.revisions.client.table("design_change_sets")
    for write in (table.update({"actor": "agent"}), table.delete()):
        with pytest.raises(APIError) as refused:
            write.eq("id", first).execute()
        assert refused.value.code == "42501"
