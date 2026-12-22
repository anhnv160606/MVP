"""Lag Workbench: ``GET /draft?sections=a,b`` trả mọi danh sách mặt bằng cần trong một request,
đọc revision một lần (``api/routes/stages.py``)."""

from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.errors import install_error_handlers
from api.routes.stages import create_stage_router


def test_sections_param_returns_all_lists_with_one_revision_read():
    row = {
        "plan_id": "p1",
        "version": 3,
        "review_status": "pending",
        "payload": {"panels": [{"panel_id": "P1"}], "circuits": [{"circuit_id": "C1"}] * 3, "x": 1},
    }
    reads: list[str] = []

    def latest(_pid, stage):  # noqa: ANN001, ANN202
        reads.append(str(stage))
        return row

    app = FastAPI()
    install_error_handlers(app)
    app.include_router(create_stage_router())
    app.state.backend = SimpleNamespace(
        revisions=SimpleNamespace(
            latest=latest, stage_state=lambda _p, _s: SimpleNamespace(status="in_review")
        )
    )
    app.state.projects = SimpleNamespace(get_state=lambda _p: {})
    app.state.orchestrator = SimpleNamespace(
        draft_history=lambda _p, _s: SimpleNamespace(model_dump=lambda mode: {"items": []})
    )
    api = TestClient(app)
    body = api.get("/projects/proj/stages/panels/draft?sections=panels,circuits,feeders").json()
    assert reads == ["panels"]  # một lần đọc revision cho cả ba danh sách
    assert body["version"] == 3 and body["stage_status"] == "in_review"
    assert body["items_by_section"] == {
        "panels": row["payload"]["panels"],
        "circuits": row["payload"]["circuits"],
    }
    assert body["payload"] == {"x": 1} and body["history"] == {"items": []}


def test_entity_ids_filter_section_rows():
    """L9: ``entity_ids`` lọc dòng của section (trước đây bị bỏ qua, trả thừa dữ liệu)."""
    row = {
        "plan_id": "p1",
        "version": 1,
        "review_status": "pending",
        "payload": {"circuits": [{"circuit_id": f"C{i}", "panel_id": "P"} for i in range(5)]},
    }
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(create_stage_router())
    app.state.backend = SimpleNamespace(
        revisions=SimpleNamespace(
            latest=lambda _p, _s: row,
            stage_state=lambda _p, _s: SimpleNamespace(status="in_review"),
        )
    )
    app.state.projects = SimpleNamespace(get_state=lambda _p: {})
    api = TestClient(app)
    body = api.get("/projects/x/stages/panels/draft?section=circuits&entity_ids=C1,C3").json()
    assert [i["circuit_id"] for i in body["items"]] == ["C1", "C3"] and body["total"] == 2
