"""``pipeline_get_status`` và ý kiến từ đề xuất kiểu cũ (trước M42) trên fake Supabase."""

from __future__ import annotations

from contracts.common import Stage
from database.proposal_store import ProposalStore
from tests.support.old_proposals import accepted_text
from tests.unit.workflow import test_pipeline_transitions as transitions
from tests.unit.workflow.test_pipeline_transitions import run, run_through, status
from tests.unit.workflow.test_proposals import candidate
from tools.common.pipeline_tools import PipelineTools, register_pipeline_tools
from tools.registry import ToolRegistry
from workflow.orchestrator import proposal_feedback

env = transitions.env  # dùng lại fixture fake Supabase + Orchestrator của F004


def test_status_counts_only_proposals_shown_to_the_engineer(env):
    run_through(env, Stage.ROUTING)
    store = ProposalStore(env.client)
    shown = store.add(env.pid, candidate("a"), created_by="agent")
    store.add(env.pid, candidate("b"), created_by="agent")
    store.present(env.pid, shown.proposal_id, "Bớt dây")
    registry = ToolRegistry()
    register_pipeline_tools(
        registry,
        PipelineTools(
            env.pid, Stage.SIZING, projects=env.projects, revisions=env.revisions, proposals=store
        ),
    )
    result = registry.execute("pipeline_get_status", {})
    assert result["status"] == "ok" and result["data"]["pending_proposals"] == 1
    views = {view["stage"]: view for view in result["data"]["stages"]}
    assert views["panels"]["status"] == "in_review" and views["panels"]["draft_version"] == 1


def test_text_accepted_before_m42_still_feeds_the_next_run_once(env):
    run_through(env, Stage.ROUTING)
    action = "Dời tủ T2 về phía hộp kỹ thuật"
    old = accepted_text(env.client, env.pid, "sizing", "panels", "Sụt áp mạch C3", [action])
    assert status(env, Stage.PANELS) == "in_review"
    store = ProposalStore(env.client)

    runner = env.runners[Stage.PANELS]
    runner.save = False  # lượt không lưu draft → feedback giữ cho lượt sau
    run(env.orch.run_stage(env.pid, Stage.PANELS, "chạy lại", feedback="Ưu tiên tủ tầng 1"))
    first = runner.calls[-1].feedback
    assert first.startswith("Ưu tiên tủ tầng 1")
    assert action in first and old["id"] in first
    assert store.get(env.pid, old["id"])["consumed_at"] is None

    runner.save = True
    result = run(env.orch.run_stage(env.pid, Stage.PANELS, "chạy lại"))
    assert action in runner.calls[-1].feedback
    row = store.get(env.pid, old["id"])
    assert row["consumed_run_id"] == result["run_id"] and row["consumed_at"]

    run(env.orch.run_stage(env.pid, Stage.PANELS, "lần nữa"))
    assert runner.calls[-1].feedback == ""
    # Feedback đã dùng không đánh dấu lại.
    assert store.mark_consumed(env.pid, [old["id"]], "x", "2026-12-02T00:00:00+00:00") == 0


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
