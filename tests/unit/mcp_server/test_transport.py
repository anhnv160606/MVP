"""M01 — tách cổng và chặn Host/Origin lạ (docs/mcp-architecture.md §2, §6), không mở socket.

- App MCP (cổng 8001) chỉ có ``/mcp``; app Workbench (cổng 8000) không có ``/mcp``.
- Cả hai từ chối ``Host`` lạ (421) và ``Origin`` lạ (403); WebSocket Workbench cũng vậy.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from api.app import create_app
from mcp_server.server import build_adapter, create_http_app, create_server
from tests.support.mcp_harness import make_backend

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


@pytest.fixture
def apps(tmp_path):
    settings, _client, backend = make_backend(tmp_path)
    settings = settings.model_copy(update={"allowed_hosts": ["127.0.0.1", "localhost", "[::1]"]})
    mcp_app = create_http_app(create_server(build_adapter(settings, backend)), settings)
    workbench = create_app(settings, backend=backend)
    with (
        TestClient(mcp_app, base_url="http://127.0.0.1:8001") as mcp,
        TestClient(workbench, base_url="http://127.0.0.1:8000") as wb,
    ):
        yield mcp, wb


def test_mcp_endpoint_accepts_localhost(apps):
    mcp, _wb = apps
    response = mcp.post("/mcp", json=INIT, headers=MCP_HEADERS)
    assert response.status_code == 200, response.text
    assert "electrical-design" in response.text


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example:8001", "attacker:80"])
def test_mcp_rejects_foreign_host(apps, host):
    mcp, _wb = apps
    response = mcp.post("/mcp", json=INIT, headers={**MCP_HEADERS, "host": host})
    assert response.status_code == 421


@pytest.mark.parametrize(
    "origin", ["http://evil.example", "https://localhost.evil.example", "null"]
)
def test_mcp_rejects_foreign_origin(apps, origin):
    mcp, _wb = apps
    response = mcp.post("/mcp", json=INIT, headers={**MCP_HEADERS, "origin": origin})
    assert response.status_code == 403


def test_mcp_port_does_not_serve_workbench_routes(apps):
    mcp, _wb = apps
    for path in ("/", "/health", "/projects", "/static/app.js", "/docs"):
        assert mcp.get(path).status_code == 404, path


def test_workbench_port_does_not_serve_mcp(apps):
    _mcp, wb = apps
    assert wb.get("/health").status_code == 200
    assert wb.post("/mcp", json=INIT, headers=MCP_HEADERS).status_code in {404, 405}
    assert wb.get("/mcp").status_code == 404


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "127.0.0.1.nip.io:8000"])
def test_workbench_rejects_foreign_host(apps, host):
    _mcp, wb = apps
    response = wb.get("/health", headers={"host": host})
    assert response.status_code == 421
    assert response.json()["error"]["code"] == "INVALID_HOST"


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "[::1]:8000", "LOCALHOST"])
def test_workbench_accepts_local_host(apps, host):
    _mcp, wb = apps
    assert wb.get("/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("origin", ["http://evil.example", "null", "file://"])
def test_workbench_rejects_foreign_origin(apps, origin):
    _mcp, wb = apps
    response = wb.post("/projects", headers={"origin": origin})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "INVALID_ORIGIN"


def test_workbench_accepts_own_origin(apps):
    _mcp, wb = apps
    response = wb.get("/health", headers={"origin": "http://127.0.0.1:8000"})
    assert response.status_code == 200


def test_workbench_websocket_rejects_foreign_origin(apps):
    _mcp, wb = apps
    path = "/projects/00000000-0000-4000-8000-0000000000ff/events"
    with pytest.raises(WebSocketDisconnect) as closed:
        with wb.websocket_connect(path, headers={"origin": "http://evil.example"}):
            pass
    assert closed.value.code == 1008
