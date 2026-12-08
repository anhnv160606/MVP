"""F037 — ``AgentTraceStore`` + migration ``20261209000000_agent_trace.sql`` trên Supabase project test
(marker cloud): ghi trace một lượt, đọc lại; service_role không sửa nội dung/xóa trace; chính sách upsert.
"""

from __future__ import annotations

import uuid

import pytest

from contracts.agent_trace import AgentPolicy, AgentStep, StageBudget, ToolPolicy
from contracts.common import Stage
from database.agent_trace_store import AgentTraceStore

pytestmark = pytest.mark.cloud


def test_trace_roundtrip_and_history_guard(cloud_client, cloud_project):
    pid, run = cloud_project["id"], str(uuid.uuid4())
    store = AgentTraceStore(cloud_client)
    store.start_run(
        {
            "id": run,
            "run_id": str(uuid.uuid4()),
            "project_id": pid,
            "stage": "devices",
            "provider": "OpenAIProvider",
            "model": "test/model",
            "system_prompt": "Bạn là trợ lý kỹ sư",
            "user_message": "Đặt thiết bị",
            "history": [{"role": "user", "content": "trước"}],
            "tools": [{"name": "placement_validate"}],
            "policy": {"stage": "devices"},
            "static_chars": {"system_prompt": 19, "tools": {"placement_validate": 27}},
        }
    )
    store.append_step(
        run,
        pid,
        AgentStep(
            seq=0,
            round=0,
            kind="llm",
            prompt_tokens=1200,
            completion_tokens=40,
            cached_tokens=1024,
            cost_usd=0.0004,
            content={"reasoning": "nghĩ", "tool_calls": [{"id": "c1", "name": "x"}]},
        ),
    )
    store.append_step(
        run,
        pid,
        AgentStep(
            seq=1,
            round=0,
            kind="tool",
            name="placement_validate",
            status="error",
            error_codes=["PLACEMENT_INVALID"],
            result_chars=9000,
            sent_chars=6000,
            content={"arguments": {"proposals": []}, "result": {"status": "error"}},
        ),
    )
    store.finish_run(
        run,
        {"status": "done", "rounds": 1, "tool_calls": 1, "tool_errors": 1, "prompt_tokens": 1200},
    )

    detail = store.get_run(run)
    assert detail["system_prompt"] == "Bạn là trợ lý kỹ sư"
    assert detail["summary"]["status"] == "done" and detail["summary"]["tool_errors"] == 1
    assert [s["kind"] for s in detail["steps"]] == ["llm", "tool"]
    assert detail["steps"][1]["error_codes"] == ["PLACEMENT_INVALID"]
    assert detail["steps"][0]["content"]["reasoning"] == "nghĩ"
    assert [r.id for r in store.list_runs(project_id=pid)] == [run]

    # Lịch sử: không sửa nội dung lượt, không xóa trace, không trùng seq.
    with pytest.raises(Exception, match="42501|permission denied"):
        cloud_client.table("agent_runs").update({"system_prompt": "khác"}).eq("id", run).execute()
    with pytest.raises(Exception, match="42501|permission denied"):
        cloud_client.table("agent_steps").delete().eq("agent_run_id", run).execute()
    with pytest.raises(Exception, match="23505|duplicate"):
        store.append_step(run, pid, AgentStep(seq=1, round=0, kind="llm"))


def test_stage_policy_upsert_and_constraints(cloud_client):
    store = AgentTraceStore(cloud_client)
    previous = store.policy(Stage.SIZING)
    try:
        policy = AgentPolicy(
            stage=Stage.SIZING,
            tools=[ToolPolicy(tool_name="sizing_explain_entity", max_calls=2)],
            budget=StageBudget(max_rounds=5, max_total_tokens=40_000),
        )
        store.save_policy(policy)
        store.save_policy(policy)
        assert store.policy(Stage.SIZING) == policy
        with pytest.raises(Exception, match="23514|check"):
            cloud_client.table("agent_stage_policies").upsert(
                {"stage": "sizing", "tools": [], "max_total_tokens": 10}, on_conflict="stage"
            ).execute()
    finally:
        store.save_policy(previous)  # trả lại chính sách dev trước test
