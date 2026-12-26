"""M33 — mốc "Đồng ý, đi tiếp" và kiểm bộ bốn version (docs/agent-flow.md §2.2, §3.2)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict
from tests.unit.workflow.test_pipeline_transitions import (  # noqa: F401
    KeepSources,
    approve_through,
    edit_devices,
    env,
    run,
    save_revision,
)
from workflow.pipeline import DESIGN_STAGES, UPSTREAM, TransitionError, current_stage


def run_all(env):  # noqa: F811
    for stage in DESIGN_STAGES:
        run(env.orch.run_stage(env.pid, stage, "go"))


def outdated(env):  # noqa: F811
    return [s["stage"] for s in env.orch.bundle(env.pid)["stages"] if s["needs_update"]]


def rows(env, stage):  # noqa: F811
    return [
        r
        for r in env.client.tables["design_revisions"]
        if r["project_id"] == env.pid and r["stage"] == str(stage)
    ]


def test_complete_matching_bundle_can_be_finalized(env):  # noqa: F811
    run_all(env)
    bundle = env.orch.bundle(env.pid)
    assert bundle["consistent"] and bundle["can_finalize"] and bundle["blockers"] == []
    for item in bundle["stages"]:
        head = env.revisions.latest(env.pid, Stage(item["stage"]))
        assert (item["plan_id"], item["version"], item["payload_hash"]) == (
            head["plan_id"],
            head["version"],
            head["payload_hash"],
        )
    assert env.orch.state_view(env.pid)["bundle"] == bundle


@pytest.mark.parametrize(
    ("stage", "source"), [(stage, source) for stage in DESIGN_STAGES for source in UPSTREAM[stage]]
)
def test_one_wrong_pin_flags_that_stage_and_the_ones_after_it(env, stage, source):  # noqa: F811
    run_all(env)
    refs = rows(env, stage)[-1]["source_refs"]["upstream"]
    next(r for r in refs if r["stage"] == str(source))["version"] = 99
    later = [s for s in DESIGN_STAGES if s == stage or stage in UPSTREAM[s] or s is Stage.SIZING]
    assert outdated(env) == [str(s) for s in later]
    bundle = env.orch.bundle(env.pid)
    assert not bundle["consistent"] and not bundle["can_finalize"]
    assert {(b["stage"], b["reason"]) for b in bundle["blockers"]} == {
        (str(s), "needs_update") for s in later
    }


def test_missing_invalid_and_busy_stages_block_final_approval_only(env):  # noqa: F811
    env.runners[Stage.DEVICES].valid = False
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "go"))
    run(env.orch.run_stage(env.pid, Stage.PANELS, "go"))  # devices còn lỗi vẫn chạy tiếp được
    reasons = {(b["stage"], b["reason"]) for b in env.orch.bundle(env.pid)["blockers"]}
    assert reasons == {
        ("devices", "validation_invalid"),
        ("routing", "no_draft"),
        ("sizing", "no_draft"),
    }
    env.revisions.set_stage_status(env.pid, Stage.PANELS, "running", expected="in_review")
    assert {"stage": "panels", "reason": "busy"} in env.orch.bundle(env.pid)["blockers"]


def test_playbook_follows_the_last_engine_run_not_the_last_edit(env):  # noqa: F811
    run_all(env)
    for row in env.client.tables["design_revisions"]:
        row["created_by"] = "system"
    rows(env, Stage.PANELS)[-1]["source_refs"]["playbook_revision"] = "e" * 64
    rows(env, Stage.PANELS)[-1]["created_at"] = "2999-01-01T00:00:00+00:00"
    flagged = {
        s["stage"]: s["needs_update"]["changed_stage"]
        for s in env.orch.bundle(env.pid)["stages"]
        if s["needs_update"]
    }
    assert flagged["devices"] == flagged["routing"] == "playbook" and "panels" in flagged
    # Sửa tay devices giữ playbook cũ: không kéo cả bộ về playbook cũ.
    env.orch.editors[Stage.DEVICES] = KeepSources(env.revisions)
    edit_devices(env)
    after = {s["stage"]: s["needs_update"] for s in env.orch.bundle(env.pid)["stages"]}
    assert after["devices"]["changed_stage"] == "playbook"


# --- đi tiếp -------------------------------------------------------------------------------------


def test_agree_records_the_version_and_moves_on_without_locking(env):  # noqa: F811
    env.runners[Stage.DEVICES].valid = False  # còn lỗi vẫn đi tiếp được
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "go"))
    assert env.orch.state_view(env.pid)["current_stage"] == "devices"
    view = run(env.orch.agree(env.pid, Stage.DEVICES, 1))
    devices = next(s for s in view["stages"] if s["stage"] == "devices")
    assert view["current_stage"] == "panels"
    assert (devices["agreed_version"], devices["approved_version"], devices["status"]) == (
        1,
        None,
        "in_review",
    )
    edit_devices(env)  # vẫn sửa được
    again = env.revisions.stage_state(env.pid, Stage.DEVICES)
    assert (again.draft_version, again.agreed_version) == (2, 1)


def test_agree_needs_the_version_on_screen_and_a_draft(env):  # noqa: F811
    with pytest.raises(TransitionError) as missing:
        run(env.orch.agree(env.pid, Stage.DEVICES, 1))
    assert missing.value.details["reason"] == "no_draft"
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "go"))
    edit_devices(env)
    with pytest.raises(StoreConflict) as stale:
        run(env.orch.agree(env.pid, Stage.DEVICES, 1))
    assert stale.value.code == ErrorCode.VERSION_CONFLICT
    with pytest.raises(StoreConflict) as raced:  # tiến trình khác lưu giữa lúc kiểm và lúc ghi
        env.revisions.advance(env.pid, Stage.PANELS, agreed=(Stage.DEVICES, 1))
    assert raced.value.code == ErrorCode.VERSION_CONFLICT
    assert env.revisions.stage_state(env.pid, Stage.DEVICES).agreed_version is None


def test_current_stage_follows_first_runs_and_is_inferred_for_old_projects(env):  # noqa: F811
    assert env.orch.state_view(env.pid)["current_stage"] == "devices"
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "go"))
    run(env.orch.run_stage(env.pid, Stage.PANELS, "go"))  # chạy luôn, chưa bấm đi tiếp
    assert env.orch.state_view(env.pid)["current_stage"] == "panels"
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "chạy lại"))  # chạy lại không kéo lùi
    assert env.orch.state_view(env.pid)["current_stage"] == "panels"
    states = env.revisions.stage_states(env.pid)
    assert current_stage(states, None) is Stage.ROUTING
    view = run(env.orch.agree(env.pid, Stage.PANELS, 1))
    assert view["current_stage"] == "routing"


def test_agreeing_sizing_stays_on_sizing(env):  # noqa: F811
    run_all(env)
    assert run(env.orch.agree(env.pid, Stage.SIZING, 1))["current_stage"] == "sizing"


def test_old_revision_without_pins_is_not_proven_consistent(env):  # noqa: F811
    approve_through(env, Stage.PANELS)
    rows(env, Stage.PANELS)[-1]["source_refs"]["upstream"] = []
    assert "panels" in outdated(env)
    save_revision(env.revisions, env.pid, Stage.DEVICES)
    env.orch._sync_phase(env.pid)
    assert env.revisions.stage_state(env.pid, Stage.PANELS).status == "approved"
