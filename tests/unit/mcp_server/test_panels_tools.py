"""M05 — tool MCP của stage ``panels`` (``panel_get_draft``, ``panel_modify_draft``) qua client MCP.

Fake Supabase, nhà mẫu, engine thật: bốn engine đặt thiết bị (M12–M15) rồi engine tủ điện (M20) với
playbook giả ``add_full_panel_playbook``. Host chỉ đọc, giải thích, sửa nhỏ; không chọn cây tủ, không
đụng khóa của kỹ sư (M25). Test chạy theo thứ tự trong file trên một phiên dùng chung.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from contracts.common import Stage
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import (
    LIVING,
    create_project,
    full_playbook_backend,
    run_client,
    submit_survey,
)
from tests.support.panel_playbook import add_full_panel_playbook
from workflow.host_tools import HostTools

PANEL_TOOLS = {"panel_get_draft", "panel_modify_draft"}


def call(world, *steps):
    async def scenario(client):
        out = []
        for name, arguments in steps:
            result = await client.call_tool(name, {"project_id": world.pid, **arguments})
            out.append((result.structured_content, result.is_error))
        return out

    return run_client(world.server, scenario)


def one(world, name, **arguments):
    ((result, error),) = call(world, (name, arguments))
    return result, error


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """devices có bản nháp → host gọi panels khi chưa có tủ tổng → kỹ sư đặt tủ tổng → phiên panels mở."""
    settings, client, backend = full_playbook_backend(tmp_path_factory.mktemp("m05"))
    add_full_panel_playbook(client)
    api = TestClient(create_app(settings, backend=backend))
    api.__enter__()
    pid = create_project(settings, backend, name="mcp-m05")
    submit_survey(api, pid)
    tools = HostTools(backend, settings)
    w = SimpleNamespace(
        api=api,
        client=client,
        backend=backend,
        pid=pid,
        server=create_server(build_adapter(settings, tools=tools)),
    )
    for name in ("stage_start", "stage_submit"):
        result, error = one(w, name, stage="devices")
        assert not error, result
    w.missing = one(w, "stage_start", stage="panels")
    spaces, _ = one(w, "ifc_get_spaces")
    living = next(s for s in spaces["data"] if s["space_id"] == LIVING)
    # M25: host tự đặt tủ tổng trước; sau đó kỹ sư dời và khóa.
    spot = {
        "storey_id": living["storey_id"],
        "x_m": living["bbox"]["max"]["x"] - 0.02,
        "y_m": living["bbox"]["min"]["y"] + 1.5,
        "mounting": "surface",
    }
    w.tried = one(w, "panel_place_main", **spot)
    w.untouched = backend.revisions.latest(pid, Stage.PANELS)
    w.unasked = one(w, "panel_place_main", **spot, dry_run=False)
    said = "đặt tủ tổng cạnh cửa phòng khách"
    w.placed = one(w, "panel_place_main", **spot, dry_run=False, request_quote=said)
    w.agent_main = backend.revisions.latest(pid, Stage.PANELS)
    placed = api.post(
        f"/projects/{pid}/stages/panels/main-panel",
        json={
            "storey_id": living["storey_id"],
            "x_m": living["bbox"]["max"]["x"] - 0.02,
            "y_m": living["bbox"]["min"]["y"] + 2.5,
            "mounting": "surface",
            "expected_version": 1,
        },
    )
    assert placed.status_code == 200, placed.text
    w.refused = one(
        w, "panel_place_main", **spot, expected_version=2, dry_run=False, request_quote=said
    )
    w.start = one(w, "stage_start", stage="panels")
    yield w
    api.__exit__(None, None, None)


def version_of(world) -> int:
    return int(world.backend.revisions.latest(world.pid, Stage.PANELS)["version"])


def test_start_without_main_panel_names_what_the_engineer_must_do(world):
    result, error = world.missing
    assert error
    issue = result["issues"][0]
    assert issue["code"] == "INVALID_TRANSITION"
    assert issue["data"]["reason"] == "main_panel_missing"
    assert "Workbench" in issue["message"] and "tủ tổng" in issue["message"]


def test_host_places_the_main_panel_until_the_engineer_locks_it(world):
    tried, error = world.tried
    assert not error and tried["data"]["saved"] is False and world.untouched is None
    placed, error = world.placed
    assert not error and placed["data"]["version"] == 1, placed
    (main,) = world.agent_main["payload"]["panels"]
    # M40: vị trí tủ tổng là lời kỹ sư nên thành khóa của kỹ sư; thiếu câu trích thì không lưu.
    assert world.unasked[1] and "request_quote" in world.unasked[0]["issues"][0]["message"]
    assert main["meta"]["locked_fields"] == ["location", "storey_id"]
    assert main["meta"]["agent_locked_fields"] == [] and main["meta"]["origin"] == "engineer"
    assert world.agent_main["created_by"] == "agent"
    refused, error = world.refused  # kỹ sư đã dời và khóa
    assert error and refused["issues"][0]["code"] == "LOCK_CONFLICT"


def test_start_runs_the_engine_and_lists_only_panel_tools(world):
    result, error = world.start
    assert not error, result
    assert set(result["data"]["tools"]) == PANEL_TOOLS | {
        "pipeline_get_status",
        "pipeline_propose_change",
        "draft_get_form",
    }
    assert result["data"]["engine_summary"].startswith("Đã dựng")
    latest = world.backend.revisions.latest(world.pid, Stage.PANELS)
    assert latest["validation"]["valid"] is True


def test_get_draft_pages_sections_compactly(world):
    circuits, error = one(world, "panel_get_draft", section="circuits", limit=3)
    assert not error, circuits
    data, page = circuits["data"], circuits["page"]
    assert page["total"] == data["summary"]["circuits"] > 3 and page["next_offset"] == 3
    assert len(data["items"]) == 3 and data["version"] == version_of(world)
    assert all(
        "device_count" in c and "device_ids" not in c and "meta" not in c for c in data["items"]
    )
    assert data["summary"]["rationale"] and "panel_tree_mode" in data["summary"]
    wanted = data["items"][0]["circuit_id"]
    full, _ = one(world, "panel_get_draft", section="circuits", entity_ids=[wanted])
    assert [c["circuit_id"] for c in full["data"]["items"]] == [wanted]
    assert full["data"]["items"][0]["device_ids"]  # entity_ids → đủ device_ids
    panels, _ = one(world, "panel_get_draft", section="panels")
    assert any(p["role"] == "main" for p in panels["data"]["items"])
    bad, error = one(world, "panel_get_draft", section="cap")
    assert error and bad["issues"][0]["code"] == "INVALID_TOOL_CALL"


def test_host_cannot_touch_what_the_engineer_locked_on_the_main_panel(world):
    """Kỹ sư đặt tủ tổng → vị trí bị khóa; host không dời, không mở khóa, không ai xóa được tủ tổng."""
    panels, _ = one(world, "panel_get_draft", section="panels")
    main = next(p for p in panels["data"]["items"] if p["role"] == "main")
    assert "location" in main["locked_fields"] and "agent_locked_fields" not in main
    before = version_of(world)
    for operation, code in (
        ({"op": "set", "path": "location.position_m", "value": {"x": 0, "y": 0, "z": 1}}, "LOCK"),
        ({"op": "unlock", "path": "location"}, "LOCK"),
        ({"op": "lock", "path": "name"}, "LOCK"),
        ({"op": "remove"}, "LOCK"),
    ):
        base = {"entity_type": "panel", "entity_id": main["panel_id"], "reason": "thử"}
        result, error = one(
            world,
            "panel_modify_draft",
            expected_version=before,
            operations=[{**base, **operation}],
        )
        assert error and result["issues"][0]["code"].startswith(code), result
    assert version_of(world) == before


def test_host_adds_and_removes_a_storey_panel(world):
    """M25: thêm tủ bằng form (feeder tự sinh), rồi xóa: mạch và feeder về như cũ."""
    form, error = one(world, "draft_get_form", stage="panels", entity_type="panel")
    assert not error, form
    given = {k: form["data"]["values"][k] for k in ("storey_id", "upstream_panel_id", "phases")}
    result, error = one(
        world,
        "panel_modify_draft",
        expected_version=version_of(world),
        operations=[{"op": "add", "entity_type": "panel", "reason": "kỹ sư nhờ",
                     "value": {**given, "name": "Tủ AI"}}],
    )  # fmt: skip
    assert not error, result
    payload = world.backend.revisions.latest(world.pid, Stage.PANELS)["payload"]
    panel = next(p for p in payload["panels"] if p["name"] == "Tủ AI")
    feeder = next(f for f in payload["feeders"] if f["downstream_panel_id"] == panel["panel_id"])
    for meta in (panel["meta"], feeder["meta"]):
        # M40: AI tự thêm nên không khóa (trừ tên AI đặt) và bỏ lại được
        assert meta["origin"] == "agent" and set(meta["locked_fields"]) <= {"name"}
        assert meta["agent_locked_fields"] == meta["locked_fields"]
    result, error = one(
        world,
        "panel_modify_draft",
        expected_version=version_of(world),
        operations=[{"op": "remove", "entity_type": "panel", "entity_id": panel["panel_id"],
                     "reason": "bỏ lại"}],
    )  # fmt: skip
    assert not error, result
    payload = world.backend.revisions.latest(world.pid, Stage.PANELS)["payload"]
    assert panel["panel_id"] not in {p["panel_id"] for p in payload["panels"]}
    assert feeder["feeder_id"] not in {f["feeder_id"] for f in payload["feeders"]}


def test_host_renames_a_circuit_and_a_panel_in_the_session(world):
    circuits, _ = one(world, "panel_get_draft", section="circuits", limit=1)
    panels, _ = one(world, "panel_get_draft", section="panels")
    before = version_of(world)
    circuit = circuits["data"]["items"][0]["circuit_id"]
    result, error = one(
        world,
        "panel_modify_draft",
        expected_version=before,
        operations=[
            {"op": "set", "entity_type": "circuit", "entity_id": circuit, "path": "name",
             "value": "Đèn phòng khách", "reason": "kỹ sư đặt tên"},
            {"op": "set", "entity_type": "panel", "entity_id": panels["data"]["items"][0]["panel_id"],
             "path": "name", "value": "Tủ tổng tầng 1", "reason": "kỹ sư đặt tên"},
        ],
    )  # fmt: skip
    assert not error, result
    assert result["data"]["version"] == before + 1 and result["data"]["valid"] is True
    latest = world.backend.revisions.latest(world.pid, Stage.PANELS)
    names = {c["circuit_id"]: c["name"] for c in latest["payload"]["circuits"]}
    assert names[circuit] == "Đèn phòng khách"
    state = world.backend.revisions.stage_state(world.pid, Stage.PANELS)
    assert state.status == "running"  # trong phiên: sửa thẳng draft


def test_stale_version_is_a_version_conflict(world):
    stale = version_of(world) - 1
    circuits, _ = one(world, "panel_get_draft", section="circuits", limit=1)
    result, error = one(
        world,
        "panel_modify_draft",
        expected_version=stale,
        operations=[{"op": "set", "entity_type": "circuit",
                     "entity_id": circuits["data"]["items"][0]["circuit_id"], "path": "name",
                     "value": "x", "reason": "thử"}],
    )  # fmt: skip
    assert error and result["issues"][0]["code"] == "VERSION_CONFLICT"


def test_in_review_engineer_lock_wins_and_feedback_reaches_the_next_brief(world):
    submitted, error = one(world, "stage_submit", stage="panels")
    assert not error and submitted["data"]["status"] == "in_review"
    circuits, error = one(world, "panel_get_draft", section="circuits", limit=2)
    assert not error and len(circuits["data"]["items"]) == 2  # M40: đọc được ngoài phiên
    latest = world.backend.revisions.latest(world.pid, Stage.PANELS)
    circuit = latest["payload"]["circuits"][1]["circuit_id"]
    other = latest["payload"]["circuits"][2]["circuit_id"]
    edited = world.api.post(
        f"/projects/{world.pid}/stages/panels/draft/operations",
        json={"expected_version": latest["version"], "operations": [
            {"op": "set", "entity_type": "circuit", "entity_id": circuit, "path": "name",
             "value": "Tên kỹ sư", "reason": "kỹ sư sửa"}]},
    )  # fmt: skip
    assert edited.status_code == 200, edited.text
    version = version_of(world)
    locked, error = one(
        world,
        "panel_modify_draft",
        expected_version=version,
        operations=[{"op": "set", "entity_type": "circuit", "entity_id": circuit, "path": "name",
                     "value": "Tên AI", "reason": "thử"}],
    )  # fmt: skip
    assert error and locked["issues"][0]["code"] == "LOCK_CONFLICT"
    ok, error = one(
        world,
        "panel_modify_draft",
        expected_version=version,
        operations=[{"op": "set", "entity_type": "circuit", "entity_id": other, "path": "name",
                     "value": "Tên AI", "reason": "kỹ sư nhờ trong chat"}],
    )  # fmt: skip
    assert not error and ok["data"]["version"] == version + 1
    assert world.backend.revisions.stage_state(world.pid, Stage.PANELS).status == "in_review"

    # Phản hồi kỹ sư (đề xuất đã chấp nhận nhắm panels) vào brief của lượt stage_start sau.
    proposals = world.backend.proposals
    created = proposals.create(
        world.pid,
        created_by="agent",
        source_stage=Stage.ROUTING,
        target_stage=Stage.PANELS,
        reason="Tách mạch ổ cắm bếp để giảm sụt áp",
        evidence=[],
        suggested_actions=["Tách mạch ổ cắm bếp thành hai mạch"],
    )
    proposals.decide(world.pid, str(created["id"]), "accepted", datetime.now(UTC).isoformat())
    rerun, error = one(world, "stage_start", stage="panels")
    assert not error, rerun
    feedback = rerun["data"]["engineer_feedback"]
    assert "Tách mạch ổ cắm bếp thành hai mạch" in feedback
    assert rerun["data"]["brief"].get("engineer_feedback") == feedback
    after = world.backend.revisions.latest(world.pid, Stage.PANELS)
    names = {c["circuit_id"]: c["name"] for c in after["payload"]["circuits"]}
    assert names[circuit] == "Tên kỹ sư"  # engine chạy lại giữ chỗ kỹ sư khóa
