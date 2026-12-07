"""F037 — API dev ``/dev/agent/*`` (api/routes/dev_agent.py) trên fake Supabase."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.dev_control import AgentDevControl
from api.errors import install_error_handlers
from api.routes.dev_agent import create_dev_agent_router
from contracts.agent_trace import AgentStep
from database.agent_trace_store import AgentTraceStore
from tests.fakes.fake_supabase import FakeSupabase

PROJECT = "00000000-0000-4000-8000-0000000000dd"
RUN = "00000000-0000-4000-8000-0000000000ee"


def client() -> tuple[TestClient, AgentTraceStore]:
    store = AgentTraceStore(FakeSupabase())
    app = FastAPI()
    install_error_handlers(app)
    app.state.agent_dev = AgentDevControl(store)
    app.include_router(create_dev_agent_router())
    return TestClient(app, raise_server_exceptions=False), store


def test_runs_list_and_detail():
    api, store = client()
    store.start_run({"id": RUN, "project_id": PROJECT, "stage": "devices", "system_prompt": "p"})
    store.append_step(RUN, PROJECT, AgentStep(seq=0, round=0, kind="llm", prompt_tokens=7))
    store.finish_run(RUN, {"status": "done", "rounds": 1, "prompt_tokens": 7})
    items = api.get("/dev/agent/runs", params={"project_id": PROJECT}).json()["items"]
    assert [i["id"] for i in items] == [RUN]
    detail = api.get(f"/dev/agent/runs/{RUN}").json()
    assert detail["system_prompt"] == "p" and detail["steps"][0]["prompt_tokens"] == 7
    missing = api.get("/dev/agent/runs/00000000-0000-4000-8000-000000000001")
    assert missing.status_code == 404


def test_policy_put_validates_toolset():
    api, _ = client()
    ok = api.put(
        "/dev/agent/policies/devices",
        json={
            "tools": [{"tool_name": "devices_get_room_brief", "enabled": True, "max_calls": 2}],
            "budget": {"max_rounds": 8, "max_total_tokens": 50000},
        },
    )
    assert ok.status_code == 200, ok.text
    listed = {i["stage"]: i for i in api.get("/dev/agent/policies").json()["items"]}
    assert listed["devices"]["policy"]["tools"][0]["max_calls"] == 2
    forbidden = api.put(
        "/dev/agent/policies/devices", json={"tools": [{"tool_name": "placement_apply"}]}
    )
    assert forbidden.status_code == 422
    assert forbidden.json()["error"]["code"] == "VALIDATION_FAILED"
    too_small = api.put("/dev/agent/policies/devices", json={"budget": {"max_total_tokens": 10}})
    assert too_small.status_code == 400  # thân request sai schema → INVALID_INPUT (§16.1)
