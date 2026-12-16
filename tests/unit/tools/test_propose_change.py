"""F019 — ``pipeline_propose_change``/``pipeline_get_status`` (``tools/common/pipeline_tools.py``),
``ProposalStore`` và ``Orchestrator.accept_proposal/reject_proposal`` trên fake Supabase."""

from __future__ import annotations

import pytest

from contracts.common import Stage
from database.errors import StoreConflict
from database.proposal_store import ProposalStore
from tests.fakes.fake_supabase import FakeAPIError
from tests.unit.workflow import test_pipeline_transitions as transitions
from tests.unit.workflow.test_pipeline_transitions import approve_through, run, status
from tools.common.pipeline_tools import PipelineTools, register_pipeline_tools
from tools.registry import ToolRegistry
from workflow.orchestrator import proposal_feedback
from workflow.pipeline import TOOLSETS, TransitionError

env = transitions.env  # dùng lại fixture fake Supabase + Orchestrator của F004

ISSUE = {
    "code": "VOLTAGE_DROP_UNRESOLVABLE",
    "severity": "error",
    "message": "Sụt áp mạch C3 vượt 5% với mọi tiết diện catalog",
    "entity_type": "line",
    "entity_id": "C3",
}
ARGS = {
    "target_stage": "panels",
    "reason": "Sụt áp mạch C3 không giải được trong sizing",
    "evidence": [ISSUE],
    "suggested_actions": ["Dời tủ T2 về phía hộp kỹ thuật"],
}


def registry_for(env, stage=Stage.SIZING) -> ToolRegistry:
    registry = ToolRegistry()
    register_pipeline_tools(
        registry,
        PipelineTools(
            env.pid,
            stage,
            projects=env.projects,
            revisions=env.revisions,
            proposals=ProposalStore(env.client),
        ),
    )
    return registry


def propose(env, stage=Stage.SIZING, **overrides):
    return registry_for(env, stage).execute("pipeline_propose_change", {**ARGS, **overrides})


def test_common_tools_in_every_agent_toolset():
    names = set(PipelineTools.__dict__) & {"pipeline_get_status", "pipeline_propose_change"}
    assert len(names) == 2
    for stage in (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING):
        assert names <= TOOLSETS[stage]


def test_propose_change_creates_pending_without_state_change(env):
    approve_through(env, Stage.ROUTING)
    before = {stage: status(env, stage) for stage in Stage}
    result = propose(env)
    assert result["status"] == "ok", result
    proposal_id = result["data"]["proposal_id"]
    assert result["data"]["status"] == "pending"
    row = ProposalStore(env.client).get(env.pid, proposal_id)
    assert row["created_by"] == "agent"
    assert (row["source_stage"], row["target_stage"]) == ("sizing", "panels")
    assert row["evidence"][0]["code"] == "VOLTAGE_DROP_UNRESOLVABLE"
    assert row["suggested_actions"] == ARGS["suggested_actions"]
    assert {stage: status(env, stage) for stage in Stage} == before
    # Gọi lại cùng lý do → idempotent, không tạo proposal thứ hai.
    again = propose(env)
    assert again["data"]["proposal_id"] == proposal_id
    assert len(ProposalStore(env.client).list(env.pid)) == 1


@pytest.mark.parametrize(
    ("stage", "overrides"),
    [
        (Stage.PANELS, {"target_stage": "routing"}),  # stage sau stage hiện tại
        (Stage.SIZING, {"target_stage": "export"}),
        (Stage.SIZING, {"target_stage": "questionnaire"}),
        (Stage.SIZING, {"reason": "ngắn"}),
        (Stage.SIZING, {"evidence": []}),
        (Stage.SIZING, {"suggested_actions": []}),
    ],
)
def test_propose_change_rejects_invalid_input(env, stage, overrides):
    approve_through(env, Stage.ROUTING)
    result = propose(env, stage, **overrides)
    assert result["status"] == "error"
    assert result["issues"][0]["code"] == "INVALID_TOOL_CALL"
    assert ProposalStore(env.client).list(env.pid) == []


def test_propose_change_rejects_never_approved_target(env):
    approve_through(env, Stage.DEVICES)
    result = propose(env, Stage.PANELS, target_stage="panels")
    assert result["issues"][0]["code"] == "INVALID_TOOL_CALL"
    assert "chưa từng được duyệt" in result["issues"][0]["message"]


def test_get_status_counts_pending_proposals(env):
    approve_through(env, Stage.ROUTING)
    propose(env)
    result = registry_for(env).execute("pipeline_get_status", {})
    assert result["status"] == "ok"
    data = result["data"]
    assert data["pending_proposals"] == 1
    views = {view["stage"]: view for view in data["stages"]}
    assert views["panels"]["status"] == "approved" and views["panels"]["approved_version"] == 1


def test_decided_proposal_cannot_change_again(env):
    approve_through(env, Stage.ROUTING)
    proposal_id = propose(env)["data"]["proposal_id"]
    run(env.orch.reject_proposal(env.pid, proposal_id))
    store = ProposalStore(env.client)
    assert store.get(env.pid, proposal_id)["status"] == "rejected"
    with pytest.raises(TransitionError, match="proposal"):
        run(env.orch.accept_proposal(env.pid, proposal_id))
    with pytest.raises(TransitionError, match="proposal"):
        run(env.orch.reject_proposal(env.pid, proposal_id))
    with pytest.raises(StoreConflict):
        store.decide(env.pid, proposal_id, "accepted", "2026-12-02T00:00:00+00:00")
    # Trigger DB (fake): đổi trực tiếp status của proposal đã quyết định bị từ chối.
    with pytest.raises(FakeAPIError):
        env.client.table("change_proposals").update({"status": "accepted"}).eq(
            "id", proposal_id
        ).execute()
    assert store.get(env.pid, proposal_id)["status"] == "rejected"
    assert status(env, Stage.PANELS) == "approved"


def test_accept_reopens_target_and_feeds_next_run(env):
    approve_through(env, Stage.ROUTING)
    proposal_id = propose(env)["data"]["proposal_id"]
    run(env.orch.accept_proposal(env.pid, proposal_id))
    assert status(env, Stage.PANELS) == "in_review"
    assert status(env, Stage.ROUTING) == "stale"
    store = ProposalStore(env.client)
    assert store.get(env.pid, proposal_id)["status"] == "accepted"

    runner = env.runners[Stage.PANELS]
    runner.save = False  # lượt không lưu draft → feedback giữ cho lượt sau
    run(env.orch.run_stage(env.pid, Stage.PANELS, "chạy lại", feedback="Ưu tiên tủ tầng 1"))
    first = runner.calls[-1].feedback
    assert first.startswith("Ưu tiên tủ tầng 1")
    assert "Dời tủ T2 về phía hộp kỹ thuật" in first and proposal_id in first
    assert store.get(env.pid, proposal_id)["consumed_at"] is None

    runner.save = True
    result = run(env.orch.run_stage(env.pid, Stage.PANELS, "chạy lại"))
    assert "Dời tủ T2 về phía hộp kỹ thuật" in runner.calls[-1].feedback
    row = store.get(env.pid, proposal_id)
    assert row["consumed_run_id"] == result["run_id"] and row["consumed_at"]

    run(env.orch.run_stage(env.pid, Stage.PANELS, "lần nữa"))
    assert runner.calls[-1].feedback == ""
    # Feedback đã dùng không đánh dấu lại.
    assert store.mark_consumed(env.pid, [proposal_id], "x", "2026-12-02T00:00:00+00:00") == 0


def test_accept_rejects_never_approved_target(env):
    approve_through(env, Stage.DEVICES)
    proposal = ProposalStore(env.client).create(
        env.pid,
        created_by="agent",
        source_stage=Stage.PANELS,
        target_stage=Stage.PANELS,
        reason="Không có vị trí tủ hợp lệ",
        evidence=[ISSUE],
        suggested_actions=["Thêm hộp kỹ thuật"],
    )
    with pytest.raises(TransitionError, match="chưa từng được duyệt"):
        run(env.orch.accept_proposal(env.pid, proposal["id"]))
    assert ProposalStore(env.client).get(env.pid, proposal["id"])["status"] == "pending"


def test_proposal_feedback_format():
    text = proposal_feedback(
        "",
        [
            {
                "id": "p1",
                "source_stage": "sizing",
                "reason": "Sụt áp",
                "suggested_actions": ["A", "B"],
            }
        ],
    )
    assert "p1" in text and "- A\n- B" in text
    assert proposal_feedback("fb", []) == "fb"
