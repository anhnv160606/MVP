"""M03 — tool stage ``devices`` qua client MCP (fake Supabase, engine thật trên nhà mẫu).

Playbook giả đủ bốn engine (``one_run_tables``) để draft có đèn, công tắc, ổ cắm, đầu chờ và máy.
Host luôn sửa với ``actor="agent"``: không có tham số nào để chọn quyền kỹ sư.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from contracts.common import Stage
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import (
    HALL,
    M03_TOOLS,
    create_project,
    full_playbook_backend,
    run_client,
    submit_survey,
)
from tools.phase1.placement_drafts import NO_AGENT_DEVICES
from workflow import pipeline
from workflow.host_tools import HostTools

COMPACT_KEYS = {
    "device_id",
    "device_type",
    "name",
    "space_id",
    "position_m",
    "mounting_height_m",
    "host_can_edit",
    "controls_device_ids",
    "linked_device_ids",
    "locked_fields",
}


def open_world(tmp_path):
    settings, _client, backend = full_playbook_backend(tmp_path)
    api = TestClient(create_app(settings, backend=backend))
    api.__enter__()
    pid = create_project(settings, backend, name="mcp-m03")
    submit_survey(api, pid)
    tools = HostTools(backend, settings)  # tiến trình MCP: Orchestrator riêng, cùng store
    world = SimpleNamespace(
        api=api,
        settings=settings,
        backend=backend,
        pid=pid,
        server=create_server(build_adapter(settings, tools=tools)),
    )
    ((world.start, _),) = call(world, ("stage_start", {"project_id": pid, "stage": "devices"}))
    return world


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Một phiên devices mở cho các test đọc/từ chối (không đổi draft, trừ test sửa đèn)."""
    opened = open_world(tmp_path_factory.mktemp("m03"))
    yield opened
    opened.api.__exit__(None, None, None)


def call(world, *steps):
    async def scenario(client):
        results = []
        for name, arguments in steps:
            result = await client.call_tool(name, arguments)
            results.append((result.structured_content, result.is_error))
        return results

    return run_client(world.server, scenario)


def draft(world, **arguments):
    ((content, is_error),) = call(
        world, ("placement_get_draft", {"project_id": world.pid, "limit": 200, **arguments})
    )
    assert not is_error, content
    return content


def first(world, device_type):
    return next(i for i in draft(world)["data"]["items"] if i["device_type"] == device_type)


def modify(world, *operations, version=None):
    version = version if version is not None else draft(world)["data"]["version"]
    ops = [{"entity_type": "device", "reason": "kỹ sư yêu cầu", **op} for op in operations]
    ((content, is_error),) = call(
        world,
        (
            "placement_modify_draft",
            {"project_id": world.pid, "expected_version": version, "operations": ops},
        ),
    )
    return content, is_error


def moved(item, dx=0.05):
    return {**item["position_m"], "x": item["position_m"]["x"] + dx}


def test_devices_tools_are_listed_and_have_no_actor_parameter(world):
    async def scenario(client):
        return (await client.list_tools()).tools

    tools = {t.name: t for t in run_client(world.server, scenario)}
    assert M03_TOOLS <= set(tools)
    for tool in tools.values():
        assert "actor" not in tool.input_schema.get("properties", {})
    assert tools["placement_get_draft"].annotations.read_only_hint is True
    assert tools["ifc_get_placement_context"].annotations.read_only_hint is True
    assert tools["placement_modify_draft"].annotations.read_only_hint is False
    assert set(world.start["data"]["tools"]) == pipeline.TOOLSETS[Stage.DEVICES]


def test_host_cannot_choose_engineer_rights(world):
    """Không có đường nào từ MCP đặt ``actor="engineer"``: tham số thừa bị từ chối, draft không đổi."""
    before = draft(world)["data"]["version"]
    light = first(world, "light")
    ((content, is_error),) = call(
        world,
        (
            "placement_modify_draft",
            {
                "project_id": world.pid,
                "expected_version": before,
                "actor": "engineer",
                "operations": [
                    {
                        "op": "lock",
                        "entity_type": "device",
                        "entity_id": light["device_id"],
                        "path": "position_m",
                        "reason": "x",
                    }
                ],
            },
        ),
    )
    assert is_error and content["issues"][0]["code"] == "INVALID_TOOL_CALL"
    # Không có actor thì vẫn là agent: khóa trường là quyền của kỹ sư.
    content, is_error = modify(
        world, {"op": "lock", "entity_id": light["device_id"], "path": "position_m"}
    )
    assert is_error and content["issues"][0]["code"] == "LOCK_CONFLICT"
    assert draft(world)["data"]["version"] == before


def test_draft_is_compact_paged_and_filtered(world):
    full = draft(world)
    data = full["data"]
    assert data["summary"]["by_type"] == {
        "appliance": 3,
        "junction_box": 3,
        "light": 19,
        "outlet": 11,
        "switch": 4,
    }
    assert data["validation"] is None and full["page"]["total"] == data["summary"]["devices"]
    assert len(data["summary"]["issues"]) <= 20
    for item in data["items"]:
        assert set(item) <= COMPACT_KEYS  # không có properties, meta, rule_ids...
        assert item["host_can_edit"] == (item["device_type"] in ("light", "switch"))
    assert len(json.dumps(data["items"])) < 400 * len(data["items"])

    page = draft(world, limit=5)
    assert len(page["data"]["items"]) == 5 and page["page"]["next_offset"] == 5
    hall = draft(world, space_id=HALL)["data"]["items"]
    assert hall and {i["space_id"] for i in hall} == {HALL}


@pytest.mark.parametrize(
    ("device_type", "op"),
    [
        ("outlet", "set"),
        ("outlet", "remove"),
        ("junction_box", "set"),
        ("junction_box", "remove"),
        ("appliance", "set"),
        ("appliance", "remove"),
    ],
)
def test_host_cannot_change_or_remove_engine_devices(world, device_type, op):
    before = draft(world)["data"]["version"]
    target = first(world, device_type)
    assert target["host_can_edit"] is False
    operation = {"op": op, "entity_id": target["device_id"]}
    if op == "set":
        operation |= {"path": "position_m", "value": moved(target)}
    content, is_error = modify(world, operation, version=before)
    assert is_error and content["issues"][0]["code"] == "INVALID_TOOL_CALL"
    assert NO_AGENT_DEVICES in content["issues"][0]["message"]
    assert draft(world)["data"]["version"] == before


@pytest.mark.parametrize("device_type", ["outlet", "junction_box", "appliance"])
def test_host_cannot_add_engine_devices(world, device_type):
    before = draft(world)["data"]["version"]
    light = first(world, "light")
    proposal = {
        "proposed_id": f"{HALL}:X1",
        "device_type": device_type,
        "space_id": HALL,
        "host_id": HALL,
        "position": moved(light, 0.3),
    }
    content, is_error = modify(world, {"op": "add", "value": proposal}, version=before)
    assert is_error and NO_AGENT_DEVICES in content["issues"][0]["message"]
    # Đổi loại một đèn thành thiết bị của engine cũng là thêm thiết bị của engine.
    content, is_error = modify(
        world,
        {
            "op": "set",
            "entity_id": light["device_id"],
            "path": "device_type",
            "value": device_type,
        },
        version=before,
    )
    assert is_error and NO_AGENT_DEVICES in content["issues"][0]["message"]
    assert draft(world)["data"]["version"] == before


def test_host_moves_a_light_without_locking_it(world):
    before = draft(world)["data"]["version"]
    light = first(world, "light")
    content, is_error = modify(
        world,
        {"op": "set", "entity_id": light["device_id"], "path": "position_m", "value": moved(light)},
        version=before,
    )
    assert not is_error, content
    data = content["data"]
    assert data["version"] == before + 1
    assert [c["entity_id"] for c in data["changes"]] == [light["device_id"]]
    (after,) = draft(world, entity_ids=[light["device_id"]])["data"]["items"]
    assert after["position_m"]["x"] == pytest.approx(light["position_m"]["x"] + 0.05, abs=1e-3)
    assert "locked_fields" not in after  # sửa của AI không khóa; chạy lại engine sẽ ghi đè
    stage = world.backend.revisions.stage_state(world.pid, Stage.DEVICES)
    assert (stage.status, stage.draft_version) == ("running", before + 1)


def test_stale_version_is_version_conflict(world):
    current = draft(world)["data"]["version"]
    light = first(world, "light")
    content, is_error = modify(
        world,
        {"op": "set", "entity_id": light["device_id"], "path": "name", "value": "Đèn"},
        version=current - 1,
    )
    assert is_error and content["issues"][0]["code"] == "VERSION_CONFLICT"
    assert draft(world)["data"]["version"] == current


def test_placement_context_reads_one_room(world):
    ((content, is_error),) = call(
        world, ("ifc_get_placement_context", {"project_id": world.pid, "space_id": HALL})
    )
    assert not is_error, content
    data = content["data"]
    assert data["space"]["space_id"] == HALL and data["candidate_hosts"]
    assert data["existing_devices"]
    assert {d["space_id"] for d in data["existing_devices"]} == {HALL}
    ((bad, is_error),) = call(
        world, ("ifc_get_placement_context", {"project_id": world.pid, "space_id": "x" * 22})
    )
    assert is_error and bad["issues"][0]["code"] == "INVALID_TOOL_CALL"


def test_in_review_only_modify_works_without_a_session(tmp_path):
    """§4: ngoài phiên, tool ngữ cảnh IFC bị từ chối; đọc và sửa draft chạy được khi
    ``in_review`` (kỹ sư phản hồi) qua đường sửa draft của Orchestrator, stage giữ ``in_review``."""
    world = open_world(tmp_path)
    try:
        args = {"project_id": world.pid, "stage": "devices"}
        light = first(world, "light")
        ((submit, is_error),) = call(world, ("stage_submit", args))
        assert not is_error and submit["data"]["status"] == "in_review"

        ((content, is_error),) = call(
            world, ("ifc_get_placement_context", {"project_id": world.pid, "space_id": HALL})
        )
        assert is_error and content["issues"][0]["data"]["reason"] == "no_open_session"
        # V10: đọc draft chạy được khi in_review (AI đọc lại giữa các lần sửa theo góp ý).
        ((content, is_error),) = call(world, ("placement_get_draft", {"project_id": world.pid}))
        assert not is_error and content["data"]["version"]

        version = world.backend.revisions.stage_state(world.pid, Stage.DEVICES).draft_version
        stale, is_error = modify(
            world,
            {
                "op": "set",
                "entity_id": light["device_id"],
                "path": "position_m",
                "value": moved(light),
            },
            version=version - 1,
        )
        assert is_error and stale["issues"][0]["code"] == "VERSION_CONFLICT"
        content, is_error = modify(
            world,
            {
                "op": "set",
                "entity_id": light["device_id"],
                "path": "position_m",
                "value": moved(light),
            },
            version=version,
        )
        assert not is_error and content["data"]["version"] == version + 1
        stage = world.backend.revisions.stage_state(world.pid, Stage.DEVICES)
        assert (stage.status, stage.draft_version) == ("in_review", version + 1)
    finally:
        world.api.__exit__(None, None, None)


def test_host_renames_a_switch_and_the_name_is_kept(world):
    """N1: AI đổi tên công tắc trả ok thì tên mới phải nằm trong bản nháp (trước đây bị bước
    đặt tên tự động ghi đè)."""
    before = draft(world)["data"]["version"]
    switch = first(world, "switch")
    content, is_error = modify(
        world,
        {"op": "set", "entity_id": switch["device_id"], "path": "name", "value": "CT cửa chính"},
        version=before,
    )
    assert not is_error, content
    (after,) = draft(world, entity_ids=[switch["device_id"]])["data"]["items"]
    assert after["name"] == "CT cửa chính"


def test_host_edit_without_change_is_an_error_and_saves_nothing(world):
    """V9: sửa không đổi gì → lỗi rõ ràng, không thêm version."""
    light = first(world, "light")
    rename = {"op": "set", "entity_id": light["device_id"], "path": "name", "value": "Đèn trần A"}
    content, is_error = modify(world, rename, version=draft(world)["data"]["version"])
    assert not is_error, content
    before = draft(world)["data"]["version"]
    content, is_error = modify(world, rename, version=before)
    assert is_error and "không làm thay đổi" in content["issues"][0]["message"]
    assert draft(world)["data"]["version"] == before
