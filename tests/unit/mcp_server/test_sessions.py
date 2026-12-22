"""M02 — tool phiên stage qua client MCP (trong tiến trình, fake Supabase, runner giả).

Engine thật của từng stage có test riêng; ở đây runner giả lưu một draft như ``DevicesRunner``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from contracts.common import Stage
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import HOST_TOOLS, create_project, make_backend, run_client
from tests.unit.workflow.test_pipeline_transitions import FakeRunner
from workflow import pipeline
from workflow.host_tools import HostTools


def host_tools(backend, settings):
    tools = HostTools(
        backend,
        settings,
        briefs=lambda pid, session: {"rooms": 3, "feedback": session.feedback},
    )
    orch = tools.orchestrator
    orch.runners = {Stage.DEVICES: FakeRunner(backend.revisions)}
    orch.playbook_source = lambda pid: "p" * 64
    return tools


@pytest.fixture
def world(tmp_path):
    settings, client, backend = make_backend(tmp_path)
    pid = create_project(settings, backend, name="mcp-m02")
    backend.revisions.set_stage_status(pid, Stage.QUESTIONNAIRE, "approved", expected="not_started")
    tools = host_tools(backend, settings)
    return SimpleNamespace(settings=settings, backend=backend, pid=pid, tools=tools)


def call(world, *steps, tools=None):
    """Gọi lần lượt các tool trong một phiên client MCP; trả ``structuredContent`` + ``isError``."""
    server = create_server(build_adapter(world.settings, tools=tools or world.tools))

    async def scenario(client):
        results = []
        for name, arguments in steps:
            result = await client.call_tool(name, arguments)
            results.append((result.structured_content, result.is_error))
        return results

    return run_client(server, scenario)


def status(world, stage=Stage.DEVICES):
    return world.backend.revisions.stage_state(world.pid, stage).status


def code(content):
    return content["issues"][0]["code"]


def test_start_resume_and_submit_give_review_url(world):
    args = {"project_id": world.pid, "stage": "devices"}
    (start, err1), (again, err2), (submit, err3) = call(
        world, ("stage_start", args), ("stage_start", args), ("stage_submit", args)
    )
    assert not (err1 or err2 or err3)
    data = start["data"]
    assert data["session"]["stage"] == "devices" and not data["resumed"]
    assert data["engine_summary"] == "done devices" and data["brief"]["rooms"] == 3
    # Chỉ tool của toolset mà server lộ ra (từ M03 là cả toolset devices; xem test bên dưới).
    assert set(data["tools"]) == pipeline.TOOLSETS[Stage.DEVICES] & HOST_TOOLS
    assert again["data"]["resumed"]
    assert again["data"]["session"]["session_id"] == data["session"]["session_id"]
    assert submit["data"]["status"] == "in_review" and submit["data"]["saved"]
    url = submit["data"]["review_url"]
    # M07: link sâu mang version bản nháp vừa nộp.
    version = world.backend.revisions.stage_state(world.pid, Stage.DEVICES).draft_version
    assert version is not None
    assert url == f"http://127.0.0.1:8000/?project={world.pid}&stage=devices&version={version}"
    assert "token" not in url.lower()
    assert status(world) == "in_review"


def test_start_lists_only_tools_this_server_exposes(world, monkeypatch):
    """Thử Claude thật (2026-12-22): ``tools`` có ``placement_modify_draft`` (M03, lúc đó chưa lộ qua
    MCP) nên host hứa "tôi sẽ sửa bản nháp". ``tools`` chỉ được gồm tool gọi được.

    M03 đã lộ cả toolset devices; tool chưa lộ được mô phỏng bằng ``placement_save_draft`` (chỉ
    API/test dùng) thêm vào toolset."""
    monkeypatch.setitem(
        pipeline.TOOLSETS,
        Stage.DEVICES,
        pipeline.TOOLSETS[Stage.DEVICES] | {"placement_save_draft"},
    )
    ((start, is_error),) = call(
        world, ("stage_start", {"project_id": world.pid, "stage": "devices"})
    )
    tools = set(start["data"]["tools"])
    assert not is_error and tools <= HOST_TOOLS
    assert "placement_save_draft" not in HOST_TOOLS and "placement_save_draft" not in tools
    assert tools == pipeline.TOOLSETS[Stage.DEVICES] - {"placement_save_draft"}
    assert "Workbench" in start["data"]["next_step"]


def test_submit_without_new_draft_is_no_draft_saved_and_previous_status(world):
    world.tools.orchestrator.runners[Stage.DEVICES].save = False
    args = {"project_id": world.pid, "stage": "devices"}
    (_, _), (submit, is_error) = call(world, ("stage_start", args), ("stage_submit", args))
    # V13 (2026-12-23): phiên chỉ đọc đóng lại không phải lỗi; trước đây is_error → host hiện "failed"
    assert not is_error and code(submit) == "NO_DRAFT_SAVED"
    assert submit["issues"][0]["severity"] == "info"
    assert submit["data"]["status"] == "not_started" and submit["data"]["review_url"] is None
    assert status(world) == "not_started"


def test_cancel_returns_to_previous_status_and_keeps_draft(world):
    args = {"project_id": world.pid, "stage": "devices"}
    (_, _), (cancel, is_error) = call(world, ("stage_start", args), ("stage_cancel", args))
    assert not is_error and cancel["data"]["status"] == "not_started"
    state = world.backend.revisions.stage_state(world.pid, Stage.DEVICES)
    assert (state.status, state.draft_version) == ("not_started", 1)


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("stage_submit", {"stage": "devices"}),
        ("stage_cancel", {"stage": "devices"}),
        (
            "pipeline_propose_change",
            {
                "target_stage": "devices",
                "reason": "Không còn vị trí đặt tủ hợp lệ",
                "evidence": [
                    {"code": "PANEL_LOCATION_INVALID", "severity": "error", "message": "x"}
                ],
                "suggested_actions": ["dời tủ"],
            },
        ),
    ],
)
def test_stage_tools_without_session_are_coded_errors_with_next_step(world, name, arguments):
    ((content, is_error),) = call(world, (name, {"project_id": world.pid, **arguments}))
    assert is_error and code(content) == "INVALID_TRANSITION"
    issue = content["issues"][0]
    assert issue["data"]["reason"] == "no_open_session"
    assert "stage_start" in issue["message"]


def test_tool_of_another_stage_is_refused_while_session_is_open(world, monkeypatch):
    monkeypatch.setitem(
        pipeline.TOOLSETS, Stage.DEVICES, frozenset({"pipeline_get_status"})
    )  # devices không còn pipeline_propose_change
    args = {"project_id": world.pid, "stage": "devices"}
    propose = {
        "project_id": world.pid,
        "target_stage": "devices",
        "reason": "Không còn vị trí đặt tủ hợp lệ",
        "evidence": [{"code": "PANEL_LOCATION_INVALID", "severity": "error", "message": "x"}],
        "suggested_actions": ["dời tủ"],
    }
    (_, _), (content, is_error) = call(
        world, ("stage_start", args), ("pipeline_propose_change", propose)
    )
    assert is_error and content["issues"][0]["data"]["reason"] == "tool_not_in_stage"


def test_propose_change_runs_inside_the_session(world):
    args = {"project_id": world.pid, "stage": "devices"}
    propose = {
        "project_id": world.pid,
        "target_stage": "devices",
        "reason": "Không còn vị trí đặt tủ hợp lệ",
        "evidence": [{"code": "PANEL_LOCATION_INVALID", "severity": "error", "message": "x"}],
        "suggested_actions": ["dời tủ"],
    }
    (_, _), (content, is_error) = call(
        world, ("stage_start", args), ("pipeline_propose_change", propose)
    )
    # Qua được cổng phiên; PipelineTools từ chối vì devices chưa từng được duyệt.
    assert is_error and code(content) == "INVALID_TOOL_CALL"
    assert "chưa từng được duyệt" in content["issues"][0]["message"]


def test_wrong_stage_and_stage_without_runner_are_coded(world):
    (panels, e1), (routing, e2) = call(
        world,
        ("stage_start", {"project_id": world.pid, "stage": "panels"}),
        ("stage_start", {"project_id": world.pid, "stage": "routing"}),
    )
    assert e1 and code(panels) == "INVALID_TRANSITION"
    assert panels["issues"][0]["data"]["reason"] == "upstream_not_approved"
    assert e2 and code(routing) == "INVALID_TRANSITION"
    assert status(world, Stage.PANELS) == status(world, Stage.ROUTING) == "not_started"


def test_reconcile_session_uses_reconcile_toolset(world, monkeypatch):
    world.backend.revisions.set_stage_status(
        world.pid, Stage.DEVICES, "stale", expected="not_started"
    )
    monkeypatch.setitem(
        pipeline.RECONCILE_TOOLSETS, Stage.DEVICES, frozenset({"pipeline_get_status"})
    )
    ((start, is_error),) = call(
        world, ("stage_start", {"project_id": world.pid, "stage": "devices", "reconcile": True})
    )
    assert not is_error and start["data"]["session"]["reconcile"]
    assert start["data"]["tools"] == ["pipeline_get_status"]
    assert world.tools.orchestrator.runners[Stage.DEVICES].calls[0].reconcile


def test_server_restart_mid_session_resumes_without_losing_the_draft(world):
    args = {"project_id": world.pid, "stage": "devices"}
    ((start, _),) = call(world, ("stage_start", args))
    restarted = host_tools(
        world.backend, world.settings
    )  # Orchestrator/HostTools mới, cùng Supabase
    (again, _), (submit, is_error) = call(
        world, ("stage_start", args), ("stage_submit", args), tools=restarted
    )
    assert again["data"]["resumed"]
    assert again["data"]["session"]["session_id"] == start["data"]["session"]["session_id"]
    assert not is_error and submit["data"]["status"] == "in_review"
    assert restarted.orchestrator.runners[Stage.DEVICES].calls == []  # không chạy engine lại


def test_unknown_project_is_still_a_project_error(world):
    ((content, is_error),) = call(
        world, ("stage_start", {"project_id": "not-a-uuid", "stage": "devices"})
    )
    assert is_error and code(content) == "INVALID_TOOL_CALL"
    assert content["issues"][0]["entity_type"] == "project"


def test_slow_engine_returns_running_and_the_next_call_joins_the_same_run(world):
    """V1: file IFC lớn làm engine chạy quá giới hạn chờ tool của host → trả status=running trước khi
    host hết giờ; gọi lại stage_start chờ tiếp đúng lượt đó, không chạy engine lần hai."""
    import asyncio
    import time

    runner = world.tools.orchestrator.runners[Stage.DEVICES]
    original = runner.run

    async def slow(context):  # noqa: ANN001, ANN202
        await asyncio.sleep(0.6)
        return await original(context)

    runner.run = slow
    world.tools.start_wait_s = 0.1
    args = {"project_id": world.pid, "stage": "devices"}
    ((first, e1),) = call(world, ("stage_start", args))
    assert not e1 and first["data"]["status"] == "running"
    assert "gọi lại stage_start" in first["data"]["next_step"]
    time.sleep(0.8)
    world.tools.start_wait_s = 5
    ((second, e2),) = call(world, ("stage_start", args))
    assert not e2 and second["data"]["session"]["stage"] == "devices"
    assert len(runner.calls) == 1  # không chạy lại engine
