"""M54 — agent không tự sang giai đoạn mới khi kỹ sư chưa đồng ý. Engine thật, fake Supabase."""

from __future__ import annotations

import json

import pytest

from agent_core.tools import Toolbox
from contracts.agent import ToolCall
from contracts.common import ErrorCode
from tests.evals.world import EvalHouse
from tests.support.agent import World, said
from tests.support.mcp_harness import create_project, full_playbook_backend, submit_survey
from tests.support.stage_api import wait_idle


@pytest.fixture(scope="module")
def house(tmp_path_factory):
    return EvalHouse(tmp_path_factory.mktemp("next-stage"))


def box_of(world, text="ok"):
    current = world.host.overview(world.project_id)["current_stage"]
    return Toolbox(world.host, world.project_id, current, said(text))


def call(box, name, **arguments):
    return box.run(ToolCall(call_id="c", name=name, arguments=json.dumps(arguments)))


def now(world):
    found = world.host.overview(world.project_id)
    return found["current_stage"], {s["stage"]: s["version"] for s in found["stages"]}


def refused(output):
    return output.code == ErrorCode.INVALID_TOOL_CALL and "stage_continue" in output.content


def run_panels(world):
    """Kỹ sư đã đồng ý sang tủ điện, tủ điện đã có phương án."""
    world.place_main()
    version = now(world)[1]["devices"]
    assert world.host.stage_continue(world.project_id, "devices", version).status == "ok"
    assert now(world)[0] == "panels" and world.payload("panels")["circuits"]


@pytest.mark.parametrize("ahead", ["routing", "sizing"])
def test_the_next_stage_is_not_started_before_the_engineer_agrees(house, ahead):
    world = house.world("devices")
    run_panels(world)
    before = now(world)
    assert before[0] == "panels"
    box = box_of(world, "Tủ điện ổn chưa?")
    assert refused(call(box, "stage_start", stage=ahead))
    assert now(world) == before and not box.changed and not box.open_sessions


def test_a_main_panel_alone_does_not_open_the_panels_stage(house):
    world = house.world("devices")
    world.place_main()
    before = now(world)
    assert before[0] == "devices" and before[1]["panels"] is not None
    assert refused(call(box_of(world), "stage_start", stage="panels"))
    assert now(world) == before


def test_after_going_on_the_stage_that_waited_can_start(house):
    """Đi tiếp dừng vì thiếu tủ tổng; đặt tủ xong thì chạy được trong cùng lượt."""
    world = house.world("devices")
    box = box_of(world)
    version = now(world)[1]["devices"]
    going = call(
        box, "stage_continue", stage="devices", expected_version=version, request_quote="ok"
    )
    assert going.ok and now(world)[0] == "panels"
    world.place_main()
    assert call(box, "stage_start", stage="panels").ok
    assert refused(call(box, "stage_start", stage="routing"))


def test_after_the_button_the_stage_can_start(house):
    world = house.world("devices")
    with world.api() as api:
        url = f"/projects/{world.project_id}/stages/devices/agree"
        assert api.post(url, json={"version": now(world)[1]["devices"]}).status_code == 200
        wait_idle(api, world.project_id)
    world.place_main()
    assert call(box_of(world), "stage_start", stage="panels").ok


def test_devices_start_only_once_the_questionnaire_is_submitted(tmp_path):
    settings, _client, backend = full_playbook_backend(tmp_path)
    world = World(settings, backend, create_project(settings, backend))
    early = call(box_of(world), "stage_start", stage="devices")
    assert early.code == ErrorCode.INVALID_TOOL_CALL and "bảng hỏi" in early.content
    with world.api() as api:
        submit_survey(api, world.project_id)
    assert call(box_of(world), "stage_start", stage="devices").ok


@pytest.mark.parametrize("stage", ["devices", "panels"])
def test_current_and_earlier_stages_run_again(house, stage):
    world = house.world("devices")
    run_panels(world)
    assert call(box_of(world), "stage_start", stage=stage).ok


def test_an_open_session_of_a_later_stage_is_picked_up(house):
    """Host MCP mở phiên đi tuyến, rồi giai đoạn đang làm quay lại tủ điện."""
    world = house.world("devices")
    run_panels(world)
    assert world.host.stage_start(world.project_id, "routing").status == "ok"
    world.backend.projects.client.tables["project_state"][0]["current_stage"] = "panels"
    assert now(world)[0] == "panels"
    again = call(box_of(world), "stage_start", stage="routing")
    assert again.ok and again.data["resumed"]
