"""F005 — bảng transition §3.4, derive_phase và Orchestrator trên fake Supabase (không mạng)."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from contracts.common import (
    ErrorCode,
    RevisionDiff,
    RevisionRef,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from database.errors import StoreConflict
from database.event_store import EventStore
from database.project_store import ProjectStore
from database.proposal_store import ProposalStore
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from tests.fakes.fake_supabase import FakeSupabase
from workflow.orchestrator import Orchestrator, RunOutcome
from workflow.pipeline import (
    DESIGN_STAGES,
    TRANSITIONS,
    UPSTREAM,
    Action,
    Phase,
    StageStatus,
    TransitionError,
    check_transition,
    derive_phase,
    source_status,
)

FILE_ID = str(uuid.uuid4())


def run(coro):
    return asyncio.run(coro)


def save_revision(revisions, project_id, stage, *, valid=True, bad_hash=False, payload=None):
    payload = payload or {"stage": str(stage), "n": uuid.uuid4().hex}
    latest = revisions.latest(project_id, stage)
    # Nguồn thật như runner của từng stage: model hiện tại và bản nháp hiện tại của stage trước.
    state = ProjectStore(revisions.client).get_state(project_id)
    rows = [(s, revisions.latest(project_id, s)) for s in UPSTREAM.get(stage, ())]
    refs = SourceRefs(
        project_id=project_id,
        architecture_file_id=FILE_ID,
        model_revision=state.model_revision,
        questionnaire_revision=state.questionnaire_revision,
        playbook_revision="c" * 64,
        upstream=[
            RevisionRef(
                stage=s,
                plan_id=row["plan_id"],
                version=row["version"],
                payload_hash=row["payload_hash"],
            )
            for s, row in rows
            if row is not None
        ],
    )
    row = revision_to_row(
        request_id=uuid.uuid4().hex,
        payload=payload,
        schema_version=1,
        source_refs=refs,
        validation=ValidationReport(
            valid=valid,
            validated_payload_hash="d" * 64 if bad_hash else canonical_hash(payload),
        ),
        diff=RevisionDiff(base_version=latest["version"] if latest else None),
        created_by="agent",
    )
    return revisions.save(project_id, stage, row, latest["version"] if latest else None)["row"]


class FakeRunner:
    def __init__(self, revisions, *, save=True, valid=True, bad_hash=False, error=None):
        self.revisions, self.save, self.valid, self.bad_hash = revisions, save, valid, bad_hash
        self.error = error
        self.calls: list[SimpleNamespace] = []
        self.started: asyncio.Event | None = None
        self.block: asyncio.Event | None = None

    async def run(self, context):
        self.calls.append(context)
        if self.save:
            save_revision(
                self.revisions,
                context.project_id,
                context.stage,
                valid=self.valid,
                bad_hash=self.bad_hash,
            )
        if self.block is not None:
            self.started.set()
            await self.block.wait()
        if self.error is not None:
            raise self.error
        return RunOutcome(text=f"done {context.stage}")


class FakeApplier:
    def __init__(self, fail_times=0):
        self.fail_times, self.calls = fail_times, 0

    def apply(self, project_id, stage, revision, reviewer):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise OSError("giả lập crash khi ghi layer IFC")
        return [{"kind": "ifc_layer", "file_id": FILE_ID}]


class FakeEditor:
    def __init__(self, revisions):
        self.revisions = revisions

    def modify(self, project_id, stage, plan_id, version, operations, actor):
        return save_revision(self.revisions, project_id, stage, payload={"ops": list(operations)})


class KeepSources(FakeEditor):
    """Editor thật giữ nguồn đã ghim của bản nháp đang sửa."""

    def modify(self, project_id, stage, plan_id, version, operations, actor):
        source = self.revisions.get(project_id, stage, version)
        payload = {**source["payload"], "edited": version}
        row = {
            **{k: source[k] for k in ("schema_version", "source_refs", "validation")},
            "request_id": uuid.uuid4().hex,
            "payload": payload,
            "payload_hash": canonical_hash(payload),
            "diff": {},
            "created_by": actor,
        }
        return self.revisions.save(project_id, stage, row, version)["row"]


def edit_devices(env):
    latest = env.revisions.latest(env.pid, Stage.DEVICES)
    return run(
        env.orch.modify_draft(
            env.pid, Stage.DEVICES, latest["plan_id"], latest["version"], [{"op": "set"}]
        )
    )


@pytest.fixture
def env():
    client = FakeSupabase()
    projects, revisions = ProjectStore(client), RevisionStore(client)
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    projects.create_state(project_id, architecture_file_id=FILE_ID, model_revision="m1")
    runners = {stage: FakeRunner(revisions) for stage in list(Stage)[1:5]}
    appliers = {stage: FakeApplier() for stage in list(Stage)[1:5]}
    exported: list[str] = []
    orchestrator = Orchestrator(
        projects,
        revisions,
        events=EventStore(client),
        proposals=ProposalStore(client),
        runners=runners,
        appliers=appliers,
        editors={Stage.DEVICES: FakeEditor(revisions)},
        exporter=lambda pid: exported.append(pid) or [],
        questionnaire_source=lambda pid: 1,
    )
    orchestrator.sync_questionnaire(project_id)
    return SimpleNamespace(
        client=client,
        projects=projects,
        revisions=revisions,
        pid=project_id,
        orch=orchestrator,
        runners=runners,
        appliers=appliers,
        exported=exported,
    )


def status(env, stage):
    return env.revisions.stage_state(env.pid, stage).status


def approve_latest(env, stage):
    latest = env.revisions.latest(env.pid, stage)
    return run(env.orch.approve(env.pid, stage, latest["plan_id"], latest["version"], "eng"))


def approve_through(env, last):
    for stage in (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING):
        if status(env, stage) != "approved":
            if status(env, stage) != "in_review":
                run(env.orch.run_stage(env.pid, stage, "go"))
            approve_latest(env, stage)
        if stage == last:
            return


# --- derive_phase --------------------------------------------------------------


def states_of(**statuses):
    return {
        stage: SimpleNamespace(status=statuses.get(str(stage), "not_started")) for stage in Stage
    }


def test_derive_phase_examples():
    assert derive_phase(states_of()) is Phase.IFC_LOADED
    assert derive_phase(states_of(questionnaire="approved")) is Phase.QUESTIONNAIRE
    assert (
        derive_phase(states_of(questionnaire="approved", devices="running"))
        is Phase.PLACING_DEVICES
    )
    assert (
        derive_phase(states_of(questionnaire="approved", devices="in_review"))
        is Phase.REVIEW_DEVICES
    )
    assert (
        derive_phase(states_of(questionnaire="approved", devices="applying"))
        is Phase.APPLYING_DEVICES
    )
    assert (
        derive_phase(states_of(questionnaire="approved", devices="approved"))
        is Phase.DEVICES_APPROVED
    )
    done = {s: "approved" for s in ("questionnaire", "devices", "panels", "routing")}
    assert derive_phase(states_of(**done, sizing="applying")) is Phase.APPLYING_DESIGN
    assert derive_phase(states_of(**done, sizing="approved")) is Phase.DESIGN_APPROVED
    assert derive_phase(states_of(**done, sizing="approved", export="running")) is Phase.EXPORTING
    assert derive_phase(states_of(**{str(s): "approved" for s in Stage})) is Phase.EXPORTED
    # Stage sớm nhất chưa duyệt quyết định phase (panels stale dù routing đã duyệt).
    assert (
        derive_phase(states_of(questionnaire="approved", devices="approved", panels="stale"))
        is Phase.PLACING_PANELS
    )


def test_every_action_has_a_rule():
    assert set(TRANSITIONS) == set(Action)


# --- run_stage -----------------------------------------------------------------


def test_run_stage_positive_enters_review(env):
    result = run(env.orch.run_stage(env.pid, Stage.DEVICES, "đặt thiết bị"))
    assert status(env, Stage.DEVICES) == "in_review"
    assert result["state"]["phase"] == Phase.REVIEW_DEVICES
    assert result["state"]["last_error"] is None
    events = env.client.tables["pipeline_events"]
    assert [e["type"] for e in events] == ["stage_status", "done"]


def test_run_stage_negative_upstream_has_no_draft(env):
    with pytest.raises(TransitionError) as info:
        run(env.orch.run_stage(env.pid, Stage.PANELS, "x"))
    assert info.value.code == ErrorCode.INVALID_TRANSITION
    assert info.value.details["reason"] == "upstream_missing"
    assert info.value.details["stages"] == ["devices"]
    assert status(env, Stage.PANELS) == "not_started"


def test_four_stages_run_without_any_approval(env):
    for stage in DESIGN_STAGES:
        run(env.orch.run_stage(env.pid, stage, "go"))
    assert [status(env, s) for s in DESIGN_STAGES] == ["in_review"] * 4
    assert all(
        env.revisions.stage_state(env.pid, s).approved_version is None for s in DESIGN_STAGES
    )


def test_rerun_after_approval_makes_a_new_draft_and_keeps_the_approved_one(env):
    approve_through(env, Stage.DEVICES)
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    state = env.revisions.stage_state(env.pid, Stage.DEVICES)
    assert (state.status, state.draft_version, state.approved_version) == ("in_review", 2, 1)
    assert env.revisions.get(env.pid, Stage.DEVICES, 1)["review_status"] == "approved"


def test_editing_an_early_stage_marks_every_later_stage_stale(env):
    for stage in DESIGN_STAGES:
        run(env.orch.run_stage(env.pid, stage, "go"))
    edit_devices(env)
    assert [status(env, s) for s in DESIGN_STAGES] == ["in_review", "stale", "stale", "stale"]
    reason = {s: env.revisions.stage_state(env.pid, s).stale_reason for s in DESIGN_STAGES}
    assert reason[Stage.PANELS] == {"changed_stage": "devices", "version": 2}
    assert reason[Stage.SIZING]["changed_stage"] == "panels" and reason[Stage.SIZING]["indirect"]

    # Bản "cần cập nhật" vẫn sửa được, và vẫn là "cần cập nhật" vì còn ghim devices cũ.
    env.orch.editors[Stage.PANELS] = KeepSources(env.revisions)
    latest = env.revisions.latest(env.pid, Stage.PANELS)
    run(env.orch.modify_draft(env.pid, Stage.PANELS, latest["plan_id"], 1, []))
    assert (status(env, Stage.PANELS), env.revisions.latest(env.pid, Stage.PANELS)["version"]) == (
        "stale",
        2,
    )
    # Chạy lại theo thứ tự xuôi: từng stage khớp lại, không stage nào được duyệt.
    for stage in DESIGN_STAGES[1:]:
        run(env.orch.reconcile(env.pid, stage))
        assert status(env, stage) == "in_review"
        assert env.revisions.stage_state(env.pid, stage).stale_reason is None


def test_editing_an_approved_stage_reopens_only_the_draft(env):
    approve_through(env, Stage.PANELS)
    edit_devices(env)
    assert status(env, Stage.DEVICES) == "in_review" and status(env, Stage.PANELS) == "stale"
    assert env.revisions.get(env.pid, Stage.DEVICES, 1)["review_status"] == "approved"


def test_a_later_stage_waits_while_an_earlier_one_runs(env):
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "running", expected="in_review")
    with pytest.raises(TransitionError) as info:
        run(env.orch.run_stage(env.pid, Stage.PANELS, "x"))
    assert info.value.details["reason"] == "upstream_busy"


def test_source_status_covers_every_single_mismatch():
    states = {s: SimpleNamespace(status="in_review", draft_version=3) for s in Stage}

    def pins(**over):
        result = {}
        for stage in DESIGN_STAGES:
            result[stage] = {
                "model_revision": "m",
                "questionnaire_revision": 1,
                "upstream": [
                    {"stage": str(s), "version": over.get(f"{stage}_{s}", 3)}
                    for s in UPSTREAM[stage]
                ],
            }
        return result

    def outdated(sources):
        found = source_status(states, sources, model_revision="m", questionnaire_revision=1)
        assert set(found) == set(sources)
        return [str(s) for s, reason in found.items() if reason is not None]

    assert outdated(pins()) == []
    assert outdated(pins(panels_devices=2)) == ["panels", "routing", "sizing"]
    assert outdated(pins(routing_devices=2)) == ["routing", "sizing"]
    assert outdated(pins(routing_panels=2)) == ["routing", "sizing"]
    assert outdated(pins(sizing_panels=2)) == outdated(pins(sizing_routing=2)) == ["sizing"]
    for key, value in (("model_revision", "cũ"), ("questionnaire_revision", 0)):
        sources = pins()
        sources[Stage.ROUTING][key] = value
        assert outdated(sources) == ["routing", "sizing"]
    # Revision cũ không ghi đủ nguồn: không kết luận, không đổi trạng thái đang có.
    sources = pins()
    sources[Stage.PANELS]["upstream"] = []
    found = source_status(states, sources, model_revision="m", questionnaire_revision=1)
    assert Stage.PANELS not in found and found[Stage.SIZING] is None


def test_run_stage_negative_without_questionnaire():
    client = FakeSupabase()
    projects, revisions = ProjectStore(client), RevisionStore(client)
    pid = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    projects.create_state(pid, architecture_file_id=FILE_ID, model_revision="m1")
    orch = Orchestrator(projects, revisions, runners={Stage.DEVICES: FakeRunner(revisions)})
    with pytest.raises(TransitionError):
        run(orch.run_stage(pid, Stage.DEVICES, "x"))


def test_run_without_draft_does_not_enter_review(env):
    env.runners[Stage.DEVICES].save = False
    result = run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    assert status(env, Stage.DEVICES) == "not_started"
    assert result["state"]["last_error"] == {"code": "NO_DRAFT_SAVED", "stage": "devices"}
    assert result["state"]["phase"] == Phase.QUESTIONNAIRE


def test_runner_failure_restores_previous_status(env):
    env.runners[Stage.DEVICES].save = False
    env.runners[Stage.DEVICES].error = RuntimeError("LLM provider down")
    with pytest.raises(RuntimeError):
        run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    assert status(env, Stage.DEVICES) == "not_started"
    assert env.projects.get_state(env.pid).last_error == {
        "code": "TOOL_FAILED",
        "stage": "devices",
        "message": "RuntimeError (xem log backend)",  # lỗi không mã: không lộ thông điệp nội bộ
    }


def test_runner_failure_after_saving_keeps_draft_in_review(env):
    env.runners[Stage.DEVICES].error = RuntimeError("budget exhausted")
    with pytest.raises(RuntimeError):
        run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    assert status(env, Stage.DEVICES) == "in_review"


# --- modify_draft --------------------------------------------------------------


def test_modify_draft_positive_creates_new_version(env):
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    draft = env.revisions.latest(env.pid, Stage.DEVICES)
    ops = [{"op": "set", "entity_type": "device", "entity_id": "d1", "reason": "dời ổ cắm"}]
    saved = run(env.orch.modify_draft(env.pid, Stage.DEVICES, draft["plan_id"], 1, ops))
    assert saved["version"] == 2
    assert status(env, Stage.DEVICES) == "in_review"


def test_modify_draft_negative_wrong_version(env):
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    draft = env.revisions.latest(env.pid, Stage.DEVICES)
    with pytest.raises(TransitionError) as info:
        run(env.orch.modify_draft(env.pid, Stage.DEVICES, draft["plan_id"], 7, []))
    assert info.value.code == ErrorCode.VERSION_CONFLICT


def test_modify_draft_negative_not_in_review(env):
    with pytest.raises(TransitionError, match="not_started"):
        run(env.orch.modify_draft(env.pid, Stage.DEVICES, str(uuid.uuid4()), 1, []))


# --- approve -------------------------------------------------------------------


def test_approve_positive(env):
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    view = approve_latest(env, Stage.DEVICES)
    assert view["phase"] == Phase.DEVICES_APPROVED
    assert status(env, Stage.DEVICES) == "approved"
    assert env.appliers[Stage.DEVICES].calls == 1
    assert env.revisions.latest(env.pid, Stage.DEVICES)["applied_at"]


def test_approve_rejects_invalid_validation(env):
    env.runners[Stage.DEVICES].valid = False
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    with pytest.raises(StoreConflict) as info:
        approve_latest(env, Stage.DEVICES)
    assert info.value.details["reason"] == "validation_invalid"
    assert status(env, Stage.DEVICES) == "in_review"
    assert env.appliers[Stage.DEVICES].calls == 0


def test_approve_rejects_hash_mismatch(env):
    env.runners[Stage.DEVICES].bad_hash = True
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    with pytest.raises(StoreConflict) as info:
        approve_latest(env, Stage.DEVICES)
    assert info.value.code == ErrorCode.STALE_SOURCE


def test_approve_rejects_non_latest_version(env):
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "y"))
    latest = env.revisions.latest(env.pid, Stage.DEVICES)
    with pytest.raises(TransitionError) as info:
        run(env.orch.approve(env.pid, Stage.DEVICES, latest["plan_id"], 1, "eng"))
    assert info.value.code == ErrorCode.VERSION_CONFLICT
    assert status(env, Stage.DEVICES) == "in_review"


def test_approve_negative_when_not_in_review(env):
    with pytest.raises(TransitionError):
        run(env.orch.approve(env.pid, Stage.DEVICES, str(uuid.uuid4()), 1, "eng"))


def test_approve_after_crash_in_applying_is_idempotent(env):
    env.appliers[Stage.DEVICES].fail_times = 1
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    with pytest.raises(OSError):
        approve_latest(env, Stage.DEVICES)
    assert status(env, Stage.DEVICES) == "applying"
    assert env.projects.get_state(env.pid).phase == Phase.APPLYING_DEVICES
    view = approve_latest(env, Stage.DEVICES)  # gọi lại sau "crash"
    assert view["phase"] == Phase.DEVICES_APPROVED
    assert env.appliers[Stage.DEVICES].calls == 2
    assert len(env.client.tables["design_revisions"]) == 1
    assert len(env.client.tables["artifacts"]) == 1


def test_approve_routing_triggers_sizing_run(env):
    approve_through(env, Stage.PANELS)
    run(env.orch.run_stage(env.pid, Stage.ROUTING, "tuyến"))
    view = approve_latest(env, Stage.ROUTING)
    assert status(env, Stage.ROUTING) == "approved"
    assert len(env.runners[Stage.SIZING].calls) == 1
    assert status(env, Stage.SIZING) == "in_review"
    assert view["phase"] == Phase.REVIEW_SIZING


# --- reopen --------------------------------------------------------------------


def test_reopen_positive_marks_downstream_stale(env):
    approve_through(env, Stage.PANELS)
    view = run(env.orch.reopen(env.pid, Stage.DEVICES, reason="thêm ổ cắm"))
    assert status(env, Stage.DEVICES) == "in_review"
    assert status(env, Stage.PANELS) == "stale"
    assert status(env, Stage.ROUTING) == "not_started"  # chưa từng duyệt
    assert view["phase"] == Phase.REVIEW_DEVICES
    assert env.revisions.latest(env.pid, Stage.DEVICES)["restored_from"]["version"] == 1


def test_reopen_negative_never_approved(env):
    with pytest.raises(TransitionError) as info:
        run(env.orch.reopen(env.pid, Stage.PANELS))
    assert info.value.details["reason"] == "never_approved"


# --- reconcile -----------------------------------------------------------------


def test_reconcile_positive_after_upstream_reapproved(env):
    approve_through(env, Stage.PANELS)
    run(env.orch.reopen(env.pid, Stage.DEVICES))
    assert status(env, Stage.PANELS) == "stale"
    # F018 (§5.4): duyệt lại devices → Orchestrator tự đối soát panels đang STALE.
    approve_latest(env, Stage.DEVICES)
    assert status(env, Stage.PANELS) == "in_review"
    assert env.runners[Stage.PANELS].calls[-1].reconcile is True


def test_reconcile_negative_not_stale(env):
    approve_through(env, Stage.DEVICES)
    with pytest.raises(TransitionError):
        run(env.orch.reconcile(env.pid, Stage.PANELS))


def test_reconcile_does_not_wait_for_upstream_approval(env):
    approve_through(env, Stage.PANELS)
    run(env.orch.reopen(env.pid, Stage.DEVICES))
    run(env.orch.reconcile(env.pid, Stage.PANELS))
    assert (status(env, Stage.DEVICES), status(env, Stage.PANELS)) == ("in_review", "in_review")


# --- accept_proposal -----------------------------------------------------------


def make_proposal(env, target=Stage.DEVICES):
    return ProposalStore(env.client).create(
        env.pid,
        created_by="agent",
        source_stage=Stage.SIZING,
        target_stage=target,
        reason="Sụt áp không giải được ở mạch C3",
        evidence=[{"code": "VOLTAGE_DROP_UNRESOLVABLE"}],
        suggested_actions=["Dời tủ về phía hộp kỹ thuật"],
    )


def test_accept_proposal_positive_reopens_target(env):
    approve_through(env, Stage.PANELS)
    proposal = make_proposal(env)
    run(env.orch.accept_proposal(env.pid, proposal["id"]))
    assert status(env, Stage.DEVICES) == "in_review"
    assert status(env, Stage.PANELS) == "stale"
    assert ProposalStore(env.client).get(env.pid, proposal["id"])["status"] == "accepted"


def test_accept_proposal_negative_not_pending(env):
    approve_through(env, Stage.DEVICES)
    proposal = make_proposal(env)
    run(env.orch.accept_proposal(env.pid, proposal["id"]))
    with pytest.raises(TransitionError, match="proposal"):
        run(env.orch.accept_proposal(env.pid, proposal["id"]))


# --- export --------------------------------------------------------------------


def test_export_positive_after_sizing_approved(env):
    approve_through(env, Stage.SIZING)
    view = run(env.orch.export(env.pid))
    assert status(env, Stage.EXPORT) == "approved"
    assert view["phase"] == Phase.EXPORTED
    assert env.exported == [env.pid]


def test_export_negative_sizing_not_approved(env):
    approve_through(env, Stage.PANELS)
    with pytest.raises(TransitionError):
        run(env.orch.export(env.pid))
    assert status(env, Stage.EXPORT) == "not_started"


# --- cancel / restart ----------------------------------------------------------


def test_cancel_keeps_saved_draft_and_returns_to_review(env):
    runner = env.runners[Stage.DEVICES]

    async def scenario():
        runner.started, runner.block = asyncio.Event(), asyncio.Event()
        task = asyncio.create_task(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
        await runner.started.wait()
        assert status(env, Stage.DEVICES) == "running"
        await env.orch.cancel(env.pid, Stage.DEVICES)
        return await task

    result = run(scenario())
    assert result["cancelled"] is True
    assert status(env, Stage.DEVICES) == "in_review"
    assert result["state"]["last_error"]["code"] == "INTERRUPTED"


def test_cancel_negative_when_not_running(env):
    with pytest.raises(TransitionError):
        run(env.orch.cancel(env.pid, Stage.DEVICES))


def test_restart_running_resets_with_interrupted(env):
    # Giả lập process chết giữa RUNNING: stage kẹt running, không có task trong bộ nhớ.
    save_revision(env.revisions, env.pid, Stage.DEVICES)
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "running", expected="not_started")
    fresh = Orchestrator(env.projects, env.revisions)
    assert fresh.recover(env.pid) == [Stage.DEVICES]
    assert status(env, Stage.DEVICES) == "in_review"
    assert env.projects.get_state(env.pid).last_error["code"] == "INTERRUPTED"


def test_restart_running_without_draft_returns_to_not_started(env):
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "running", expected="not_started")
    Orchestrator(env.projects, env.revisions).recover(env.pid)
    assert status(env, Stage.DEVICES) == "not_started"


def test_check_transition_table_is_data_driven():
    states = {stage: SimpleNamespace(status="approved", approved_version=1) for stage in Stage}
    states[Stage.SIZING] = SimpleNamespace(
        status=StageStatus.IN_REVIEW,
        approved_version=None,
        draft_plan_id="p",
        draft_version=2,
        approved_plan_id=None,
    )
    check_transition(Action.APPROVE, Stage.SIZING, states, plan_id="p", version=2)
    with pytest.raises(TransitionError):
        check_transition(Action.APPROVE, Stage.SIZING, states, plan_id="p", version=1)
    with pytest.raises(TransitionError):
        check_transition(Action.EXPORT, Stage.EXPORT, states)
