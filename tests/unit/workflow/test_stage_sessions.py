"""M02 — phiên stage do host điều khiển trên fake Supabase (docs/mcp-architecture.md §4)."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from contracts.common import ErrorCode, Stage
from database.event_store import EventStore
from database.project_store import ProjectStore
from database.proposal_store import ProposalStore
from database.revision_store import RevisionStore
from database.stage_session_store import StageSessionStore
from tests.fakes.fake_supabase import FakeSupabase
from tests.unit.workflow.test_pipeline_transitions import (
    FakeApplier,
    FakeEditor,
    FakeRunner,
    save_revision,
)
from workflow.orchestrator import Orchestrator
from workflow.pipeline import StageStatus, TransitionError

FILE_ID = str(uuid.uuid4())


def run(coro):
    return asyncio.run(coro)


def make_orchestrator(client, runners=None):
    projects, revisions = ProjectStore(client), RevisionStore(client)
    return Orchestrator(
        projects,
        revisions,
        events=EventStore(client),
        proposals=ProposalStore(client),
        runners=runners or {},
        appliers={stage: FakeApplier() for stage in list(Stage)[1:5]},
        editors={Stage.DEVICES: FakeEditor(revisions)},
        questionnaire_source=lambda pid: 1,
        playbook_source=lambda pid: "p" * 64,
        sessions=StageSessionStore(client),
    )


@pytest.fixture
def env():
    client = FakeSupabase()
    projects, revisions = ProjectStore(client), RevisionStore(client)
    pid = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    projects.create_state(pid, architecture_file_id=FILE_ID, model_revision="m1")
    runners = {stage: FakeRunner(revisions) for stage in list(Stage)[1:5]}
    orch = make_orchestrator(client, runners)
    orch.sync_questionnaire(pid)
    return SimpleNamespace(
        client=client,
        projects=projects,
        revisions=revisions,
        sessions=StageSessionStore(client),
        pid=pid,
        orch=orch,
        runners=runners,
    )


def status(env, stage=Stage.DEVICES):
    return env.revisions.stage_state(env.pid, stage).status


def test_start_runs_engine_once_and_keeps_stage_running(env):
    result = run(env.orch.open_session(env.pid, Stage.DEVICES))
    assert result["created"] and result["text"] == "done devices"
    assert status(env) == StageStatus.RUNNING
    session = result["session"]
    assert (session.previous_status, session.baseline_draft_version) == ("not_started", None)
    assert session.playbook_revision == "p" * 64  # playbook ghim khi mở phiên
    context = env.runners[Stage.DEVICES].calls[0]
    assert (context.run_id, context.playbook_revision) == (session.run_id, "p" * 64)

    again = run(env.orch.open_session(env.pid, Stage.DEVICES))
    assert not again["created"] and again["session"].session_id == session.session_id
    assert len(env.runners[Stage.DEVICES].calls) == 1  # gọi lại không chạy engine lần nữa


def test_submit_with_engine_draft_enters_review(env):
    run(env.orch.open_session(env.pid, Stage.DEVICES))
    result = run(env.orch.submit_session(env.pid, Stage.DEVICES))
    assert (result["status"], result["saved"]) == ("in_review", True)
    assert status(env) == StageStatus.IN_REVIEW
    assert env.sessions.open_sessions(env.pid) == []
    assert env.projects.get_state(env.pid).last_error is None


def test_submit_without_new_draft_returns_no_draft_saved_and_previous_status(env):
    env.runners[Stage.DEVICES].save = False
    run(env.orch.open_session(env.pid, Stage.DEVICES))
    result = run(env.orch.submit_session(env.pid, Stage.DEVICES))
    assert (result["status"], result["saved"]) == ("not_started", False)
    assert status(env) == StageStatus.NOT_STARTED
    assert env.projects.get_state(env.pid).last_error == {
        "code": "NO_DRAFT_SAVED",
        "stage": "devices",
    }


def test_submit_compares_with_draft_version_before_the_engine_ran(env):
    """Stage đang ``IN_REVIEW`` với draft v1: engine lưu v2 trong ``stage_start`` → có draft mới."""
    save_revision(env.revisions, env.pid, Stage.DEVICES)
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "in_review", expected="not_started")
    opened = run(env.orch.open_session(env.pid, Stage.DEVICES))["session"]
    assert (opened.previous_status, opened.baseline_draft_version) == ("in_review", 1)
    assert env.revisions.stage_state(env.pid, Stage.DEVICES).draft_version == 2
    assert run(env.orch.submit_session(env.pid, Stage.DEVICES))["saved"]


def test_cancel_restores_previous_status_and_keeps_draft(env):
    run(env.orch.open_session(env.pid, Stage.DEVICES))
    result = run(env.orch.cancel_session(env.pid, Stage.DEVICES))
    assert result["status"] == "not_started"
    state = env.revisions.stage_state(env.pid, Stage.DEVICES)
    assert (state.status, state.draft_version) == ("not_started", 1)  # draft engine vẫn giữ
    assert env.sessions.open_sessions(env.pid) == []


@pytest.mark.parametrize("close", ["submit_session", "cancel_session"])
def test_closing_without_a_session_is_a_coded_error_with_next_step(env, close):
    with pytest.raises(TransitionError) as info:
        run(getattr(env.orch, close)(env.pid, Stage.DEVICES))
    assert info.value.code == ErrorCode.INVALID_TRANSITION
    assert info.value.details["reason"] == "no_open_session"
    assert "stage_start" in str(info.value)


def test_engine_failure_closes_session_and_records_error(env):
    env.runners[Stage.DEVICES].save = False
    env.runners[Stage.DEVICES].error = RuntimeError("engine hỏng")
    with pytest.raises(RuntimeError):
        run(env.orch.open_session(env.pid, Stage.DEVICES))
    assert status(env) == StageStatus.NOT_STARTED
    assert env.sessions.open_sessions(env.pid) == []
    assert env.projects.get_state(env.pid).last_error["code"] == "TOOL_FAILED"


def test_start_checks_transition_runner_and_preflight(env):
    with pytest.raises(TransitionError):  # panels khi devices chưa duyệt
        run(env.orch.open_session(env.pid, Stage.PANELS))
    del env.orch.runners[Stage.DEVICES]
    with pytest.raises(TransitionError) as info:
        run(env.orch.open_session(env.pid, Stage.DEVICES))
    assert info.value.details["reason"] == "no_runner"
    assert env.sessions.open_sessions(env.pid) == []


def test_restart_between_start_and_submit_continues_the_session(env):
    """Phiên nằm ở Supabase: Orchestrator mới (server khởi động lại) vẫn trả brief và nộp được."""
    opened = run(env.orch.open_session(env.pid, Stage.DEVICES))["session"]
    fresh = make_orchestrator(env.client, {Stage.DEVICES: FakeRunner(env.revisions)})
    assert fresh.recover(env.pid) == []  # phiên host đang mở: không reset INTERRUPTED
    assert status(env) == StageStatus.RUNNING
    again = run(fresh.open_session(env.pid, Stage.DEVICES))
    assert not again["created"] and again["session"].session_id == opened.session_id
    assert run(fresh.submit_session(env.pid, Stage.DEVICES))["status"] == "in_review"


def test_recover_still_resets_running_stage_without_session(env):
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "running", expected="not_started")
    assert env.orch.recover(env.pid) == [Stage.DEVICES]
    assert status(env) == StageStatus.NOT_STARTED


def test_workbench_cannot_run_or_edit_while_session_is_open(env):
    run(env.orch.open_session(env.pid, Stage.DEVICES))
    latest = env.revisions.latest(env.pid, Stage.DEVICES)
    with pytest.raises(TransitionError) as info:
        env.orch.start_stage(env.pid, Stage.DEVICES)
    assert info.value.code == ErrorCode.INVALID_TRANSITION
    with pytest.raises(TransitionError) as info:
        run(
            env.orch.modify_draft(
                env.pid, Stage.DEVICES, latest["plan_id"], latest["version"], [{"op": "x"}]
            )
        )
    assert info.value.code == ErrorCode.INVALID_TRANSITION


def test_engineer_edit_in_review_makes_host_write_with_old_version_conflict(env):
    """Quyết định người dùng 2026-12-21: giữ state machine; xung đột thật xảy ra ở ``IN_REVIEW``."""
    run(env.orch.open_session(env.pid, Stage.DEVICES))
    run(env.orch.submit_session(env.pid, Stage.DEVICES))
    seen = env.revisions.latest(env.pid, Stage.DEVICES)
    run(env.orch.modify_draft(env.pid, Stage.DEVICES, seen["plan_id"], seen["version"], [{}]))
    with pytest.raises(TransitionError) as info:
        run(
            env.orch.modify_draft(
                env.pid, Stage.DEVICES, seen["plan_id"], seen["version"], [{}], actor="agent"
            )
        )
    assert info.value.code == ErrorCode.VERSION_CONFLICT


def test_workbench_cancel_closes_the_host_session(env):
    run(env.orch.open_session(env.pid, Stage.DEVICES))
    view = run(env.orch.cancel(env.pid, Stage.DEVICES))
    assert next(s for s in view["stages"] if s["stage"] == "devices")["status"] == "not_started"
    assert env.sessions.open_sessions(env.pid) == []


def test_session_events_continue_the_engine_run(env):
    session = run(env.orch.open_session(env.pid, Stage.DEVICES))["session"]
    run(env.orch.submit_session(env.pid, Stage.DEVICES))
    events = EventStore(env.client).events(env.pid, session.run_id)
    seqs = [int(e["seq"]) for e in events]
    assert seqs == list(range(len(seqs))) and events[-1]["type"] == "done"


def test_open_rejects_when_another_process_changed_status(env):
    """Tiến trình khác đổi trạng thái giữa lúc đọc và lúc mở phiên → VERSION_CONFLICT từ RPC."""
    from database.errors import VersionConflict

    with pytest.raises(VersionConflict):
        env.sessions.open(
            env.pid,
            Stage.DEVICES,
            run_id=str(uuid.uuid4()),
            playbook_revision=None,
            reconcile=False,
            feedback="",
            expected_status="in_review",
        )
    assert env.sessions.open_sessions(env.pid) == []
