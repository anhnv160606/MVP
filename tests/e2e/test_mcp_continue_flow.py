"""M40 — host giả lập đi hết bốn giai đoạn qua MCP rồi sửa ngược giai đoạn trước (không gọi LLM).

Engine thật trên nhà DXF mẫu. Kỹ sư chỉ nộp bảng hỏi; mọi việc còn lại là tool MCP. Không tool nào duyệt
cuối, ghi IFC hay xuất.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.app import create_app
from contracts.common import Stage
from mcp_server.server import build_adapter, create_server
from tests.support.free_flow import STAGES, create_dxf_project, statuses
from tests.support.mcp_harness import ASKED, full_playbook_backend, run_client
from tests.support.panel_playbook import add_full_panel_playbook
from tests.support.routing_playbook import add_routing_playbook
from tests.support.sizing_playbook import add_sizing_playbook
from workflow.host_tools import HostTools


def test_host_goes_through_all_stages_and_edits_an_earlier_one(tmp_path):
    settings, client, backend = full_playbook_backend(tmp_path)
    add_full_panel_playbook(client)
    add_routing_playbook(client)
    add_sizing_playbook(client)
    with TestClient(create_app(settings, backend=backend)) as api:
        pid = create_dxf_project(api, "Host đi hết luồng")
        server = create_server(build_adapter(settings, tools=HostTools(backend, settings)))

        def host(name, **arguments):
            async def scenario(session):
                result = await session.call_tool(name, {"project_id": pid, **arguments})
                return result.structured_content, result.is_error

            return run_client(server, scenario)

        def ok(name, **arguments):
            content, is_error = host(name, **arguments)
            assert not is_error, (name, content)
            return content["data"]

        ok("stage_start", stage="devices")
        busy, is_error = host("stage_continue", stage="devices", expected_version=1)
        assert is_error and busy["issues"][0]["code"] == "INVALID_TRANSITION"
        ok("stage_submit", stage="devices")
        went = ok("stage_continue", stage="devices", expected_version=1)
        # Chưa có tủ tổng: chuyển sang panels và nói việc còn thiếu, không phải lỗi.
        assert went["current_stage"] == "panels" and "panel_place_main" in went["next_step"]
        assert went["last_error"] is None

        rooms = ok("ifc_get_spaces")
        living = next(r for r in rooms if r["long_name"] == "PHÒNG KHÁCH")
        ok("panel_place_main", storey_id=living["storey_id"], x_m=3.0, y_m=0.13,
           mounting="surface", dry_run=False, request_quote="tủ tổng ở phòng khách")  # fmt: skip
        ok("stage_start", stage="panels")
        ok("stage_submit", stage="panels")
        for stage, following in (("panels", "routing"), ("routing", "sizing")):
            version = backend.revisions.latest(pid, stage)["version"]
            went = ok("stage_continue", stage=stage, expected_version=version)
            assert went["current_stage"] == following and went["last_error"] is None
            assert statuses(api, pid)[following] == "in_review"
        assert "Duyệt cuối" in went["next_step"] and went["blockers"] == []

        # Đang ở sizing: tự ý dời ổ cắm bị từ chối; kỹ sư yêu cầu thì được và chỉ mạch đó đi lại.
        latest = backend.revisions.latest(pid, Stage.DEVICES)
        panels = backend.revisions.latest(pid, Stage.PANELS)["payload"]
        circuit_of = {i: c["circuit_id"] for c in panels["circuits"] for i in c["device_ids"]}
        edited = None
        for outlet in latest["payload"]["devices"]:
            if outlet["device_type"] != "outlet" or outlet["device_id"] not in circuit_of:
                continue
            at = outlet["position_m"]
            op = {"op": "set", "entity_type": "device", "entity_id": outlet["device_id"],
                  "path": "form", "value": {"x_m": round(at["x"] + 0.3, 3), "y_m": at["y"]},
                  "reason": "dời ổ cắm"}  # fmt: skip
            call = {"expected_version": latest["version"], "operations": [op]}
            refused, is_error = host("placement_modify_draft", **call)
            assert is_error and refused["issues"][0]["code"] == "PROPOSAL_REQUIRED"
            assert "engineer_request" in refused["issues"][0]["message"]
            _content, is_error = host("placement_modify_draft", **call, **ASKED)
            now = backend.revisions.latest(pid, Stage.DEVICES)
            found = {d["device_id"]: d for d in now["payload"]["devices"]}[outlet["device_id"]]
            if not is_error and found["position_m"] != at:
                edited = found
                break
            latest = now
        assert edited is not None and edited["meta"]["agent_locked_fields"] == []
        assert edited["meta"]["locked_fields"]
        assert statuses(api, pid)["routing"] == "stale"
        done = ok("design_recompute")
        assert done["result"] == "updated" and not any(s["needs_update"] for s in done["stages"])
        moved = {c["entity_id"] for c in done["changes"]["changes"] if c["entity_type"] == "route"}
        routes = backend.revisions.latest(pid, Stage.ROUTING)["payload"]["routes"]
        owners = {r["owner_id"] for r in routes if r["route_id"] in moved}
        assert owners == {circuit_of[edited["device_id"]]}
        computed, asked = ok("design_changes", limit=2)
        assert computed["basis"] == "recompute" and asked["basis"] == "engineer_request"
        assert asked["request_quote"] == ASKED["request_quote"]
        assert ok("design_recompute")["result"] == "current"

        # M42: đề xuất có số liệu; hiện thẻ không đổi bản nháp, quyết định chỉ có ở Workbench.
        before = {s: backend.revisions.latest(pid, s)["version"] for s in STAGES}
        found = ok("proposal_find")
        assert 1 <= len(found) <= 5 and all(p["metrics"] and p["problem"] for p in found)
        assert ok("pipeline_get_status")["pending_proposals"] == 0
        first = found[0]["proposal_id"]
        shown = ok("proposal_present", proposal_id=first, explanation="Bớt dây, ít sụt áp hơn")
        assert shown["status"] == "pending" and "Workbench" in shown["next_step"]
        again, is_error = host("proposal_present", proposal_id=first, explanation="lần nữa")
        assert is_error and again["issues"][0]["code"] == "INVALID_TRANSITION"
        assert ok("pipeline_get_status")["pending_proposals"] == 1
        assert {s: backend.revisions.latest(pid, s)["version"] for s in STAGES} == before

        # Đọc được mọi giai đoạn mà không mở phiên; không có đường duyệt cuối hay xuất.
        for tool in ("panel_get_draft", "routing_get_draft", "sizing_get_draft"):
            assert ok(tool, limit=1)["items"]

        async def names(session):
            return {t.name for t in (await session.list_tools()).tools}

        words = {w for name in run_client(server, names) for w in name.split("_")}
        assert not words & {"approve", "finalize", "apply", "export", "reopen"}
        assert [statuses(api, pid)[s] for s in STAGES] == ["in_review"] * 4
