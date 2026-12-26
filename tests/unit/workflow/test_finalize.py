"""M38 — duyệt một lần ở cuối, ghi IFC, xuất từ bộ đã duyệt (docs/agent-flow.md §3.4, §9.2)."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict
from tests.unit.workflow.test_pipeline_transitions import (  # noqa: F401
    edit_devices,
    env,
    finalize,
    finalize_request,
    run,
    run_through,
    save_revision,
    status,
)
from workflow.pipeline import DESIGN_STAGES, Phase, TransitionError


@pytest.fixture
def ready(env):  # noqa: F811
    run_through(env, Stage.SIZING)
    return env


def statuses(env):  # noqa: F811
    return [status(env, s) for s in DESIGN_STAGES]


def refused(env, code, reason, request=None):  # noqa: F811
    with pytest.raises(StoreConflict) as info:
        finalize(env, request)
    assert (info.value.code, info.value.details["reason"]) == (code, reason)
    assert "applying" not in statuses(env) and "approved" not in statuses(env)
    assert sum(a.calls for a in env.appliers.values()) == 0
    return info.value.details


def test_finalize_approves_the_four_drafts_at_once(ready):
    view = finalize(ready)
    assert statuses(ready) == ["approved"] * 4 and view["phase"] == Phase.DESIGN_APPROVED
    assert view["approval"]["status"] == "applied" and view["last_error"] is None
    assert [ready.appliers[s].calls for s in DESIGN_STAGES] == [1] * 4
    for stage in DESIGN_STAGES:
        row = ready.revisions.latest(ready.pid, stage)
        assert row["review_status"] == "approved" and row["reviewed_by"] == "eng"
        assert row["applied_at"] and view["approval"]["bundle"][stage]["version"] == row["version"]
    assert len(ready.client.tables["artifacts"]) == 4


def test_every_refusal_has_its_own_code_and_writes_nothing(ready):
    old = finalize_request(ready)
    save_revision(ready.revisions, ready.pid, Stage.SIZING)
    assert refused(ready, "VERSION_CONFLICT", "not_latest_draft", old)["stage"] == "sizing"
    wrong = finalize_request(ready)
    wrong.bundle[Stage.PANELS].payload_hash = "f" * 64
    assert refused(ready, "VERSION_CONFLICT", "not_latest_draft", wrong)["stage"] == "panels"
    edit_devices(ready)
    assert refused(ready, "STALE_SOURCE", "upstream")["stage"] == "panels"


@pytest.mark.parametrize("key", ["model_revision", "questionnaire_revision", "playbook_revision"])
def test_mixed_sources_are_refused(ready, key):
    row = ready.client.tables["design_revisions"][-1]
    assert row["stage"] == "sizing"
    row["source_refs"][key] = 99 if key == "questionnaire_revision" else "e" * 64
    assert refused(ready, "STALE_SOURCE", key)["stage"] == "sizing"


def test_remaining_errors_are_counted_for_every_stage(env):  # noqa: F811
    for stage in (Stage.DEVICES, Stage.ROUTING):
        env.runners[stage].valid = False
    run_through(env, Stage.SIZING)
    details = refused(env, "INVALID_TRANSITION", "validation_invalid")
    assert [s["stage"] for s in details["stages"]] == ["devices", "routing"]


def test_validation_of_another_payload_is_refused(env):  # noqa: F811
    env.runners[Stage.PANELS].bad_hash = True
    run_through(env, Stage.SIZING)
    refused(env, "STALE_SOURCE", "validation_hash_mismatch")


def test_running_stage_is_refused(ready):
    ready.revisions.set_stage_status(ready.pid, Stage.ROUTING, "running", expected="in_review")
    assert refused(ready, "INVALID_TRANSITION", "stage_busy")["stage"] == "routing"


def test_incomplete_bundle_is_rejected_before_the_database(ready):
    request = finalize_request(ready).model_dump(mode="json")
    del request["bundle"]["sizing"]
    with pytest.raises(ValidationError):
        type(finalize_request(ready)).model_validate(request)


def test_unconfirmed_warnings_need_an_explicit_tick(ready):
    row = ready.client.tables["design_revisions"][-1]
    row["validation"]["issues"] = [
        {"code": "PLAYBOOK_UNVERIFIED", "severity": "warning", "message": "chưa duyệt"},
        {"code": "SELECTIVITY_NOT_MET", "severity": "warning", "message": "chọn lọc"},
    ]
    assert ready.orch.bundle(ready.pid)["stages"][-1]["confirm"] == ["PLAYBOOK_UNVERIFIED"]
    details = refused(ready, "INVALID_TRANSITION", "warnings_not_acknowledged")
    assert details["codes"] == ["PLAYBOOK_UNVERIFIED"]
    view = finalize(ready, finalize_request(ready, acknowledged=["PLAYBOOK_UNVERIFIED"]))
    assert view["approval"]["acknowledged"] == ["PLAYBOOK_UNVERIFIED"]


def test_interrupted_ifc_writing_resumes_with_the_same_result(ready):
    ready.appliers[Stage.PANELS].fail_times = 1  # OSError: đứt giữa lúc ghi
    request = finalize_request(ready)
    with pytest.raises(OSError):
        finalize(ready, request)
    assert statuses(ready) == ["applying"] * 4
    view = ready.orch.state_view(ready.pid)
    assert view["approval"]["status"] == "applying" and view["last_error"]["stage"] == "panels"
    assert all(s["approved_version"] is None for s in view["stages"] if s["stage"] in DESIGN_STAGES)
    with pytest.raises(TransitionError):
        edit_devices(ready)
    # Tải lại trang nên mất request_id cũ: cùng bộ thì vẫn chạy tiếp lượt đó.
    again = finalize(ready)
    assert again["approval"]["approval_id"] == view["approval"]["approval_id"]
    assert again["approval"]["status"] == "applied" and statuses(ready) == ["approved"] * 4
    assert len(ready.client.tables["artifacts"]) == 4
    assert len(ready.client.tables["design_approvals"]) == 1
    calls = ready.appliers[Stage.SIZING].calls
    finalize(ready, request)  # bấm lại sau khi xong: không ghi lần nữa
    assert ready.appliers[Stage.SIZING].calls == calls


def test_an_error_that_would_repeat_gives_the_drafts_back(ready):
    def fail(*_):
        raise StoreConflict(ErrorCode.PANEL_LOCATION_INVALID, "Tủ chưa có vị trí")

    keep = ready.appliers[Stage.PANELS].apply
    ready.appliers[Stage.PANELS].apply = fail
    with pytest.raises(StoreConflict, match="chưa có vị trí"):
        finalize(ready)
    view = ready.orch.state_view(ready.pid)
    assert statuses(ready) == ["in_review"] * 4 and view["approval"]["status"] == "failed"
    assert view["last_error"]["code"] == "PANEL_LOCATION_INVALID"
    assert {r["review_status"] for r in ready.client.tables["design_revisions"]} == {
        "pending_review"
    }
    edit_devices(ready)  # không bị khóa
    ready.appliers[Stage.PANELS].apply = keep
    for stage in DESIGN_STAGES[1:]:
        run(ready.orch.reconcile(ready.pid, stage))
    assert finalize(ready)["approval"]["status"] == "applied"


def test_export_reads_the_approved_bundle_not_the_draft(ready):
    with pytest.raises(TransitionError) as early:
        run(ready.orch.export(ready.pid))
    assert early.value.details["reason"] == "not_finalized"
    assert status(ready, Stage.EXPORT) == "not_started"
    approved = finalize(ready)["approval"]
    edit_devices(ready)
    after = ready.orch.state_view(ready.pid)
    assert after["approval"] == approved  # sửa sau duyệt không đổi bộ đã duyệt
    assert statuses(ready) == ["in_review", "stale", "stale", "stale"]
    run(ready.orch.export(ready.pid))
    assert ready.exported == [ready.pid] and status(ready, Stage.EXPORT) == "approved"


def test_export_becomes_outdated_only_when_a_newer_bundle_is_approved(ready):
    finalize(ready)
    pinned = {s: ready.revisions.latest(ready.pid, s) for s in DESIGN_STAGES}

    def exporter(pid):
        row = save_revision(ready.revisions, pid, Stage.EXPORT)
        assert [r["version"] for r in row["source_refs"]["upstream"]] == [
            r["version"] for r in pinned.values()
        ]
        return {"export_id": "x"}

    ready.orch.exporter = exporter
    run(ready.orch.export(ready.pid))
    assert status(ready, Stage.EXPORT) == "approved"
    edit_devices(ready)
    assert status(ready, Stage.EXPORT) == "approved"  # hồ sơ vẫn đúng với bộ đã duyệt
    for stage in DESIGN_STAGES[1:]:
        run(ready.orch.reconcile(ready.pid, stage))
    finalize(ready)
    assert status(ready, Stage.EXPORT) == "stale"


def test_request_id_cannot_name_another_bundle(ready):
    first = finalize_request(ready)
    finalize(ready, first)
    edit_devices(ready)
    for stage in DESIGN_STAGES[1:]:
        run(ready.orch.reconcile(ready.pid, stage))
    with pytest.raises(StoreConflict) as reused:
        finalize(ready, finalize_request(ready, request_id=first.request_id))
    assert reused.value.details["reason"] == "request_id_reused"
    finalize(ready, finalize_request(ready, request_id=uuid.uuid4()))
    assert len(ready.client.tables["design_approvals"]) == 2
