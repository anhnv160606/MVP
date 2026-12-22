"""M08 — xác thực ``/mcp`` khi ra ngoài localhost (``mcp_server/auth.py``)."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from config.settings import Settings
from mcp_server import cli
from mcp_server.auth import auth_problem, exposed
from mcp_server.server import build_adapter, create_http_app, create_server
from tests.support.mcp_harness import full_playbook_backend

TOKEN = "t" * 40
PUBLIC = "https://abc.example.net/mcp"
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    },
}
HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "Host": "abc.example.net",
}


@pytest.mark.parametrize(
    ("kwargs", "is_exposed"),
    [
        ({}, False),
        ({"mcp_host": "0.0.0.0"}, True),
        ({"mcp_public_url": PUBLIC}, True),
        ({"mcp_public_url": "http://127.0.0.1:8001/mcp"}, False),
    ],
)
def test_exposed(kwargs, is_exposed):
    assert exposed(Settings(_env_file=None, **kwargs)) is is_exposed


def test_auth_problem_requires_long_token_when_exposed():
    assert auth_problem(Settings(_env_file=None)) is None
    assert "MCP_AUTH_TOKEN" in auth_problem(Settings(_env_file=None, mcp_public_url=PUBLIC))
    assert "32" in auth_problem(Settings(_env_file=None, mcp_auth_token="short"))
    assert (
        auth_problem(Settings(_env_file=None, mcp_public_url=PUBLIC, mcp_auth_token=TOKEN)) is None
    )


def test_serve_refuses_public_url_without_token(monkeypatch):
    monkeypatch.setattr("config.logging.configure_logging", lambda settings: None)
    started = []
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: started.append(a))
    assert cli.serve(Settings(_env_file=None, mcp_public_url=PUBLIC)) == 2
    assert started == []


def test_tunnel_requests_need_bearer_and_workbench_paths_are_404(tmp_path):
    settings, _client, backend = full_playbook_backend(tmp_path)
    public = Settings(_env_file=None, mcp_auth_token=TOKEN, mcp_public_url=PUBLIC)
    app = create_http_app(create_server(build_adapter(settings, backend)), public)
    with TestClient(app, base_url="https://abc.example.net") as client:
        missing = client.post("/mcp", json=INIT, headers=HEADERS)
        assert missing.status_code == 401
        assert missing.headers["www-authenticate"].startswith("Bearer")
        wrong = client.post("/mcp", json=INIT, headers={**HEADERS, "Authorization": "Bearer x"})
        assert wrong.status_code == 401
        ok = client.post("/mcp", json=INIT, headers={**HEADERS, "Authorization": f"Bearer {TOKEN}"})
        assert ok.status_code == 200
        for path in ("/", "/projects", "/static/app.js", "/projects/x/stages/devices/approve"):
            assert client.get(path, headers=HEADERS).status_code == 404


def test_token_command_prints_long_random_token(capsys):
    assert cli.main(["token"]) == 0
    first = capsys.readouterr().out.strip()
    cli.main(["token"])
    assert len(first) >= 32 and first != capsys.readouterr().out.strip()
