"""M02 — phiên stage trên Supabase project test (RPC ``stage_session_open``/``stage_session_close``).

Marker ``cloud``: chạy với ``--run-cloud`` (AGENTS.md §4.1). Dữ liệu dưới project ``pytest-<run_id>-*``.
"""

from __future__ import annotations

import hashlib
import uuid

import psycopg
import pytest

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict, VersionConflict
from database.project_store import ProjectStore, create_file_record
from database.revision_store import RevisionStore
from database.stage_session_store import StageSessionStore
from tests.unit.workflow.test_pipeline_transitions import save_revision

pytestmark = pytest.mark.cloud


@pytest.fixture
def pid(cloud_client, cloud_project):
    project_id = cloud_project["id"]
    file_row = create_file_record(
        cloud_client,
        {
            "project_id": project_id,
            "file_kind": "architecture",
            "original_name": "a.ifc",
            "object_path": f"{project_id}/architecture/{uuid.uuid4().hex}.ifc",
            "size_bytes": 1,
            "sha256": hashlib.sha256(b"a").hexdigest(),
            "ifc_schema": "IFC4",
        },
    )
    ProjectStore(cloud_client).create_state(
        project_id, architecture_file_id=file_row["id"], model_revision="m1"
    )
    return project_id


def open_devices(sessions, pid, expected="not_started", **kwargs):
    return sessions.open(
        pid,
        Stage.DEVICES,
        run_id=str(uuid.uuid4()),
        playbook_revision="c" * 64,
        reconcile=kwargs.get("reconcile", False),
        feedback=kwargs.get("feedback", ""),
        expected_status=expected,
    )


def test_open_records_baseline_and_second_open_returns_same_session(cloud_client, pid):
    sessions, revisions = StageSessionStore(cloud_client), RevisionStore(cloud_client)
    save_revision(revisions, pid, Stage.DEVICES)  # draft v1 có trước phiên
    revisions.set_stage_status(pid, Stage.DEVICES, "in_review", expected="not_started")

    opened = open_devices(sessions, pid, expected="in_review", feedback="dời ổ")
    assert opened.created and opened.stage_state.status == "running"
    assert (opened.session.previous_status, opened.session.baseline_draft_version) == (
        "in_review",
        1,
    )
    assert opened.session.feedback == "dời ổ" and opened.session.closed_at is None

    again = open_devices(sessions, pid, expected="in_review")
    assert not again.created and again.session.session_id == opened.session.session_id
    assert [s.session_id for s in sessions.open_sessions(pid)] == [opened.session.session_id]


INSERT_SECOND = (
    "insert into public.stage_sessions (project_id, stage, run_id, previous_status) "
    "values (%s, 'devices', gen_random_uuid(), 'not_started')"
)


def test_unique_index_blocks_a_second_open_session(cloud_client, cloud_config, pid):
    open_devices(StageSessionStore(cloud_client), pid)
    with psycopg.connect(cloud_config.db_url, connect_timeout=30) as conn:
        # Kể cả role postgres (bỏ qua RLS/quyền) cũng không mở được phiên thứ hai.
        with conn.transaction(force_rollback=True), conn.cursor() as cur:
            with pytest.raises(psycopg.errors.UniqueViolation):
                cur.execute(INSERT_SECOND, (pid,))
        # service_role chỉ đọc: ghi phải qua RPC.
        with conn.transaction(force_rollback=True), conn.cursor() as cur:
            cur.execute("set local role service_role")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                cur.execute(INSERT_SECOND, (pid,))


def test_open_rejects_changed_status(cloud_client, pid):
    sessions = StageSessionStore(cloud_client)
    with pytest.raises(VersionConflict):
        open_devices(sessions, pid, expected="in_review")  # thực tế đang not_started
    assert sessions.open_sessions(pid) == []
    assert RevisionStore(cloud_client).stage_state(pid, Stage.DEVICES).status == "not_started"


def test_submit_with_new_draft_goes_to_review(cloud_client, pid):
    sessions, revisions = StageSessionStore(cloud_client), RevisionStore(cloud_client)
    opened = open_devices(sessions, pid)
    save_revision(revisions, pid, Stage.DEVICES)  # engine/host lưu draft trong phiên
    closed = sessions.close(opened.session.session_id, "submit")
    assert (closed.status, closed.saved) == ("in_review", True)
    assert closed.session.closed_at is not None
    assert revisions.stage_state(pid, Stage.DEVICES).status == "in_review"
    assert sessions.open_sessions(pid) == []


def test_submit_without_new_draft_restores_previous_status(cloud_client, pid):
    sessions, revisions = StageSessionStore(cloud_client), RevisionStore(cloud_client)
    opened = open_devices(sessions, pid)
    closed = sessions.close(opened.session.session_id, "submit")
    assert (closed.status, closed.saved) == ("not_started", False)
    assert revisions.stage_state(pid, Stage.DEVICES).status == "not_started"


def test_cancel_restores_previous_status_and_keeps_draft(cloud_client, pid):
    sessions, revisions = StageSessionStore(cloud_client), RevisionStore(cloud_client)
    opened = open_devices(sessions, pid)
    save_revision(revisions, pid, Stage.DEVICES)
    closed = sessions.close(opened.session.session_id, "cancel")
    assert (closed.status, closed.saved) == ("not_started", True)
    state = revisions.stage_state(pid, Stage.DEVICES)
    assert (state.status, state.draft_version) == ("not_started", 1)


def test_closing_twice_is_rejected(cloud_client, pid):
    sessions = StageSessionStore(cloud_client)
    opened = open_devices(sessions, pid)
    sessions.close(opened.session.session_id, "cancel")
    with pytest.raises(StoreConflict) as info:
        sessions.close(opened.session.session_id, "submit")
    assert info.value.code == ErrorCode.INVALID_TRANSITION
    assert info.value.details["reason"] == "no_open_session"


def test_anon_cannot_read_sessions_or_call_rpc(cloud_config):
    with psycopg.connect(cloud_config.db_url, connect_timeout=30) as conn:
        for role in ("anon", "authenticated"):
            for statement in (
                "select 1 from public.stage_sessions limit 1",
                "select public.stage_session_close(gen_random_uuid(), 'cancel')",
            ):
                with conn.transaction(force_rollback=True), conn.cursor() as cur:
                    cur.execute(f"set local role {role}")
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        cur.execute(statement)
        with conn.cursor() as cur:
            cur.execute(
                "select relrowsecurity from pg_class "
                "where relnamespace = 'public'::regnamespace and relname = 'stage_sessions'"
            )
            assert cur.fetchone() == (True,)


# --- Orchestrator trên Supabase thật: hai tiến trình (MCP, Workbench) dùng chung DB ---------------


def orchestrator(cloud_client, *, save=True):
    from database.event_store import EventStore
    from database.proposal_store import ProposalStore
    from tests.unit.workflow.test_pipeline_transitions import FakeEditor, FakeRunner
    from workflow.orchestrator import Orchestrator

    revisions = RevisionStore(cloud_client)
    return Orchestrator(
        ProjectStore(cloud_client),
        revisions,
        events=EventStore(cloud_client),
        proposals=ProposalStore(cloud_client),
        runners={Stage.DEVICES: FakeRunner(revisions, save=save)},
        editors={Stage.DEVICES: FakeEditor(revisions)},
        playbook_source=lambda pid: "p" * 64,
        sessions=StageSessionStore(cloud_client),
    )


@pytest.fixture
def ready(cloud_client, pid):
    RevisionStore(cloud_client).set_stage_status(
        pid, Stage.QUESTIONNAIRE, "approved", expected="not_started"
    )
    return pid


def test_restart_mid_session_continues_and_submits(cloud_client, ready):
    import asyncio

    host = orchestrator(cloud_client)
    opened = asyncio.run(host.open_session(ready, Stage.DEVICES))["session"]
    restarted = orchestrator(cloud_client)  # server khởi động lại: Orchestrator mới
    assert restarted.recover(ready) == []  # phiên đang mở: không reset INTERRUPTED
    again = asyncio.run(restarted.open_session(ready, Stage.DEVICES))
    assert not again["created"] and again["session"].session_id == opened.session_id
    assert restarted.runners[Stage.DEVICES].calls == []
    result = asyncio.run(restarted.submit_session(ready, Stage.DEVICES))
    assert (result["status"], result["saved"]) == ("in_review", True)
    events = [e["type"] for e in host.events.events(ready, opened.run_id)]
    assert events[0] == "stage_status" and events[-1] == "done"


def test_workbench_process_cancel_closes_the_host_session(cloud_client, ready):
    import asyncio

    mcp, workbench = orchestrator(cloud_client), orchestrator(cloud_client)
    asyncio.run(mcp.open_session(ready, Stage.DEVICES))
    with pytest.raises(StoreConflict) as info:  # Workbench không chạy lại khi phiên đang mở
        workbench.start_stage(ready, Stage.DEVICES)
    assert info.value.code == ErrorCode.INVALID_TRANSITION
    asyncio.run(workbench.cancel(ready, Stage.DEVICES))  # nút Hủy của Workbench
    assert StageSessionStore(cloud_client).open_sessions(ready) == []
    with pytest.raises(StoreConflict) as info:  # host nộp sau khi kỹ sư đã hủy
        asyncio.run(mcp.submit_session(ready, Stage.DEVICES))
    assert info.value.details["reason"] == "no_open_session"


def test_engineer_edit_in_review_makes_host_write_conflict(cloud_client, ready):
    """Quyết định người dùng 2026-12-21: khi RUNNING Workbench không sửa được (INVALID_TRANSITION);
    sau stage_submit, kỹ sư sửa draft thì lần ghi của host với version cũ nhận VERSION_CONFLICT."""
    import asyncio

    mcp, workbench = orchestrator(cloud_client), orchestrator(cloud_client)
    revisions = RevisionStore(cloud_client)
    asyncio.run(mcp.open_session(ready, Stage.DEVICES))
    seen = revisions.latest(ready, Stage.DEVICES)
    with pytest.raises(StoreConflict) as info:
        asyncio.run(
            workbench.modify_draft(ready, Stage.DEVICES, seen["plan_id"], seen["version"], [{}])
        )
    assert info.value.code == ErrorCode.INVALID_TRANSITION
    asyncio.run(mcp.submit_session(ready, Stage.DEVICES))
    asyncio.run(
        workbench.modify_draft(ready, Stage.DEVICES, seen["plan_id"], seen["version"], [{}])
    )
    with pytest.raises(StoreConflict) as info:
        asyncio.run(
            mcp.modify_draft(
                ready, Stage.DEVICES, seen["plan_id"], seen["version"], [{}], actor="agent"
            )
        )
    assert info.value.code == ErrorCode.VERSION_CONFLICT


def test_submit_without_new_draft_restores_status_and_records_no_draft_saved(cloud_client, ready):
    import asyncio

    host = orchestrator(cloud_client, save=False)
    asyncio.run(host.open_session(ready, Stage.DEVICES))
    result = asyncio.run(host.submit_session(ready, Stage.DEVICES))
    assert (result["status"], result["saved"]) == ("not_started", False)
    assert ProjectStore(cloud_client).get_state(ready).last_error == {
        "code": "NO_DRAFT_SAVED",
        "stage": "devices",
    }
