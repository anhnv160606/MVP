"""M02 — brief của phiên stage dựng lại từ draft hiện tại (không lưu trong ``stage_sessions``)."""

from __future__ import annotations

import threading
from types import SimpleNamespace

from contracts.common import Stage
from database.stage_session_store import StageSession
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tests.unit.phase1.test_room_tools import BEDROOM, requirement
from tools.phase1.room_tools import RoomTools
from workflow.runtime import DevicesEditor
from workflow.stage_briefs import StageBriefs


class SharedEditor(DevicesEditor):
    """``DevicesEditor`` trả đúng service của test thay cho cache dựng từ Supabase."""

    def __init__(self, service):
        self.service = service

    def service_for(self, project_id, revision):
        return self.service, threading.RLock()


def session(stage=Stage.DEVICES, feedback="dời ổ"):
    return StageSession(
        session_id="s1",
        project_id="p",
        stage=stage,
        run_id="r1",
        playbook_revision="p" * 64,
        reconcile=False,
        feedback=feedback,
        previous_status="not_started",
        baseline_draft_version=None,
        opened_at="2026-12-22T00:00:00+00:00",
    )


def briefs_for(service, latest):
    backend = SimpleNamespace(revisions=SimpleNamespace(latest=lambda pid, stage: latest))
    orchestrator = SimpleNamespace(
        state_view=lambda pid: {"project_id": pid, "plan": None, "model_revision": "m"},
        editors={Stage.DEVICES: SharedEditor(service)},
    )
    return StageBriefs(backend, SimpleNamespace(orchestrator=orchestrator))  # type: ignore[arg-type]


def test_devices_brief_reflects_the_current_draft(reader):  # noqa: F811
    service = make_service(reader, requirements=[requirement("R-AC", BEDROOM, "TẢI-006")])
    RoomTools(service).seed_devices("r1")
    brief = briefs_for(service, service.latest()).brief("p", session())
    rows = {row[0]: row for row in brief["rooms"]}
    assert set(rows) == {s.space_id for s in service.spaces()}
    assert rows[HALL][4]["light"] > 0
    assert brief["engineer_feedback"] == "dời ổ"


def test_devices_brief_without_draft_is_empty_but_keeps_feedback(reader):  # noqa: F811
    service = make_service(reader)
    brief = briefs_for(service, None).brief("p", session(feedback=""))
    assert brief == {"project_id": "p", "current_plan": None, "engineer_feedback": ""}


def test_sizing_brief_reads_latest_draft():
    draft = {"plan_id": "x", "version": 2, "review_status": "pending_review", "payload": {}}
    brief = briefs_for(None, draft).brief("p", session(Stage.SIZING, "giảm sụt áp"))
    assert brief["plan"]["version"] == 2 and brief["engineer_feedback"] == "giảm sụt áp"
