"""M02 — luồng chuẩn §3 của docs/mcp-architecture.md bằng client MCP giả lập (không gọi LLM).

Kỹ sư tạo project và nộp bảng hỏi ở Workbench → host mở phiên ``devices`` qua MCP (engine thật trên IFC
mẫu, brief thật) → mất chat, gọi lại ``stage_start`` → ``stage_submit`` lấy ``review_url`` → kỹ sư mở
link, duyệt ở Workbench → host xác nhận bằng ``pipeline_get_status``.

MCP và Workbench dùng chung store nhưng mỗi bên một ``Orchestrator`` (như hai tiến trình).
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from mcp_server.server import build_adapter, create_server
from tests.integration.api.test_stage_routes import (
    HALL,
    create_project,
    make_app,
    stage_of,
    submit_questionnaire,
)
from tests.support.mcp_harness import run_client
from workflow.host_tools import HostTools


def test_host_runs_devices_session_and_engineer_approves_in_workbench(tmp_path):
    application, _client, settings = make_app(tmp_path)
    with TestClient(application) as api:
        pid = create_project(api)
        submit_questionnaire(api, pid)

        tools = HostTools(application.state.backend, settings)  # tiến trình MCP
        server = create_server(build_adapter(settings, tools=tools))
        args = {"project_id": pid, "stage": "devices"}

        async def host(client):
            out = {}
            for key, name, arguments in (
                ("start", "stage_start", args),
                ("resume", "stage_start", args),  # mất chat: lấy lại phiên
                ("submit", "stage_submit", args),
            ):
                result = await client.call_tool(name, arguments)
                assert not result.is_error, (name, result.structured_content)
                out[key] = result.structured_content["data"]
            return out

        out = run_client(server, host)
        start = out["start"]
        assert not start["resumed"] and "lưu bản nháp 1" in start["engine_summary"]
        rooms = {row[0]: row for row in start["brief"]["rooms"]}
        assert rooms[HALL][4]  # engine đã đặt thiết bị cho sảnh
        assert "pipeline_propose_change" in start["tools"]
        assert out["resume"]["resumed"]
        assert out["resume"]["session"]["session_id"] == start["session"]["session_id"]

        submit = out["submit"]
        assert submit["status"] == "in_review" and submit["saved"]
        assert stage_of(api, pid, "devices")["status"] == "in_review"

        # Kỹ sư mở review_url (trang Workbench, không token) rồi duyệt.
        path = submit["review_url"].removeprefix(settings.workbench_url.rstrip("/"))
        assert path == f"/?project={pid}&stage=devices&version=1"  # M07: kèm version
        assert api.get(path).status_code == 200
        draft = api.get(f"/projects/{pid}/stages/devices/draft").json()
        assert draft["version"] == 1  # phiên chỉ lưu bản nháp của engine
        approved = api.post(
            f"/projects/{pid}/stages/devices/approve",
            json={"plan_id": draft["plan_id"], "version": draft["version"]},
        )
        assert approved.status_code == 200, approved.text

        async def confirm(client):
            result = await client.call_tool("pipeline_get_status", {"project_id": pid})
            return result.structured_content["data"]

        status = run_client(server, confirm)
        assert next(s for s in status["stages"] if s["stage"] == "devices")["status"] == "approved"
