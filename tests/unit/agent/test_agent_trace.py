"""F037 — trace Agent, chính sách tool/ngân sách token (agent/trace.py, agent/agent.py)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest

from agent.agent import Agent, AgentBudgetError
from agent.dev_control import AgentDevControl, stage_tools
from agent.trace import AgentTracer, run_traced_agent
from contracts.agent_trace import AgentPolicy, AgentPolicyUpdate, StageBudget, ToolPolicy
from contracts.common import ErrorCode, Stage
from database.agent_trace_store import AgentTraceStore
from llm.base import LLMResponse, ToolCall
from tests.fakes.fake_supabase import FakeSupabase
from tests.fakes.scripted_llm import ScriptedLLM, say
from tools.registry import ToolRegistry

PROJECT = "00000000-0000-4000-8000-0000000000aa"


class MemoryStore:
    """TraceSink + PolicySource trong bộ nhớ."""

    def __init__(self, policy: AgentPolicy | None = None, *, fail: str | None = None):
        self.runs: dict[str, dict[str, Any]] = {}
        self.steps: list[Any] = []
        self._policy, self.fail = policy, fail

    def policy(self, stage):  # noqa: ANN001, ANN201
        if self.fail == "policy":
            raise RuntimeError("relation agent_stage_policies does not exist")
        return self._policy or AgentPolicy(stage=stage)

    def start_run(self, row):  # noqa: ANN001, ANN201
        if self.fail == "start":
            raise RuntimeError("network down")
        self.runs[row["id"]] = dict(row)

    def append_step(self, agent_run_id, project_id, step):  # noqa: ANN001, ANN201
        self.steps.append(step)

    def finish_run(self, agent_run_id, patch):  # noqa: ANN001, ANN201
        self.runs[agent_run_id].update(patch)


def make_registry(counter: dict[str, int]) -> ToolRegistry:
    registry = ToolRegistry()

    def echo_value(text: str) -> dict:
        """Echo the given text back unchanged; test tool without side effects or units."""
        counter["echo_value"] = counter.get("echo_value", 0) + 1
        return {"echo": text}

    def other_tool(text: str) -> dict:
        """Second test tool that returns the length of text; no side effects, no units."""
        return {"length": len(text)}

    registry.add(echo_value)
    registry.add(other_tool)
    return registry


def call(name: str, text: str, call_id: str, usage: dict | None = None) -> LLMResponse:
    return LLMResponse(
        tool_calls=[ToolCall(id=call_id, name=name, arguments={"text": text})],
        usage=usage,
        reasoning=f"cần gọi {name}",
        model="test/model",
    )


def run(coro):  # noqa: ANN001, ANN201
    return asyncio.run(coro)


async def traced(llm, store, *, toolset=("echo_value", "other_tool"), counter=None):  # noqa: ANN001, ANN201
    return await run_traced_agent(
        llm=llm,
        registry=make_registry(counter if counter is not None else {}),
        toolset=toolset,
        message="Đặt thiết bị",
        project_id=PROJECT,
        stage=Stage.DEVICES,
        default_max_rounds=6,
        store=store,
        run_id="run-1",
        system_prompt="Bạn là trợ lý kỹ sư",
        history=[{"role": "user", "content": "lượt trước"}],
    )


def test_trace_records_prompt_rounds_tools_and_usage():
    store = MemoryStore()
    llm = ScriptedLLM(
        [
            call("echo_value", "xin chào", "c1", {"prompt_tokens": 100, "completion_tokens": 20}),
            LLMResponse(
                text="Xong",
                usage={"prompt_tokens": 150, "completion_tokens": 10, "cached_tokens": 64},
            ),
        ]
    )
    assert run(traced(llm, store)) == "Xong"
    (row,) = store.runs.values()
    assert row["system_prompt"] == "Bạn là trợ lý kỹ sư"
    assert row["user_message"] == "Đặt thiết bị"
    assert row["history"] == [{"role": "user", "content": "lượt trước"}]
    assert {tool["name"] for tool in row["tools"]} == {"echo_value", "other_tool"}
    assert set(row["static_chars"]["tools"]) == {"echo_value", "other_tool"}
    assert row["static_chars"]["system_prompt"] == len("Bạn là trợ lý kỹ sư")
    assert row["status"] == "done" and row["final_text"] == "Xong"
    assert (row["rounds"], row["tool_calls"], row["tool_errors"]) == (2, 1, 0)
    assert (row["prompt_tokens"], row["completion_tokens"], row["cached_tokens"]) == (250, 30, 64)
    assert row["reasoning_tokens"] is None  # provider không báo → không đoán
    kinds = [(s.seq, s.round, s.kind, s.name) for s in store.steps]
    assert kinds == [(0, 0, "llm", None), (1, 0, "tool", "echo_value"), (2, 1, "llm", None)]
    first, tool = store.steps[0], store.steps[1]
    assert first.content["reasoning"] == "cần gọi echo_value"
    assert first.content["tool_calls"][0]["arguments"] == {"text": "xin chào"}
    assert tool.content["result"]["data"] == {"echo": "xin chào"}
    assert tool.status == "ok" and tool.result_chars > 0


def test_disabled_tool_hidden_from_schema_and_rejected():
    policy = AgentPolicy(
        stage=Stage.DEVICES, tools=[ToolPolicy(tool_name="echo_value", enabled=False)]
    )
    store, counter = MemoryStore(policy), {}
    llm = ScriptedLLM([call("echo_value", "x", "c1"), say("ok")])
    run(traced(llm, store, counter=counter))
    assert llm.tool_names == {"other_tool"}
    result = llm.tool_results[0][1]
    assert result["status"] == "error"
    assert result["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL
    assert counter == {}


def test_tool_call_limit_returns_error_without_running_tool():
    policy = AgentPolicy(
        stage=Stage.DEVICES, tools=[ToolPolicy(tool_name="echo_value", max_calls=1)]
    )
    store, counter = MemoryStore(policy), {}
    llm = ScriptedLLM([call("echo_value", "a", "c1"), call("echo_value", "b", "c2"), say("ok")])
    run(traced(llm, store, counter=counter))
    assert counter == {"echo_value": 1}
    limited = llm.tool_results[1][1]
    assert limited["issues"][0]["code"] == ErrorCode.TOOL_CALL_LIMIT
    assert store.steps[-2].error_codes == ["TOOL_CALL_LIMIT"]
    (row,) = store.runs.values()
    assert row["tool_errors"] == 1


def test_token_budget_stops_run_with_agent_budget_exceeded():
    policy = AgentPolicy(stage=Stage.DEVICES, budget=StageBudget(max_total_tokens=1000))
    store = MemoryStore(policy)
    usage = {"prompt_tokens": 800, "completion_tokens": 300}
    llm = ScriptedLLM([call("echo_value", "a", "c1", usage), say("không tới đây")])
    with pytest.raises(AgentBudgetError) as error:
        run(traced(llm, store))
    assert error.value.code == ErrorCode.AGENT_BUDGET_EXCEEDED
    (row,) = store.runs.values()
    assert row["status"] == "budget" and row["error_code"] == "AGENT_BUDGET_EXCEEDED"
    assert len(llm.script) == 1  # không gọi LLM thêm vòng nào


def test_policy_max_rounds_overrides_settings():
    policy = AgentPolicy(stage=Stage.DEVICES, budget=StageBudget(max_rounds=1))
    store = MemoryStore(policy)
    llm = ScriptedLLM([call("echo_value", "a", "c1"), say("ok")])
    with pytest.raises(RuntimeError, match="budget exhausted"):
        run(traced(llm, store))
    (row,) = store.runs.values()
    assert row["status"] == "limit"


def test_trace_failure_does_not_break_run(caplog):
    store = MemoryStore(fail="start")
    llm = ScriptedLLM([call("echo_value", "a", "c1"), say("Xong")])
    with caplog.at_level(logging.WARNING):
        assert run(traced(llm, store)) == "Xong"
    assert store.runs == {} and store.steps == []
    assert any("agent trace not persisted" in r.getMessage() for r in caplog.records)


def test_policy_unavailable_falls_back_to_defaults(caplog):
    store = MemoryStore(fail="policy")
    llm = ScriptedLLM([say("ok")])
    with caplog.at_level(logging.WARNING):
        assert run(traced(llm, store)) == "ok"
    assert llm.tool_names == {"echo_value", "other_tool"}
    assert any("agent policy unavailable" in r.getMessage() for r in caplog.records)


def test_trace_redacts_secrets():
    store = MemoryStore()
    llm = ScriptedLLM(
        [call("echo_value", "key sb_secret_abc123 và sk-abcdefghij", "c1"), say("ok")]
    )
    run(traced(llm, store))
    text = str([s.content for s in store.steps])
    assert "sb_secret_abc123" not in text and "sk-abcdefghij" not in text
    assert "***" in text


def test_finish_logs_summary_without_prompt(caplog):
    store = MemoryStore()
    llm = ScriptedLLM([call("echo_value", "a", "c1", {"prompt_tokens": 5}), say("ok")])
    with caplog.at_level(logging.INFO, logger="agent.trace"):
        run(traced(llm, store))
    (record,) = [r for r in caplog.records if r.getMessage().startswith("agent run finished")]
    message = record.getMessage()
    assert "rounds=2" in message and "'echo_value': 1" in message and "prompt_tokens=5" in message
    assert "Bạn là trợ lý kỹ sư" not in message
    assert record.duration_ms >= 0


def test_agent_without_tracer_still_runs():
    llm = ScriptedLLM([call("echo_value", "a", "c1"), say("ok")])
    agent = Agent(llm, make_registry({}), 3)
    assert run(agent.run("go")) == "ok"
    assert isinstance(agent.tracer, AgentTracer) and agent.tracer.rounds == 2


# --- AgentDevControl: chính sách chỉ thu hẹp TOOLSETS -------------------------------------


def control() -> AgentDevControl:
    return AgentDevControl(AgentTraceStore(FakeSupabase()))


def test_policy_rejects_tool_outside_toolset_and_forbidden_tools():
    dev = control()
    for name in ("placement_apply", "export_build", "panel_save_draft"):
        with pytest.raises(ValueError, match="chỉ thu hẹp"):
            dev.save_policy(Stage.DEVICES, AgentPolicyUpdate(tools=[ToolPolicy(tool_name=name)]))
    with pytest.raises(ValueError, match="không chạy Agent"):
        dev.save_policy(Stage.QUESTIONNAIRE, AgentPolicyUpdate())
    with pytest.raises(ValueError, match="một lần"):
        dev.save_policy(
            Stage.DEVICES,
            AgentPolicyUpdate(
                tools=[ToolPolicy(tool_name="devices_get_room_brief")] * 2,
            ),
        )


def test_policy_roundtrip_and_stage_tools():
    dev = control()
    assert "placement_upsert_room" in stage_tools(Stage.DEVICES)  # F040
    assert not any(name.endswith("_apply") for name in stage_tools(Stage.DEVICES))
    update = AgentPolicyUpdate(
        tools=[
            ToolPolicy(tool_name="ifc_get_placement_context", enabled=False),
            ToolPolicy(tool_name="devices_get_room_brief", max_calls=3),
        ],
        budget=StageBudget(max_rounds=10, max_total_tokens=200_000),
    )
    dev.save_policy(Stage.DEVICES, update)
    dev.save_policy(Stage.DEVICES, update)  # upsert: vẫn một dòng
    saved = dev.store.policy(Stage.DEVICES)
    assert saved.disabled_tools() == {"ifc_get_placement_context"}
    assert saved.max_calls() == {"devices_get_room_brief": 3}
    assert saved.budget.max_rounds == 10
    assert len(dev.store.client.tables["agent_stage_policies"]) == 1
    listed = {item["stage"]: item for item in dev.policies()}
    assert set(listed) == {"devices", "panels", "routing", "sizing"}
    assert listed["panels"]["policy"]["tools"] == []
