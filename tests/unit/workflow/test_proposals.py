"""M42 — ``ProposalService``: tìm, hiện, đồng ý, giữ nguyên, chọn vị trí khác (fake Supabase).

Engine tìm vấn đề và engine thật có test riêng (``test_proposal_engine.py``, luồng e2e); ở đây vấn đề và
phương án là giả để thử đúng phần quyết định.
"""

from __future__ import annotations

import copy

import pytest

from contracts.common import Issue, Severity, Stage, canonical_hash
from contracts.dry_run import DryRunResult
from contracts.proposals import AlternativeInput, ProposalCandidate
from database.errors import StoreConflict
from database.proposal_store import ProposalStore
from engines.proposals.plans import Plan
from engines.proposals.problems import Problem
from tests.fakes.fake_supabase import FakeAPIError
from tests.unit.engines.panel_context import param
from tests.unit.workflow.test_dry_run import plan, trial  # noqa: F401
from tests.unit.workflow.test_pipeline_transitions import env, run  # noqa: F401
from tests.unit.workflow.test_recompute import flow, versions, where  # noqa: F401
from workflow import proposals as module
from workflow.host_tools import HostTools
from workflow.pipeline import DESIGN_STAGES, TransitionError
from workflow.proposals import MAX_PROPOSALS, ProposalService, benefit_of

LIMITS = {
    "DE_XUAT_TI_SO_VONG_TUYEN": 1.5,
    "DE_XUAT_SUT_AP_CANH_BAO_PCT": 90,
    "DE_XUAT_BAN_KINH_DOI_M": 1.5,
    "DE_XUAT_LOI_ICH_DAY_M": 2,
    "DE_XUAT_LOI_ICH_SUT_AP_PCT": 0.3,
}


def problem(key: str, level: int = 1) -> Problem:
    issue = Issue(
        code="ROUTE_DETOUR",
        severity=Severity.WARNING,
        message=f"Tuyến {key} đi vòng",
        entity_type="circuit",
        entity_id=key,
    )
    return Problem(issue, circuit_id=key, situation_hash=canonical_hash([key, level]))


def candidate(key: str) -> ProposalCandidate:
    found = problem(key)
    result = DryRunResult(
        base={"devices": 1},
        feasible=True,
        metrics=[],
        resolved_issues=[],
        new_issues=[],
        changes=[],
        result_hash="a" * 64,
    )
    return ProposalCandidate(
        problem=found.issue,
        summary=f"Dời {key}",
        target_stage=Stage.DEVICES,
        operations=plan(1.5),
        dry_run=result,
        benefit=1.0,
        situation_hash=found.situation_hash,
    )


@pytest.fixture
def desk(trial, monkeypatch):  # noqa: F811
    """``desk.problems``: vấn đề → danh sách x để thử dời thiết bị a; lợi ích lấy bằng x."""
    trial.problems = {"C1": [1.5]}
    trial.level = 1
    trial.store = ProposalStore(trial.client)
    params = [param(code, value) for code, value in LIMITS.items()]
    trial.advice = ProposalService(trial.orch, trial.store, lambda _revision: params)
    monkeypatch.setattr(module, "design_of", lambda rows: None)
    monkeypatch.setattr(module, "markers_of", lambda design, result: [])
    monkeypatch.setattr(
        module,
        "find_problems",
        lambda design, limits: [problem(k, trial.level) for k in trial.problems],
    )

    def plans(_design, found, _limits):
        return [
            Plan(f"{found.circuit_id} → {x}", Stage.DEVICES, tuple(plan(x)), 0.0)
            for x in trial.problems[found.circuit_id]
        ]

    def benefit(_problem, result, _limits):
        x = next(c for c in result.changes if c.cause == "direct").fields[0].after
        return float(x) if x < 100 else None  # từ 100: cải thiện quá nhỏ

    monkeypatch.setattr(module, "plans_for", plans)
    monkeypatch.setattr(module, "benefit_of", benefit)
    return trial


def show(desk, **kwargs):
    (found,) = run(desk.advice.find(desk.pid, created_by="agent"))
    return run(desk.advice.present(desk.pid, found.proposal_id, "Bớt dây", **kwargs))


def test_find_keeps_the_best_plan_of_each_problem_and_saves_no_draft(desk):
    desk.problems = {"C1": [1.5, 3.0], "C2": [4.0], "C3": [100.0]}
    before = copy.deepcopy(desk.client.tables["design_revisions"])
    found = run(desk.advice.find(desk.pid, created_by="agent"))
    assert [(p.summary, p.benefit, p.status) for p in found] == [
        ("C2 → 4.0", 4.0, "found"),
        ("C1 → 3.0", 3.0, "found"),
    ]
    assert desk.client.tables["design_revisions"] == before
    assert desk.store.proposals(desk.pid) == []  # chưa hiện thẻ nào

    desk.problems = {f"C{n}": [1.0 + n] for n in range(1, 9)}
    again = run(desk.advice.find(desk.pid, created_by="agent"))
    assert len(again) == MAX_PROPOSALS and again[0].benefit == 9.0
    # phương án lần trước chưa hiện thì bỏ, không để agent đưa ra số cũ
    with pytest.raises(StoreConflict):
        run(desk.advice.present(desk.pid, found[0].proposal_id, "x"))


def test_one_broken_plan_does_not_stop_the_search(desk):
    desk.problems = {"C1": [1.5], "C2": [2.5]}
    real = desk.editor.modify

    def modify(*args, **kwargs):
        if args[4][0]["value"] == 1.5:
            raise RuntimeError("hỏng")
        return real(*args, **kwargs)

    desk.editor.modify = modify
    found = run(desk.advice.find(desk.pid, created_by="agent"))
    assert [p.summary for p in found] == ["C2 → 2.5"]


def test_kept_or_shown_situation_is_not_raised_again_until_it_changes(desk):
    shown = show(desk)
    assert shown.status == "pending" and shown.explanation == "Bớt dây"
    assert run(desk.advice.find(desk.pid, created_by="agent")) == []
    kept = run(desk.advice.keep(desk.pid, shown.proposal_id))
    assert kept.result == "kept" and versions(desk) == [1, 1, 1, 1]
    assert run(desk.advice.find(desk.pid, created_by="agent")) == []
    desk.level = 2  # lệch nhiều hơn: tình hình đã đổi
    assert len(run(desk.advice.find(desk.pid, created_by="agent"))) == 1


def test_accept_applies_exactly_what_was_shown_once(desk):
    shown = show(desk)
    done = run(desk.advice.accept(desk.pid, shown.proposal_id))
    assert (done.result, done.proposal.status) == ("applied", "accepted")
    assert done.change_set.proposal_id == shown.proposal_id
    assert done.change_set.basis == "proposal"
    assert where(desk)["a"] == 1.5 and desk.orch.bundle(desk.pid)["consistent"]
    with pytest.raises(StoreConflict) as twice:
        run(desk.advice.accept(desk.pid, shown.proposal_id))
    assert twice.value.details["reason"] == "proposal_not_pending"
    with pytest.raises(StoreConflict):
        run(desk.advice.keep(desk.pid, shown.proposal_id))
    assert versions(desk) == [2, 2, 2, 2]
    assert desk.store.pending_feedback(desk.pid, Stage.DEVICES) == []  # không thành ý kiến kiểu cũ


def edit(desk, x: float, key: str = "a") -> None:
    """Sửa rồi cập nhật các stage sau, như kỹ sư làm giữa lúc thẻ đang hiện."""
    run(desk.dry.apply(desk.pid, plan(x, key)))


def test_accept_after_an_edit_applies_only_if_the_numbers_are_still_the_same(desk, monkeypatch):
    shown = show(desk)
    edit(desk, 2.5, "b")  # bản tính lại chứa cả b nên số trên thẻ vẫn như cũ với a
    before = versions(desk)
    done = run(desk.advice.accept(desk.pid, shown.proposal_id))
    assert done.result == "applied" and where(desk) == {"a": 1.5, "b": 2.5}
    assert versions(desk) == [v + 1 for v in before]


def test_accept_after_the_same_device_moved_asks_again(desk):
    shown = show(desk)
    edit(desk, 1.2)
    before = versions(desk)
    done = run(desk.advice.accept(desk.pid, shown.proposal_id))
    assert done.result == "changed" and done.change_set is None and versions(desk) == before
    assert done.proposal.status == "pending" and done.proposal.explanation is None
    assert done.proposal.dry_run.base == dict.fromkeys(DESIGN_STAGES, 2)
    old = desk.store.find(desk.pid, shown.proposal_id)
    assert (old.status, old.replaced_by) == ("replaced", done.proposal.proposal_id)
    assert [p.proposal_id for p in desk.store.proposals(desk.pid)] == [done.proposal.proposal_id]
    again = run(desk.advice.accept(desk.pid, done.proposal.proposal_id))
    assert again.result == "applied" and where(desk)["a"] == 1.5


def test_accept_of_a_plan_no_longer_possible_closes_the_card(desk):
    shown = show(desk)
    edit(desk, 2.5, "b")

    def locked(*_args, **_kwargs):
        raise StoreConflict("LOCK_CONFLICT", "Trường đã khóa")

    desk.editor.modify = locked
    done = run(desk.advice.accept(desk.pid, shown.proposal_id))
    assert (done.result, done.proposal.status) == ("outdated", "outdated")
    assert [i.code for i in done.reasons] == ["LOCK_CONFLICT"]
    assert where(desk)["a"] == 1.0


def test_accept_needs_an_up_to_date_design_and_leaves_the_card(desk):
    shown = show(desk)
    desk.revisions.set_stage_status(desk.pid, Stage.SIZING, "running", expected="in_review")
    with pytest.raises(TransitionError) as busy:
        run(desk.advice.accept(desk.pid, shown.proposal_id))
    assert busy.value.details["reason"] == "stage_busy"
    assert desk.store.find(desk.pid, shown.proposal_id).status == "pending"


def test_another_position_only_applies_to_a_move(desk):
    shown = show(desk)
    with pytest.raises(TransitionError) as refused:
        run(desk.advice.alternative(desk.pid, shown.proposal_id, AlternativeInput(x_m=1, y_m=2)))
    assert refused.value.details["reason"] == "not_a_move"
    assert desk.store.find(desk.pid, shown.proposal_id).status == "pending"


def test_missing_threshold_is_reported_not_guessed(desk):
    desk.advice = ProposalService(desk.orch, desk.store, lambda _revision: [])
    with pytest.raises(TransitionError) as blocked:
        run(desk.advice.find(desk.pid, created_by="agent"))
    assert blocked.value.code == "PLAYBOOK_MISSING_DATA"
    assert {m["entity_id"] for m in blocked.value.details["missing"]} == set(LIMITS)
    assert desk.store.list(desk.pid) == []


def test_the_plan_of_a_card_cannot_be_rewritten(desk):
    shown = show(desk)
    table = desk.client.table("change_proposals")
    with pytest.raises(FakeAPIError):
        table.update({"candidate": {}}).eq("id", shown.proposal_id).execute()


def test_no_agent_tool_can_decide_a_proposal():
    names = {n for n in dir(HostTools) if n.startswith("proposal_")}
    assert names == {"proposal_find", "proposal_present"}


def test_benefit_needs_the_threshold_or_a_solved_error():
    from engines.proposals.problems import Thresholds

    limits = Thresholds(1.5, 90, 1.5, 2, 0.3)

    def result(metrics=(), resolved=()):
        base = candidate("C1").dry_run
        return DryRunResult.model_validate(
            {**base.model_dump(), "metrics": list(metrics), "resolved_issues": list(resolved)}
        )

    def cable(before, after):
        return {"key": "cable_length_m", "entity_id": None, "before": before, "after": after}

    def drop(before, after):
        return {"key": "voltage_drop_pct", "entity_id": "C1", "before": before, "after": after}

    detour = problem("C1")
    assert benefit_of(detour, result([cable(10, 8.1)]), limits) is None
    assert benefit_of(detour, result([cable(10, 8)]), limits) == 1.0
    volt = Problem(detour.issue.model_copy(update={"code": "VOLTAGE_DROP_NEAR_LIMIT"}), "C1")
    assert benefit_of(volt, result([cable(10, 5), drop(4.9, 4.7)]), limits) is None
    assert benefit_of(volt, result([cable(10, 15), drop(4.9, 4.3)]), limits) == 2.0
    broken = Issue(code="NO_ROUTE", severity="error", message="x", entity_id="C1")
    lost = Problem(broken, "C1")
    assert benefit_of(lost, result([cable(10, 5)]), limits) is None
    assert benefit_of(lost, result([cable(10, 15)], [broken]), limits) == 100.0


def test_an_unrelated_change_in_the_system_total_does_not_ask_again():
    from workflow.proposals import same_effect

    def result(before, after, own=8.0):
        base = candidate("C1").dry_run.model_dump()
        metrics = [
            {"key": "cable_length_m", "entity_id": None, "before": before, "after": after},
            {"key": "cable_length_m", "entity_id": "C1", "before": 10, "after": own},
        ]
        return DryRunResult.model_validate({**base, "metrics": metrics})

    assert same_effect(result(609, 607), result(580, 578))
    assert not same_effect(result(609, 607), result(580, 579))
    assert not same_effect(result(609, 607), result(609, 607, own=7.0))
