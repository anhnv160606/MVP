"""M32 — chạy bốn stage và sửa stage trước, không duyệt lần nào (fake Supabase, engine thật)."""

from __future__ import annotations

from functools import cached_property

from fastapi.testclient import TestClient

from api.app import create_app
from database.questionnaire_store import QuestionnaireStore
from ifc_engine.cached_reader import CachedReader
from tests.support.free_flow import (
    check_flow_without_locks,
    create_dxf_project,
    rename_outlet,
    start,
)
from tests.support.mcp_harness import full_playbook_backend
from tests.support.panel_playbook import add_full_panel_playbook
from tests.support.routing_playbook import add_routing_playbook
from tests.support.sizing_playbook import add_sizing_playbook
from workflow.runtime import PlacementBackend


def count_ifc_opens(monkeypatch) -> list[str]:
    opened: list[str] = []
    real = CachedReader.model.func

    def model(self):
        opened.append(str(self.path))
        return real(self)

    counting = cached_property(model)
    counting.__set_name__(CachedReader, "model")
    monkeypatch.setattr(CachedReader, "model", counting)
    return opened


def test_devices_to_sizing_without_approval_then_edit_devices(tmp_path, monkeypatch):
    settings, client, backend = full_playbook_backend(tmp_path)
    add_full_panel_playbook(client)
    add_routing_playbook(client)
    add_sizing_playbook(client)
    opened = count_ifc_opens(monkeypatch)
    with TestClient(create_app(settings, backend=backend)) as api:
        pid = create_dxf_project(api, "Luồng không khóa")
        check_flow_without_locks(api, backend, pid)
    # M34: panels và routing chạy hai lượt trên hai bản devices mà chỉ mở IFC kiến trúc một lần.
    assert len(opened) == 1
    saved = list((tmp_path / "ws").rglob("*.geometry-*.json"))
    assert len(saved) == 1

    # Khởi động lại server: đi lại tuyến từ file cache, không mở IFC.
    opened.clear()
    restarted = PlacementBackend(settings, client, QuestionnaireStore(client))
    with TestClient(create_app(settings, backend=restarted)) as api:
        rename_outlet(api, restarted, pid, "Đổi tên sau khi khởi động lại")
        opened.clear()  # sửa devices dùng reader riêng của stage devices
        start(api, pid, "panels", "reconcile")
        start(api, pid, "routing", "reconcile")
    assert opened == []
