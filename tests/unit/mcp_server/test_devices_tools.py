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
from contracts.common import Stage, canonical_hash
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import (
    ASKED,
    HALL,
    LIVING,
    M03_TOOLS,
    create_project,
    full_playbook_backend,
    run_client,
    submit_survey,
)
from workflow import pipeline
from workflow.host_tools import HostTools

COMPACT_KEYS = {
    "device_id",
    "device_type",
    "name",
    "space_id",
    "position_m",
    "mounting_height_m",
    "controls_device_ids",
    "linked_device_ids",
    "locked_fields",
    "agent_locked_fields",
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


def modify(world, *operations, version=None, **why):
    version = version if version is not None else draft(world)["data"]["version"]
    ops = [{"entity_type": "device", "reason": "kỹ sư yêu cầu", **op} for op in operations]
    ((content, is_error),) = call(
        world,
        (
            "placement_modify_draft",
            {"project_id": world.pid, "expected_version": version, "operations": ops, **why},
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
    assert len(json.dumps(data["items"])) < 400 * len(data["items"])

    page = draft(world, limit=5)
    assert len(page["data"]["items"]) == 5 and page["page"]["next_offset"] == 5
    hall = draft(world, space_id=HALL)["data"]["items"]
    assert hall and {i["space_id"] for i in hall} == {HALL}


def test_host_adds_edits_and_removes_an_outlet_like_the_engineer(world):
    """M25: thêm dạng gọn (điểm + phòng), sửa qua form, xóa; engine không còn giữ riêng ổ cắm."""
    outlet = first(world, "outlet")
    spot = outlet["position_m"]
    given = {
        "device_type": "outlet",
        "space_id": outlet["space_id"],
        "x_m": spot["x"],
        "y_m": spot["y"],
    }
    ask = {"project_id": world.pid, "stage": "devices", "entity_type": "device", "values": given}
    ((form, is_error),) = call(world, ("draft_get_form", ask))
    assert not is_error, form
    assert {"x_m", "y_m", "name", "terminal_class_id"} <= {f["key"] for f in form["data"]["fields"]}
    known = {i["device_id"] for i in draft(world)["data"]["items"]}
    value = {**given, "name": "Ổ của AI"}
    content, is_error = modify(world, {"op": "add", "value": value})
    assert not is_error, content
    (added,) = [i for i in draft(world)["data"]["items"] if i["device_id"] not in known]
    assert added["name"] == "Ổ của AI" and "position_m" not in added.get("locked_fields", [])
    edit = {"op": "set", "entity_id": added["device_id"], "path": "form"}
    content, is_error = modify(world, {**edit, "value": {"name": "Ổ TV"}})
    assert not is_error, content
    content, is_error = modify(world, {**edit, "value": {"khong_co": 1}})
    assert is_error and content["issues"][0]["code"] == "INVALID_TOOL_CALL"
    content, is_error = modify(world, {"op": "remove", "entity_id": added["device_id"]})
    assert not is_error, content
    assert {i["device_id"] for i in draft(world)["data"]["items"]} == known


@pytest.mark.parametrize("device_type", ["outlet", "junction_box", "appliance"])
def test_host_renames_engine_devices(world, device_type):
    target = first(world, device_type)
    op = {"op": "set", "entity_id": target["device_id"], "path": "name", "value": "Tên AI"}
    content, is_error = modify(world, op)
    assert not is_error, content
    (after,) = draft(world, entity_ids=[target["device_id"]])["data"]["items"]
    assert after["name"] == "Tên AI" and after["agent_locked_fields"] == ["name"]


def test_host_moves_a_light_on_its_own_without_locking_it(world):
    """M40: AI tự chỉnh thì không khóa; kỹ sư yêu cầu thì thành khóa của kỹ sư (test dưới)."""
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
    assert "locked_fields" not in after and "agent_locked_fields" not in after
    stage = world.backend.revisions.stage_state(world.pid, Stage.DEVICES)
    assert (stage.status, stage.draft_version) == ("running", before + 1)


def test_an_edit_the_engineer_asked_for_becomes_an_engineer_lock(world):
    light = first(world, "light")
    op = {"op": "set", "entity_id": light["device_id"], "path": "position_m",
          "value": moved(light)}  # fmt: skip
    content, is_error = modify(world, op, basis="engineer_request")
    assert is_error and "request_quote" in content["issues"][0]["message"]
    content, is_error = modify(world, op, **ASKED)
    assert not is_error, content
    (after,) = draft(world, entity_ids=[light["device_id"]])["data"]["items"]
    assert after["locked_fields"] == ["position_m"] and "agent_locked_fields" not in after
    row = world.backend.revisions.latest(world.pid, Stage.DEVICES)
    assert row["payload_hash"] == canonical_hash(row["payload"])
    assert row["validation"]["validated_payload_hash"] == row["payload_hash"]
    ((listed, _),) = call(world, ("design_changes", {"project_id": world.pid, "limit": 1}))
    [found] = listed["data"]
    assert (found["basis"], found["request_quote"]) == tuple(ASKED.values())
    # đã là khóa của kỹ sư: AI không đổi hay mở được nữa
    for again in ({**op, "value": light["position_m"]}, {**op, "op": "unlock"}):
        content, is_error = modify(world, again, **ASKED)
        assert is_error and content["issues"][0]["code"] == "LOCK_CONFLICT"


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


def test_compact_placement_context_has_only_walls_openings_and_furniture(world):
    def context(space_id, **extra):
        arguments = {"project_id": world.pid, "space_id": space_id, **extra}
        ((content, is_error),) = call(world, ("ifc_get_placement_context", arguments))
        assert not is_error, content
        return content["data"]

    full, brief = context(LIVING), context(LIVING, compact=True)
    assert set(brief) == {"space_id", "walls", "openings", "furniture"}
    assert [w["wall_id"] for w in brief["walls"]] == [w["wall_id"] for w in full["candidate_hosts"]]
    assert [o["element_id"] for o in brief["openings"]] == [
        o["element_id"] for o in full["openings"]
    ]
    assert [f["element_id"] for f in brief["furniture"]] == [
        f["element_id"] for f in full["furniture_hints"]
    ]
    assert brief["walls"] and brief["openings"] and brief["furniture"]
    wall, source = brief["walls"][0], full["candidate_hosts"][0]
    assert wall["start_m"] == pytest.approx([source["start"]["x"], source["start"]["y"]], abs=1e-3)
    assert len(json.dumps(brief)) < len(json.dumps(full)) / 2
    ((bad, is_error),) = call(
        world,
        (
            "ifc_get_placement_context",
            {"project_id": world.pid, "space_id": "x" * 22, "compact": True},
        ),
    )
    assert is_error and bad["issues"][0]["code"] == "INVALID_TOOL_CALL"


def test_reads_work_on_the_draft_a_cancelled_session_left(tmp_path):
    """Phiên bị hủy nhưng đã lưu bản nháp: stage là "có bản nháp", đọc được không cần phiên."""
    world = open_world(tmp_path)
    try:
        ((closed, is_error),) = call(
            world, ("stage_cancel", {"project_id": world.pid, "stage": "devices"})
        )
        assert not is_error, closed
        assert world.backend.revisions.stage_state(world.pid, Stage.DEVICES).status == "in_review"
        for name, extra in (
            ("placement_get_draft", {}),
            ("ifc_get_placement_context", {"space_id": HALL, "compact": True}),
        ):
            ((content, is_error),) = call(world, (name, {"project_id": world.pid, **extra}))
            assert not is_error, content
    finally:
        world.api.__exit__(None, None, None)


def test_in_review_context_and_modify_work_without_a_session(tmp_path):
    """§4: ``in_review`` (kỹ sư phản hồi) không cần phiên: ``placement_get_draft`` và
    ``ifc_get_placement_context`` đọc được, ``placement_modify_draft`` đi đường sửa draft của
    Orchestrator, stage giữ ``in_review``."""
    world = open_world(tmp_path)
    try:
        args = {"project_id": world.pid, "stage": "devices"}
        light = first(world, "light")
        ((submit, is_error),) = call(world, ("stage_submit", args))
        assert not is_error and submit["data"]["status"] == "in_review"

        before = world.backend.revisions.stage_state(world.pid, Stage.DEVICES)
        content = draft(world, entity_ids=[light["device_id"]])
        assert content["data"]["version"] == before.draft_version
        assert content["data"]["items"] == [light]
        room = {"project_id": world.pid, "space_id": HALL}
        for extra in ({}, {"compact": True}):
            ((content, is_error),) = call(world, ("ifc_get_placement_context", {**room, **extra}))
            assert not is_error, content
        assert world.backend.revisions.stage_state(world.pid, Stage.DEVICES) == before

        version = before.draft_version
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
