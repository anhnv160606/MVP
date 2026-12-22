"""M01 — lệnh ``electrical-mcp``: chỉ bind localhost, cầu nối stdio gắn phiên bản giao thức."""

from __future__ import annotations

import mcp_types as types
import pytest
from mcp.shared.inbound import MCP_PROTOCOL_VERSION_HEADER
from mcp.shared.message import SessionMessage

from config.settings import Settings
from mcp_server import cli


@pytest.mark.parametrize(
    ("host", "loopback"),
    [
        ("127.0.0.1", True),
        ("localhost", True),
        ("::1", True),
        ("[::1]", True),
        ("0.0.0.0", False),
        ("192.168.1.10", False),
        ("example.com", False),
    ],
)
def test_is_loopback(host, loopback):
    assert cli.is_loopback(host) is loopback


def test_serve_refuses_non_localhost_bind(monkeypatch):
    monkeypatch.setattr("config.logging.configure_logging", lambda settings: None)
    started = []
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: started.append(a))
    settings = Settings(_env_file=None, mcp_host="0.0.0.0")
    assert cli.serve(settings) == 2
    assert started == []


def test_default_url_is_local_mcp_port():
    assert Settings(_env_file=None).mcp_url == "http://127.0.0.1:8001/mcp"


def request(method: str, id_: int) -> SessionMessage:
    return SessionMessage(types.JSONRPCRequest(jsonrpc="2.0", id=id_, method=method, params={}))


def test_bridge_stamps_negotiated_protocol_version():
    version = cli._ProtocolVersion()
    init = version.outgoing(request("initialize", 1))
    assert init.metadata is None
    # Trước khi có kết quả initialize: chưa gắn header.
    assert version.outgoing(request("tools/list", 2)).metadata is None
    version.incoming(
        SessionMessage(
            types.JSONRPCResponse(jsonrpc="2.0", id=1, result={"protocolVersion": "2025-06-18"})
        )
    )
    stamped = version.outgoing(request("tools/list", 3))
    assert stamped.metadata.headers == {MCP_PROTOCOL_VERSION_HEADER: "2025-06-18"}
    # Kết quả của request khác không đổi phiên bản đã thỏa thuận.
    version.incoming(
        SessionMessage(types.JSONRPCResponse(jsonrpc="2.0", id=3, result={"protocolVersion": "x"}))
    )
    assert version.value == "2025-06-18"


def test_main_requires_a_command():
    with pytest.raises(SystemExit):
        cli.main([])
