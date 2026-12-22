"""M09 — MCP App chỉ đọc: ``design_view`` gắn ``ui://``, resource HTML, chữ cho host không có UI."""

from __future__ import annotations

import re

from mcp_server.apps import APP_MIME, UI_TOOLS, VIEWER_URI, app_html
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import create_project, make_backend, run_client
from workflow.host_tools import HostTools, host_registry
from workflow.pipeline import TOOLSETS


def test_viewer_only_calls_read_only_design_view_and_open_link():
    html = app_html(VIEWER_URI)
    methods = set(re.findall(r'request\("([a-z/_-]+)"', html))
    assert methods == {"ui/initialize", "tools/call", "ui/open-link"}
    called = set(re.findall(r'name: "([a-z_]+)"', html))
    assert called == {"design_view"}
    assert "fetch(" not in html and "XMLHttpRequest" not in html  # không gọi Workbench API
    assert not re.search(r"approve|reopen|export|modify_draft", html)


def test_ui_tool_is_read_only_and_outside_stage_toolsets(tmp_path):
    settings, _client, backend = make_backend(tmp_path)
    registry = host_registry(HostTools(backend, settings))
    assert set(UI_TOOLS) <= {s["name"] for s in registry.schemas()}
    for names in TOOLSETS.values():  # không phải tool của stage: gọi được mọi lúc
        assert "design_view" not in names


def test_list_tools_and_resources_advertise_the_app(tmp_path):
    settings, _client, backend = make_backend(tmp_path)
    server = create_server(build_adapter(settings, backend))

    async def scenario(client):
        tools = {t.name: t for t in (await client.list_tools()).tools}
        resources = (await client.list_resources()).resources
        read = await client.read_resource(VIEWER_URI)
        return tools, resources, read

    tools, resources, read = run_client(server, scenario)
    view = tools["design_view"]
    assert view.meta == {"ui": {"resourceUri": VIEWER_URI}}
    assert view.annotations.read_only_hint is True
    assert all(t.meta is None for name, t in tools.items() if name != "design_view")
    assert [(str(r.uri), r.mime_type) for r in resources] == [(VIEWER_URI, APP_MIME)]
    assert read.contents[0].mime_type == APP_MIME
    assert read.contents[0].text.startswith("<!DOCTYPE html>")


def test_design_view_without_draft_explains_next_step(tmp_path):
    settings, _client, backend = make_backend(tmp_path)
    pid = create_project(settings, backend)
    server = create_server(build_adapter(settings, backend))

    async def scenario(client):
        return await client.call_tool("design_view", {"project_id": pid})

    result = run_client(server, scenario)
    assert result.is_error
    assert "stage_start" in result.structured_content["issues"][0]["message"]
