"""F030 — ánh xạ lỗi HTTP theo docs/architecture.md §16.1 (``api/errors.py``) và EventBus."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError
from pydantic import BaseModel
from storage3.exceptions import StorageApiError

from api.errors import install_error_handlers
from api.events import EventBus
from contracts.common import ErrorCode
from contracts.events import PipelineEvent
from database.errors import StoreConflict, VersionConflict
from workflow.pipeline import TransitionError


class Body(BaseModel):
    version: int


def make_app() -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    errors = {
        "missing": KeyError("p-1"),
        "version": VersionConflict("Lưu revision: VERSION_CONFLICT", {"expected": 1}),
        "stale": StoreConflict(ErrorCode.STALE_SOURCE, "nguồn đã đổi"),
        "transition": TransitionError("Không duyệt được", reason="not_in_review"),
        "invalid": ValueError("catalog không tồn tại"),
        "http404": HTTPException(404, "không có"),
        "db": APIError({"code": "42P01", "message": "relation missing", "details": "secret-ish"}),
        "boom": RuntimeError("stack trace nội bộ"),
        "too_large": StorageApiError("The object exceeded the maximum allowed size", "x", 413),
        "storage": StorageApiError("internal storage detail", "x", 500),
    }

    @app.get("/raise/{name}")
    def boom(name: str):
        raise errors[name]

    @app.post("/body")
    def body(payload: Body):
        return payload

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    ("name", "status", "code"),
    [
        ("missing", 404, "NOT_FOUND"),
        ("version", 409, "VERSION_CONFLICT"),
        ("stale", 409, "STALE_SOURCE"),
        ("transition", 409, "INVALID_TRANSITION"),
        ("invalid", 422, "VALIDATION_FAILED"),
        ("http404", 404, "NOT_FOUND"),
        ("db", 500, "SUPABASE_DATABASE_ERROR"),
        ("boom", 500, "INTERNAL_ERROR"),
        ("too_large", 413, "STORAGE_OBJECT_TOO_LARGE"),
        ("storage", 500, "SUPABASE_STORAGE_UNAVAILABLE"),
    ],
)
def test_error_status_and_body(name, status, code):
    response = make_app().get(f"/raise/{name}")
    assert response.status_code == status
    error = response.json()["error"]
    assert error["code"] == code
    assert set(error) >= {"code", "message", "issues"}


def test_conflict_keeps_details_and_system_error_hides_internals():
    client = make_app()
    stale = client.get("/raise/transition").json()["error"]
    assert stale["details"] == {"reason": "not_in_review"}
    boom = client.get("/raise/boom").json()["error"]
    assert "stack trace" not in boom["message"]
    db = client.get("/raise/db").json()["error"]
    assert db["database_code"] == "42P01" and "secret" not in str(db)


def test_request_validation_is_400_with_issues():
    response = make_app().post("/body", json={"version": "không phải số"})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "INVALID_INPUT"
    assert error["issues"] and error["issues"][0]["path"] == "body.version"


def test_event_bus_delivers_only_to_project_subscribers():
    async def scenario():
        bus = EventBus()
        mine, other = bus.subscribe("p1"), bus.subscribe("p2")
        event = PipelineEvent(
            project_id="p1",
            run_id="r1",
            seq=0,
            type="stage_status",
            payload={"status": "running"},
            created_at="2026-12-02T00:00:00+00:00",
        ).model_dump(mode="json")
        bus.publish(event)
        assert (await mine.get())["seq"] == 0
        assert other.empty()
        bus.unsubscribe("p1", mine)
        bus.publish(event)
        assert mine.empty()

    asyncio.run(scenario())


def test_pipeline_event_rejects_unknown_type():
    with pytest.raises(ValueError):
        PipelineEvent(
            project_id="p",
            run_id="r",
            seq=0,
            type="unknown",  # type: ignore[arg-type]
            payload={},
            created_at="",
        )
