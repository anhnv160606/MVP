"""M37 — lưu cả đợt, tính lại, hoàn tác của ``Orchestrator`` trên fake Supabase (không mạng)."""

from __future__ import annotations

import asyncio
import contextvars
import uuid

import pytest

from contracts.changes import DesignChangeSet, EditRequest, VersionStep
from contracts.common import Stage, canonical_hash
from database.errors import VersionConflict
from database.revision_overlay import overlay
from tests.unit.workflow.test_pipeline_transitions import (  # noqa: F401
    KeepSources,
    env,
    run,
    save_revision,
)
from workflow.orchestrator import RunOutcome
from workflow.pipeline import DESIGN_STAGES, TransitionError


def _device(key: str, x: float) -> dict:
    return {
        "device_id": key,
        "name": key,
        "x": x,
        "meta": {"origin": "rule", "locked_fields": [], "agent_locked_fields": []},
    }


class DeviceEditor(KeepSources):
    """Sửa ``x`` của thiết bị; hoàn tác từng phần tử đi qua ``replace`` như editor thật."""

    def modify(self, project_id, stage, plan_id, version, operations, actor, replace=None):
        source = self.revisions.get(project_id, stage, version)
        items = {d["device_id"]: d for d in source["payload"].get("devices", [])}
        for op in operations:
            items[op["entity_id"]] = {**items[op["entity_id"]], "x": op["value"]}
        for key, value in ((replace or {}).get("devices") or {}).items():
            items.pop(key, None)
            if value is not None:
                items[key] = value
        payload = {"devices": sorted(items.values(), key=lambda d: d["device_id"])}
        row = {
            **{k: source[k] for k in ("schema_version", "source_refs", "validation")},
            "request_id": uuid.uuid4().hex,
            "payload": payload,
            "payload_hash": canonical_hash(payload),
            "diff": {},
            "created_by": actor,
        }
        return self.revisions.save(project_id, stage, row, version)["row"]


class CopyRunner:
    """Runner tính lại: lưu bản mới ghim nguồn hiện tại. ``during``: việc xảy ra giữa lượt."""

    def __init__(self, revisions):
        self.revisions, self.calls = revisions, []
        self.during = None
        self.error = None

    async def run(self, context):
        self.calls.append(context)
        if self.error is not None:
            raise self.error
        seen = {
            str(s): (self.revisions.latest(context.project_id, s) or {}).get("version")
            for s in DESIGN_STAGES
        }
        if self.during is not None:
            await self.during()
        save_revision(
            self.revisions,
            context.project_id,
            context.stage,
            payload={"seen": seen, "n": uuid.uuid4().hex},
        )
        return RunOutcome()


@pytest.fixture
def flow(env):  # noqa: F811
    """Bốn stage có bản nháp khớp nhau; thiết bị a, b."""
    env.editor = env.orch.editors[Stage.DEVICES] = DeviceEditor(env.revisions)
    for stage in DESIGN_STAGES:
        env.orch.runners[stage] = CopyRunner(env.revisions)
    env.orch.sync_questionnaire(env.pid)
    devices = {"devices": [_device("a", 1.0), _device("b", 2.0)]}
    save_revision(env.revisions, env.pid, Stage.DEVICES, payload=devices)
    for stage in DESIGN_STAGES[1:]:
        save_revision(env.revisions, env.pid, stage)
    for stage in DESIGN_STAGES:
        env.revisions.set_stage_status(env.pid, stage, "in_review", expected="not_started")
    env.orch._sync_phase(env.pid)
    assert env.orch.bundle(env.pid)["consistent"]
    return env


# Đang ở sizing: agent chỉ sửa được devices khi kỹ sư yêu cầu (M40).
ASKED = EditRequest(basis="engineer_request", request_quote="dời giúp tôi")


def move(env, key: str, x: float, actor: str = "engineer"):  # noqa: F811
    latest = env.revisions.latest(env.pid, Stage.DEVICES)
    op = {"op": "set", "entity_id": key, "value": x, "reason": f"dời {key}"}
    return env.orch.modify_draft(
        env.pid,
        Stage.DEVICES,
        latest["plan_id"],
        latest["version"],
        [op],
        actor=actor,
        request=ASKED,
    )


def where(env) -> dict[str, float]:  # noqa: F811
    latest = env.revisions.latest(env.pid, Stage.DEVICES)
    return {d["device_id"]: d["x"] for d in latest["payload"]["devices"]}


def versions(env) -> list[int]:  # noqa: F811
    states = env.revisions.stage_states(env.pid)
    return [states[s].draft_version for s in DESIGN_STAGES]


def test_every_edit_saves_its_change_list_in_the_same_batch(flow):
    flow.client.rpc_calls.clear()
    run(move(flow, "a", 1.5, "agent"))
    assert "design_save_batch" in flow.client.rpc_calls
    assert "design_save_revision" not in flow.client.rpc_calls
    [found] = flow.orch.changes.list(flow.pid)
    assert (found.actor, found.basis) == ("agent", "engineer_request")
    assert found.request_quote == "dời giúp tôi"
    assert found.versions == {Stage.DEVICES: VersionStep(before=1, after=2)}
    [change] = found.changes
    assert (change.entity_id, change.cause, change.reason) == ("a", "direct", "dời a")
    assert [(f.path, f.before, f.after) for f in change.fields] == [("x", 1.0, 1.5)]


def test_agent_on_its_own_only_edits_the_current_stage(flow):
    latest = flow.revisions.latest(flow.pid, Stage.DEVICES)
    op = {"op": "set", "entity_id": "a", "value": 1.5, "reason": "tôi thấy nên dời"}

    def edit(actor: str):
        return run(
            flow.orch.modify_draft(
                flow.pid, Stage.DEVICES, latest["plan_id"], latest["version"], [op], actor=actor
            )
        )

    with pytest.raises(TransitionError) as refused:
        edit("agent")
    assert refused.value.code == "PROPOSAL_REQUIRED"
    assert refused.value.details["current_stage"] == "sizing"
    assert versions(flow) == [1, 1, 1, 1] and flow.orch.changes.list(flow.pid) == []
    edit("engineer")
    assert versions(flow) == [2, 1, 1, 1]


def test_recompute_updates_the_stale_stages_in_one_batch(flow):
    run(move(flow, "a", 1.5))
    result = run(flow.orch.recompute(flow.pid))
    assert result["status"] == "updated" and result["failed_stage"] is None
    assert versions(flow) == [2, 2, 2, 2]
    assert flow.orch.bundle(flow.pid)["consistent"]
    assert set(result["change_set"]["versions"]) == {"panels", "routing", "sizing"}
    assert result["change_set"]["basis"] == "recompute"
    assert all(c.reconcile for s in DESIGN_STAGES[1:] for c in flow.orch.runners[s].calls)
    again = run(flow.orch.recompute(flow.pid))
    assert again["status"] == "current" and versions(flow) == [2, 2, 2, 2]


def test_result_of_an_old_source_is_never_saved(flow):
    """Kỹ sư dời tiếp trong lúc đang tính: bỏ kết quả, tính lại từ bản mới."""
    runner = flow.orch.runners[Stage.ROUTING]

    async def engineer_moves_once():
        runner.during = None
        await asyncio.create_task(move(flow, "b", 9.0), context=contextvars.Context())

    async def scenario():
        await move(flow, "a", 1.5)
        runner.during = engineer_moves_once
        return await flow.orch.recompute(flow.pid)

    result = run(scenario())
    assert result["status"] == "updated"
    assert versions(flow) == [3, 2, 2, 2]  # không có version nào từ lượt bị bỏ
    for stage in DESIGN_STAGES[1:]:
        assert flow.revisions.latest(flow.pid, stage)["payload"]["seen"]["devices"] == 3
    assert flow.orch.bundle(flow.pid)["consistent"]


def test_recompute_gives_up_when_the_source_keeps_changing(flow):
    runner = flow.orch.runners[Stage.PANELS]
    moves = iter(range(100))

    async def engineer_keeps_moving():
        await asyncio.create_task(
            move(flow, "b", 10.0 + next(moves)), context=contextvars.Context()
        )

    async def scenario():
        await move(flow, "a", 1.5)
        runner.during = engineer_keeps_moving
        return await flow.orch.recompute(flow.pid)

    result = run(scenario())
    assert result["status"] == "source_changed" and len(runner.calls) == 3
    assert versions(flow) == [5, 1, 1, 1]
    states = flow.revisions.stage_states(flow.pid)
    assert [states[s].status for s in DESIGN_STAGES] == ["in_review", "stale", "stale", "stale"]


def test_a_failing_stage_keeps_the_stages_before_it(flow):
    run(move(flow, "a", 1.5))
    flow.orch.runners[Stage.ROUTING].error = ValueError("engine lỗi")
    result = run(flow.orch.recompute(flow.pid))
    assert (result["status"], result["failed_stage"]) == ("partial", "routing")
    assert result["error"]["stage"] == "routing"
    assert versions(flow) == [2, 2, 1, 1]
    states = flow.revisions.stage_states(flow.pid)
    assert [states[s].status for s in DESIGN_STAGES[1:]] == ["in_review", "stale", "stale"]


def test_recompute_refuses_while_a_stage_is_running_and_when_devices_are_outdated(flow):
    run(move(flow, "a", 1.5))
    flow.revisions.set_stage_status(flow.pid, Stage.ROUTING, "running", expected="stale")
    with pytest.raises(TransitionError) as busy:
        run(flow.orch.recompute(flow.pid))
    assert busy.value.details["reason"] == "stage_busy"
    flow.revisions.set_stage_status(flow.pid, Stage.ROUTING, "stale", expected="running")
    record = flow.projects.get_state(flow.pid)
    flow.projects.save_state(flow.pid, record.state_revision, {"questionnaire_revision": 99})
    with pytest.raises(TransitionError) as outdated:
        run(flow.orch.recompute(flow.pid))
    assert outdated.value.details["reason"] == "devices_outdated"


def test_undo_an_agent_edit_restores_content_and_keeps_the_bundle_matching(flow):
    run(move(flow, "a", 1.5, "agent"))
    run(flow.orch.recompute(flow.pid))
    edit = flow.orch.changes.list(flow.pid)[1]
    result = run(flow.orch.undo_changes(flow.pid, edit.change_set_id))
    assert where(flow) == {"a": 1.0, "b": 2.0} and result.kept == []
    assert versions(flow) == [3, 3, 3, 3]  # version mới, lịch sử giữ nguyên
    assert flow.orch.bundle(flow.pid)["consistent"]
    assert result.change_set.undo_of == edit.change_set_id
    row = flow.revisions.latest(flow.pid, Stage.DEVICES)
    assert row["restored_from"]["version"] == 1 and row["created_by"] == "engineer"
    listed = {c.change_set_id: c.undone for c in flow.orch.changes.list(flow.pid)}
    assert listed[edit.change_set_id] is True
    with pytest.raises(TransitionError) as twice:
        run(flow.orch.undo_changes(flow.pid, edit.change_set_id))
    assert twice.value.details["reason"] == "already_undone"
    # hoàn tác chính lần hoàn tác = làm lại
    run(flow.orch.undo_changes(flow.pid, result.change_set.change_set_id))
    assert where(flow) == {"a": 1.5, "b": 2.0}


def test_undo_keeps_what_was_edited_afterwards(flow):
    async def both():
        latest = flow.revisions.latest(flow.pid, Stage.DEVICES)
        ops = [
            {"op": "set", "entity_id": key, "value": x, "reason": "agent dời"}
            for key, x in (("a", 1.5), ("b", 2.5))
        ]
        await flow.orch.modify_draft(
            flow.pid,
            Stage.DEVICES,
            latest["plan_id"],
            latest["version"],
            ops,
            actor="agent",
            request=ASKED,
        )

    run(both())
    agent_edit = flow.orch.changes.list(flow.pid)[0]
    run(move(flow, "b", 8.0))  # kỹ sư dời tiếp b
    result = run(flow.orch.undo_changes(flow.pid, agent_edit.change_set_id))
    assert where(flow) == {"a": 1.0, "b": 8.0}
    assert result.kept == ["b"]
    # bộ đang "cần cập nhật" từ trước: hoàn tác không tự tính lại
    assert versions(flow)[1:] == [1, 1, 1]


def test_undo_refuses_when_nothing_is_left_or_for_a_recompute(flow):
    run(move(flow, "a", 1.5, "agent"))
    agent_edit = flow.orch.changes.list(flow.pid)[0]
    run(move(flow, "a", 4.0))
    with pytest.raises(TransitionError) as nothing:
        run(flow.orch.undo_changes(flow.pid, agent_edit.change_set_id))
    assert nothing.value.details["reason"] == "nothing_to_undo"
    recomputed = run(flow.orch.recompute(flow.pid))["change_set"]["change_set_id"]
    with pytest.raises(TransitionError) as refused:
        run(flow.orch.undo_changes(flow.pid, recomputed))
    assert refused.value.details["reason"] == "not_undoable"
    with pytest.raises(KeyError):
        run(flow.orch.undo_changes(flow.pid, str(uuid.uuid4())))


def test_overlay_reads_through_and_never_touches_the_database(flow):
    before = {k: len(v) for k, v in flow.client.tables.items()}
    with overlay(flow.pid) as layer:
        save_revision(flow.revisions, flow.pid, Stage.DEVICES, payload={"devices": []})
        assert flow.revisions.latest(flow.pid, Stage.DEVICES)["version"] == 2
        assert flow.revisions.get(flow.pid, Stage.DEVICES, 1)["version"] == 1
        assert flow.revisions.stage_state(flow.pid, Stage.DEVICES).draft_version == 2
        assert flow.revisions.latest(flow.pid, Stage.PANELS)["version"] == 1
        with pytest.raises(VersionConflict):
            flow.revisions.save(
                flow.pid, Stage.DEVICES, layer.items[0]["row"] | {"request_id": "x"}, 1
            )
        with pytest.raises(RuntimeError):
            flow.revisions.set_stage_status(flow.pid, Stage.DEVICES, "stale", expected="in_review")
        with pytest.raises(RuntimeError), overlay(flow.pid):
            pass
    assert {k: len(v) for k, v in flow.client.tables.items()} == before
    assert flow.revisions.latest(flow.pid, Stage.DEVICES)["version"] == 1


def test_a_rejected_item_rolls_back_the_whole_batch(flow):
    with overlay(flow.pid) as layer:
        save_revision(flow.revisions, flow.pid, Stage.DEVICES, payload={"devices": []})
        save_revision(flow.revisions, flow.pid, Stage.PANELS)
    save_revision(flow.revisions, flow.pid, Stage.PANELS)  # người khác vừa lưu panels
    change_set = DesignChangeSet(
        change_set_id=str(uuid.uuid4()),
        project_id=flow.pid,
        actor="system",
        basis="recompute",
        versions={Stage.DEVICES: VersionStep(before=1, after=2)},
    )
    with pytest.raises(VersionConflict):
        flow.orch.changes.save_batch(layer, change_set, {})
    assert versions(flow)[:2] == [1, 2]
    assert flow.orch.changes.list(flow.pid) == []


def test_proceed_updates_then_starts_the_next_stage(flow):
    """ "Đồng ý, đi tiếp": phần cũ được cập nhật; stage chưa có bản nháp thì chạy lần đầu."""
    pid = flow.client.table("projects").insert({"name": "q"}).execute().data[0]["id"]
    flow.projects.create_state(pid, architecture_file_id=str(uuid.uuid4()), model_revision="m1")
    flow.orch.sync_questionnaire(pid)
    save_revision(flow.revisions, pid, Stage.DEVICES, payload={"devices": []})
    flow.revisions.set_stage_status(pid, Stage.DEVICES, "in_review", expected="not_started")

    async def agree(stage: Stage):
        version = flow.revisions.stage_state(pid, stage).draft_version
        view = await flow.orch.agree(pid, stage, version)
        assert flow.orch.start_proceed(pid, Stage(view["current_stage"]))
        assert not flow.orch.start_proceed(pid, Stage.SIZING)  # đang có lượt chạy
        await flow.orch.background[pid]
        return flow.revisions.stage_states(pid)

    states = run(agree(Stage.DEVICES))
    assert states[Stage.PANELS].draft_version == 1 and states[Stage.ROUTING].draft_version is None
    assert flow.orch.runners[Stage.PANELS].calls[-1].reconcile is False
