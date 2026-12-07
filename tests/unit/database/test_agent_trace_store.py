"""F037 — ``AgentTraceStore`` (database/agent_trace_store.py) trên fake Supabase."""

from __future__ import annotations

import pytest

from contracts.agent_trace import AgentStep
from database.agent_trace_store import AgentTraceStore
from tests.fakes.fake_supabase import FakeAPIError, FakeSupabase

PROJECT = "00000000-0000-4000-8000-0000000000bb"
RUN = "00000000-0000-4000-8000-0000000000cc"


def started() -> AgentTraceStore:
    store = AgentTraceStore(FakeSupabase())
    store.start_run(
        {
            "id": RUN,
            "run_id": None,
            "project_id": PROJECT,
            "stage": "devices",
            "system_prompt": "prompt",
            "tools": [{"name": "placement_validate"}],
            "started_at": "2026-12-08T00:00:00+00:00",
        }
    )
    return store


def test_run_steps_finish_and_read_back():
    store = started()
    store.append_step(RUN, PROJECT, AgentStep(seq=1, round=0, kind="tool", name="x", status="ok"))
    store.append_step(
        RUN, PROJECT, AgentStep(seq=0, round=0, kind="llm", prompt_tokens=10, content={"text": "a"})
    )
    store.finish_run(RUN, {"status": "done", "rounds": 1, "prompt_tokens": 10, "cost_usd": 0.001})
    run = store.get_run(RUN)
    assert run["system_prompt"] == "prompt"
    assert [s["seq"] for s in run["steps"]] == [0, 1]
    assert run["summary"]["status"] == "done" and run["summary"]["cost_usd"] == 0.001
    assert run["finished_at"] is not None
    (summary,) = store.list_runs(project_id=PROJECT, stage="devices")
    assert summary.id == RUN and summary.prompt_tokens == 10
    assert store.list_runs(project_id="00000000-0000-4000-8000-000000000000") == []
    assert store.get_run("00000000-0000-4000-8000-000000000999") is None


def test_finish_only_touches_finish_columns_and_history_not_deletable():
    store = started()
    with pytest.raises(ValueError, match="system_prompt"):
        store.finish_run(RUN, {"system_prompt": "khác"})
    with pytest.raises(FakeAPIError):
        store.client.table("agent_runs").delete().eq("id", RUN).execute()
    with pytest.raises(ValueError):
        store.list_runs(limit=0)


def test_policy_defaults_when_not_configured():
    policy = AgentTraceStore(FakeSupabase()).policy("routing")
    assert policy.tools == [] and policy.budget.max_rounds is None
