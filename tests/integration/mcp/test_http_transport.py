"""M01 — MCP Streamable HTTP và cầu nối stdio trên socket thật (docs/mcp-architecture.md §2, §6, §7).

Hai server uvicorn trong cùng process test: MCP (``/mcp``) và Workbench, mỗi cái một cổng localhost
ngẫu nhiên, dùng chung fake Supabase + playbook giả. Không gọi LLM. Riêng test K2 (``ctr.ifc``) chạy
trên Supabase project test (marker ``cloud``).
"""

from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import anyio
import httpx
import pytest
import uvicorn
from mcp import Client

from api.app import create_app
from contracts.common import ErrorCode
from database.questionnaire_store import QuestionnaireStore
from mcp_server.server import build_adapter, create_http_app, create_server
from tests.support.mcp_harness import (
    HOST_TOOLS,
    READ_ONLY_TOOLS,
    create_project,
    make_backend,
)
from tests.support.shared_projects import cloud_settings
from workflow.runtime import PlacementBackend

ROOT = Path(__file__).resolve().parents[3]
UNKNOWN = "00000000-0000-4000-8000-0000000000ff"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "0"},
    },
}
MCP_HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class ServerThread:
    def __init__(self, app, port: int):  # noqa: ANN001
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> ServerThread:
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            if time.monotonic() > deadline or not self.thread.is_alive():
                raise RuntimeError("uvicorn không khởi động được")
            time.sleep(0.05)
        return self

    def __exit__(self, *_exc: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=30)


@pytest.fixture(scope="module")
def servers(tmp_path_factory):
    settings, _client, backend = make_backend(tmp_path_factory.mktemp("mcp-http"))
    project_id = create_project(settings, backend)
    mcp_port, wb_port = free_port(), free_port()
    settings = settings.model_copy(
        update={"allowed_hosts": ["127.0.0.1", "localhost", "[::1]"], "mcp_port": mcp_port}
    )
    mcp_app = create_http_app(create_server(build_adapter(settings, backend)), settings)
    workbench = create_app(settings, backend=backend)
    with ServerThread(mcp_app, mcp_port), ServerThread(workbench, wb_port):
        yield {
            "project_id": project_id,
            "mcp": f"http://127.0.0.1:{mcp_port}",
            "url": settings.mcp_url,
            "workbench": f"http://127.0.0.1:{wb_port}",
            "backend": backend,
            "settings": settings,
        }


def with_client(target, scenario):  # noqa: ANN001, ANN201
    async def main():  # noqa: ANN202
        async with Client(target) as client:
            return await scenario(client)

    return anyio.run(main)


def test_streamable_http_lists_tools_and_returns_tool_results(servers):
    project_id = servers["project_id"]

    async def scenario(client):  # noqa: ANN001, ANN202
        tools = (await client.list_tools()).tools
        status = await client.call_tool("pipeline_get_status", {"project_id": project_id})
        missing = await client.call_tool("pipeline_get_status", {"project_id": UNKNOWN})
        return tools, status, missing

    tools, status, missing = with_client(servers["url"], scenario)
    assert {tool.name for tool in tools} == HOST_TOOLS
    # Tool M01 và tool đọc của M03 chỉ đọc; tool phiên stage (M02) và placement_modify_draft là tool ghi.
    assert all(tool.annotations.read_only_hint == (tool.name in READ_ONLY_TOOLS) for tool in tools)
    assert status.is_error is False
    assert status.structured_content["data"]["phase"] == "IFC_LOADED"
    assert missing.is_error is True
    issue = missing.structured_content["issues"][0]
    assert (issue["code"], issue["entity_id"]) == (ErrorCode.INVALID_TOOL_CALL, UNKNOWN)


def test_foreign_host_and_origin_are_rejected_on_both_ports(servers):
    with httpx.Client(timeout=10) as http:
        mcp = servers["mcp"] + "/mcp"
        ok = http.post(mcp, json=INIT, headers=MCP_HEADERS)
        assert ok.status_code == 200
        host = http.post(mcp, json=INIT, headers={**MCP_HEADERS, "host": "evil.example"})
        assert host.status_code == 421
        origin = http.post(mcp, json=INIT, headers={**MCP_HEADERS, "origin": "http://evil.example"})
        assert origin.status_code == 403
        health = servers["workbench"] + "/health"
        assert http.get(health).status_code == 200
        assert http.get(health, headers={"host": "evil.example"}).status_code == 421
        assert http.get(health, headers={"origin": "http://evil.example"}).status_code == 403


def test_ports_serve_only_their_own_routes(servers):
    with httpx.Client(timeout=10) as http:
        for path in ("/", "/health", "/projects", "/static/app.js"):
            assert http.get(servers["mcp"] + path).status_code == 404, path
        assert http.get(servers["workbench"] + "/mcp").status_code == 404
        response = http.post(servers["workbench"] + "/mcp", json=INIT, headers=MCP_HEADERS)
        assert response.status_code in {404, 405}


# --- cầu nối stdio --------------------------------------------------------------------------


def start_bridge(url: str) -> subprocess.Popen[bytes]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.Popen(
        [sys.executable, "-m", "mcp_server", "stdio", "--url", url],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def read_lines(stream, out: queue.Queue) -> None:  # noqa: ANN001
    for line in iter(stream.readline, b""):
        out.put(line)
    out.put(None)


def test_stdio_bridge_stdout_carries_only_protocol_messages(servers):
    project_id = servers["project_id"]
    bridge = start_bridge(servers["url"])
    lines: queue.Queue = queue.Queue()
    reader = threading.Thread(target=read_lines, args=(bridge.stdout, lines), daemon=True)
    reader.start()
    messages = [
        INIT,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "pipeline_get_status", "arguments": {"project_id": project_id}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "ifc_get_spaces", "arguments": {"project_id": UNKNOWN}},
        },
    ]
    raw: list[bytes] = []
    responses: dict[int, dict] = {}
    try:
        for message in messages:
            bridge.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
            bridge.stdin.flush()
            if "id" not in message:
                continue
            deadline = time.monotonic() + 60
            while message["id"] not in responses:
                line = lines.get(timeout=max(0.1, deadline - time.monotonic()))
                assert line is not None, "cầu nối đóng stdout sớm"
                raw.append(line)
                parsed = json.loads(line)
                if "id" in parsed:
                    responses[parsed["id"]] = parsed
    finally:
        bridge.stdin.close()
        bridge.wait(timeout=30)
    reader.join(timeout=10)
    while (line := lines.get_nowait()) is not None:
        raw.append(line)
    stderr = bridge.stderr.read().decode("utf-8", "replace")

    for line in raw:  # stdout: chỉ thông điệp JSON-RPC, mỗi dòng một thông điệp
        assert json.loads(line)["jsonrpc"] == "2.0", line
    assert "Cầu nối stdio" in stderr
    assert responses[1]["result"]["serverInfo"]["name"] == "electrical-design"
    assert {t["name"] for t in responses[2]["result"]["tools"]} == HOST_TOOLS
    status = responses[3]["result"]
    assert status["isError"] is False
    assert status["structuredContent"]["data"]["phase"] == "IFC_LOADED"
    missing = responses[4]["result"]
    assert missing["isError"] is True
    assert missing["structuredContent"]["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_sdk_stdio_client_works_through_bridge(servers, mode):
    from mcp.client.stdio import StdioServerParameters

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server", "stdio", "--url", servers["url"]],
        cwd=str(ROOT),
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )

    async def main():  # noqa: ANN202
        async with Client(params, mode=mode) as client:
            tools = (await client.list_tools()).tools
            result = await client.call_tool("project_list", {})
            return tools, result

    tools, result = anyio.run(main)
    assert {tool.name for tool in tools} == HOST_TOOLS
    assert result.structured_content["data"][0]["project_id"] == servers["project_id"]


# --- K2: đọc IFC lớn qua HTTP ---------------------------------------------------------------


@pytest.mark.ifc
@pytest.mark.cloud
def test_ctr_building_summary_over_http_records_k2_time(
    tmp_path, cloud_config, cloud_client, ctr_cloud_project
):
    """Ghi thời gian thật của ``ifc_get_building_summary`` lần đầu trên ``ctr.ifc`` (rủi ro K2).

    Supabase project test (quyết định người dùng 2026-12-22): ``ctr.ifc`` upload một lần mỗi lượt
    (``ctr_cloud_project``); server MCP có workspace riêng, trống → lần đầu gồm cả tải IFC từ Storage.
    """
    assert ctr_cloud_project.status_code == 201, ctr_cloud_project.text
    project_id = ctr_cloud_project.project_id
    port = free_port()
    settings = cloud_settings(
        cloud_config, tmp_path / "ws", allowed_hosts=["127.0.0.1"], mcp_port=port
    )
    backend = PlacementBackend(settings, cloud_client, QuestionnaireStore(cloud_client))
    app = create_http_app(create_server(build_adapter(settings, backend)), settings)

    async def scenario(client):  # noqa: ANN001, ANN202
        started = time.perf_counter()
        summary = await client.call_tool("ifc_get_building_summary", {"project_id": project_id})
        first = time.perf_counter() - started
        started = time.perf_counter()
        spaces = await client.call_tool("ifc_get_spaces", {"project_id": project_id})
        return summary, first, spaces, time.perf_counter() - started

    with ServerThread(app, port):
        summary, first_s, spaces, spaces_s = with_client(settings.mcp_url, scenario)
    print(
        f"K2 ctr.ifc: ifc_get_building_summary lần đầu {first_s:.1f} s, ifc_get_spaces {spaces_s:.1f} s"
    )
    assert summary.is_error is False and spaces.is_error is False
    assert len(summary.structured_content["data"]["storeys"]) >= 2
    assert len(spaces.structured_content["data"]) > 0
