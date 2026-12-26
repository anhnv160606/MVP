"""M32 — chạy bốn stage và sửa stage trước, không duyệt lần nào (fake Supabase, engine thật)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.app import create_app
from tests.support.free_flow import check_flow_without_locks, create_dxf_project
from tests.support.mcp_harness import full_playbook_backend
from tests.support.panel_playbook import add_full_panel_playbook
from tests.support.routing_playbook import add_routing_playbook
from tests.support.sizing_playbook import add_sizing_playbook


def test_devices_to_sizing_without_approval_then_edit_devices(tmp_path):
    settings, client, backend = full_playbook_backend(tmp_path)
    add_full_panel_playbook(client)
    add_routing_playbook(client)
    add_sizing_playbook(client)
    with TestClient(create_app(settings, backend=backend)) as api:
        check_flow_without_locks(api, backend, create_dxf_project(api, "Luồng không khóa"))
