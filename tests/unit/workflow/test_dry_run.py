"""M41 — tính thử trên lớp tạm: không ghi gì, áp dụng cho đúng kết quả đã tính (fake Supabase)."""

from __future__ import annotations

import copy

import pytest

from contracts.common import Issue, Stage
from contracts.dry_run import StageOperations
from database.errors import StoreConflict, VersionConflict
from tests.unit.workflow.test_pipeline_transitions import env, run, save_revision  # noqa: F401
from tests.unit.workflow.test_recompute import flow, versions, where  # noqa: F401
from workflow.dry_run import DryRunner, compare_issues, compare_metrics
from workflow.orchestrator import RunOutcome
from workflow.pipeline import DESIGN_STAGES, TransitionError


class PinRunner:
    """Bản tính lại chỉ phụ thuộc thiết bị hiện tại, như engine thật."""

    def __init__(self, revisions):
        self.revisions, self.playbooks = revisions, []
        self.during = None

    async def run(self, context):
        self.playbooks.append(context.playbook_revision)
        if self.during is not None:
            self.during()
        devices = self.revisions.latest(context.project_id, Stage.DEVICES)["payload"]["devices"]
        save_revision(
            self.revisions,
            context.project_id,
            context.stage,
            payload={"x": [d["x"] for d in devices]},
        )
        return RunOutcome()


@pytest.fixture
def trial(flow):  # noqa: F811
    flow.runner = PinRunner(flow.revisions)
    for stage in DESIGN_STAGES[1:]:
        flow.orch.runners[stage] = flow.runner
    flow.dry = DryRunner(flow.orch)
    return flow


def plan(x: float, key: str = "a", stage: Stage = Stage.DEVICES) -> list[StageOperations]:
    op = {"op": "set", "entity_type": "device", "entity_id": key, "path": "x", "value": x,
          "reason": "thử vị trí"}  # fmt: skip
    return [StageOperations.model_validate({"stage": stage, "operations": [op]})]


def test_dry_run_writes_nothing_and_apply_gives_the_same_result(trial):
    before = copy.deepcopy(trial.client.tables)
    trial.client.rpc_calls.clear()
    tried = run(trial.dry.dry_run(trial.pid, plan(1.5)))
    assert trial.client.rpc_calls == [] and trial.client.tables == before
    assert tried.feasible and tried.base == dict.fromkeys(DESIGN_STAGES, 1)
    assert [c.entity_id for c in tried.changes if c.cause == "direct"] == ["a"]
    assert set(trial.runner.playbooks) == {"c" * 64}  # playbook đã ghim trong bản nháp
    again = run(trial.dry.dry_run(trial.pid, plan(1.5)))
    assert again.result_hash == tried.result_hash
    assert run(trial.dry.dry_run(trial.pid, plan(1.6))).result_hash != tried.result_hash

    done = run(trial.dry.apply(trial.pid, plan(1.5), expected_hash=tried.result_hash))
    assert done.result == tried and done.change_set is not None
    assert (done.change_set.actor, done.change_set.basis) == ("agent", "proposal")
    assert where(trial) == {"a": 1.5, "b": 2.0} and versions(trial) == [2, 2, 2, 2]
    assert trial.orch.bundle(trial.pid)["consistent"]
    assert len(trial.orch.changes.list(trial.pid)) == 1  # sửa và tính lại chung một đợt
    # một đợt nên hoàn tác một lần là trở lại hết
    run(trial.orch.undo_changes(trial.pid, done.change_set.change_set_id))
    assert where(trial) == {"a": 1.0, "b": 2.0}


def test_apply_saves_nothing_when_the_result_is_not_the_one_shown(trial):
    done = run(trial.dry.apply(trial.pid, plan(1.5), expected_hash="0" * 64))
    assert done.change_set is None and done.result.result_hash != "0" * 64
    assert versions(trial) == [1, 1, 1, 1] and trial.orch.changes.list(trial.pid) == []


def test_apply_refuses_a_draft_edited_while_it_was_computing(trial):
    edited = []

    def engineer_edits():
        if not edited:
            edited.append(1)
            for row in trial.client.tables["stage_states"]:
                if row["stage"] == "panels" and row["project_id"] == trial.pid:
                    row["draft_version"] = 9

    trial.runner.during = engineer_edits
    with pytest.raises(VersionConflict):
        run(trial.dry.apply(trial.pid, plan(1.5)))
    assert trial.orch.changes.list(trial.pid) == []


def test_a_refused_operation_is_an_infeasible_plan_not_a_crash(trial):
    def locked(*_args, **_kwargs):
        raise StoreConflict("LOCK_CONFLICT", "Trường đã khóa")

    trial.editor.modify = locked
    tried = run(trial.dry.dry_run(trial.pid, plan(1.5)))
    assert not tried.feasible and tried.result_hash is None
    assert [i.code for i in tried.new_issues] == ["LOCK_CONFLICT"]
    assert run(trial.dry.apply(trial.pid, plan(1.5))).change_set is None

    def outside(*_args, **_kwargs):
        raise ValueError("Điểm nằm ngoài phòng")

    trial.editor.modify = outside
    tried = run(trial.dry.dry_run(trial.pid, plan(1.5)))
    assert [(i.code, i.message) for i in tried.new_issues] == [
        ("INVALID_TOOL_CALL", "Điểm nằm ngoài phòng")
    ]

    def broken(*_args, **_kwargs):
        raise RuntimeError("hỏng")

    trial.editor.modify = broken
    with pytest.raises(RuntimeError):  # lỗi chương trình không được giả làm "không khả thi"
        run(trial.dry.dry_run(trial.pid, plan(1.5)))


def test_dry_run_needs_an_up_to_date_and_idle_design(trial):
    trial.revisions.set_stage_status(trial.pid, Stage.SIZING, "running", expected="in_review")
    with pytest.raises(TransitionError) as busy:
        run(trial.dry.dry_run(trial.pid, plan(1.5)))
    assert busy.value.details["reason"] == "stage_busy"
    trial.revisions.set_stage_status(trial.pid, Stage.SIZING, "in_review", expected="running")
    save_revision(trial.revisions, trial.pid, Stage.DEVICES)
    with pytest.raises(TransitionError) as old:
        run(trial.dry.dry_run(trial.pid, plan(1.5)))
    assert old.value.details["reason"] == "needs_update"


def issue(code, entity="c1", kind="circuit", severity="error", message="ΔU 5,1 %"):
    return Issue(code=code, severity=severity, message=message, entity_type=kind, entity_id=entity)


def rows(issues=(), length=10.0, drop=2.0, owner="c1"):
    report = {"issues": [i.model_dump(mode="json") for i in issues]}
    route = {"owner_type": "circuit", "owner_id": owner, "length_total_m": length}
    line = {"owner_type": "circuit", "owner_id": owner, "voltage_drop": {"du_total_pct": drop}}
    circuit = {"circuit_id": "c1", "name": "Ổ cắm bếp"}
    return {
        Stage.PANELS: {"payload": {"circuits": [circuit]}, "validation": {"issues": []}},
        Stage.ROUTING: {"payload": {"routes": [route]}, "validation": {"issues": []}},
        Stage.SIZING: {"payload": {"lines": [line]}, "validation": report},
    }


def test_issue_comparison_ignores_changed_numbers_and_unstable_containment_ids():
    old = [issue("DU"), issue("FILL", "k1", "containment"), issue("GONE")]
    new = [issue("DU", message="ΔU 5,3 %"), issue("FILL", "k9", "containment"), issue("NEW")]
    added, resolved = compare_issues(rows(old), rows([*new, issue("DU")]))
    assert [i.code for i in added] == ["NEW", "DU"] or [i.code for i in added] == ["DU", "NEW"]
    assert [i.code for i in resolved] == ["GONE"]


def test_metrics_name_the_circuit_that_changed():
    found = compare_metrics(rows([issue("DU")]), rows(length=8.0, drop=1.5))
    system = {m.key: (m.before, m.after) for m in found if m.entity_id is None}
    assert system == {
        "cable_length_m": (10.0, 8.0),
        "voltage_drop_pct": (2.0, 1.5),
        "error_count": (1, 0),
        "warning_count": (0, 0),
    }
    own = [(m.key, m.label, m.before, m.after) for m in found if m.entity_id == "c1"]
    assert own == [
        ("cable_length_m", "Ổ cắm bếp", 10.0, 8.0),
        ("voltage_drop_pct", "Ổ cắm bếp", 2.0, 1.5),
    ]
    assert not [m for m in compare_metrics(rows(), rows()) if m.entity_id]
