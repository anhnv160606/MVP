"""M11 — ``POST …/draft/form`` và ``*Editor.modify()`` nối API với form của từng stage (backend giả)."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.errors import install_error_handlers
from api.routes.stages import create_stage_router
from contracts.common import Stage
from tests.unit.tools.test_panel_drafts import FakeRevisions, context, payload
from tests.unit.tools.test_sizing_drafts import make_service as sizing_service
from tests.unit.workflow import test_routing_run as routing
from tools.phase2.panel_drafts import PanelDraftService
from workflow.orchestrator import Orchestrator
from workflow.runtime_panels import PanelsEditor
from workflow.runtime_routing import RoutingEditor
from workflow.runtime_sizing import SizingEditor


def base_of(service, stage: Stage):
    def get(_project, _stage, version):
        row = service.latest()
        return row if row["version"] == version else None

    revisions = SimpleNamespace(latest=lambda _p, _s: service.latest(), get=get)
    return SimpleNamespace(revisions=revisions, state_for_revision=lambda _p, _r: {})


def panels_editor():
    service = PanelDraftService("proj-1", context=context(), revisions=FakeRevisions())
    service.panel_save_draft(payload(service.context), request_id="r1")
    backend = SimpleNamespace(
        base=base_of(service, Stage.PANELS),
        pinned_context=lambda _p, _c: service.context,
        state_for_revision=lambda _p, _r: {},
        service=lambda _s, _c: (service, None, [], None),
        _ifc_lock=threading.RLock(),
    )
    return PanelsEditor(backend), service  # type: ignore[arg-type]


def routing_editor():
    service = routing.service()
    service.routing_run()
    plan = payload(context()) | {
        "panels": [p.model_dump(mode="json") for p in (routing.MAIN, routing.UPPER)],
        "feeders": [f.model_dump(mode="json") for f in routing.FEEDERS],
        "circuits": [c.model_dump(mode="json") for c in routing.CIRCUITS],
    }
    rows = {Stage.PANELS: {"payload": plan}, Stage.DEVICES: {"payload": {}}}
    backend = SimpleNamespace(
        base=base_of(service, Stage.ROUTING),
        pinned_rows=lambda _p, _r: rows,
        build=lambda _s, _r: (None, service),
    )
    return RoutingEditor(backend), service  # type: ignore[arg-type]


def sizing_editor():
    service, _client, _revisions = sizing_service()
    service.sizing_run()
    backend = SimpleNamespace(
        base=base_of(service, Stage.SIZING),
        pinned_rows=lambda _p, _r: {},
        build=lambda _s, _r: service,
    )
    return SizingEditor(backend), service  # type: ignore[arg-type]


CASES = [
    (Stage.PANELS, panels_editor, "circuit", "c-Q-01", {"name": "Bếp"}),
    (Stage.ROUTING, routing_editor, "route", "f-t2", {"riser_id": "riser-best"}),
    (Stage.SIZING, sizing_editor, "line", "C1", {"cable_catalog_id": None}),
]


@pytest.mark.parametrize(("stage", "make", "kind", "entity", "value"), CASES)
def test_form_route_then_save_locks_the_field(monkeypatch, stage, make, kind, entity, value):
    if stage == Stage.ROUTING:  # nguồn thiết bị giả: form chỉ cần tên và phòng
        monkeypatch.setattr(
            "workflow.runtime_routing.PlacementPayload.model_validate",
            lambda _payload: SimpleNamespace(devices=[]),
        )
    editor, service = make()
    orchestrator = Orchestrator.__new__(Orchestrator)
    orchestrator.editors = {stage: editor}
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(create_stage_router())
    app.state.orchestrator = orchestrator
    api = TestClient(app)
    url = f"/projects/proj-1/stages/{stage}/draft/form"

    response = api.post(url, json={"entity_type": kind, "entity_id": entity})
    assert response.status_code == 200, response.text
    form = response.json()
    assert form["entity_type"] == kind and form["draft_version"] == 1
    assert {f["key"] for f in form["fields"]} >= set(value)
    assert api.post(url, json={"entity_type": "x", "entity_id": entity}).status_code == 422
    assert api.post("/projects/proj-1/stages/devices/draft/form", json={}).status_code == 409

    if stage == Stage.SIZING:
        key = "cable_catalog_id"
        options = next(f["options"] for f in form["fields"] if f["key"] == key)
        value = {key: options[-1]["value"]}
    op = {"op": "set", "entity_type": kind, "entity_id": form["entity_id"], "path": "form"}
    row = service.latest()
    out = editor.modify(
        "proj-1", stage, row["plan_id"], 1, [{**op, "value": value, "reason": "x"}], "engineer"
    )
    assert out["version"] == 2 and service.latest()["created_by"] == "engineer"
    # dạng gọn chỉ dành cho kỹ sư: Agent gửi path "form" bị từ chối
    with pytest.raises(ValueError):
        editor.modify(
            "proj-1", stage, row["plan_id"], 2, [{**op, "value": value, "reason": "x"}], "agent"
        )
