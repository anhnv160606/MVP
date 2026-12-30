"""Mặt bằng 2D theo tầng qua API (chỉ đọc) + kéo thả ghi ``draft/operations`` (IFC mẫu, fake store)."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from tests.integration.api.test_stage_routes import (
    create_project,
    make_app,
    stage_of,
    submit_questionnaire,
)
from workflow import floor_plan_cache


def wait_review(api, project_id: str) -> None:
    deadline = time.monotonic() + 60
    while stage_of(api, project_id, "devices")["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert stage_of(api, project_id, "devices")["status"] == "in_review"


def test_floor_plan_matches_draft_storeys_and_drag_edit(tmp_path, monkeypatch):
    application, _client, settings = make_app(tmp_path)
    with TestClient(application) as api:
        project_id = create_project(api)
        plan = api.get(f"/projects/{project_id}/floor-plan")
        assert plan.status_code == 200, plan.text
        body = plan.json()
        storey_ids = {s["guid"] for s in body["storeys"]}
        assert body["unit"] == "m" and body["model_revision"]
        space = next(
            e for s in body["storeys"] for e in s["elements"] if e["category"] == "IfcSpace"
        )

        # Cache trong workspace: lần sau không trích lại IFC.
        cached = list((tmp_path / "ws").rglob("*.floor-plan-v*.json"))
        assert len(cached) == 1

        def boom(*_a, **_k):
            raise AssertionError("không được trích lại khi đã có cache")

        monkeypatch.setattr(floor_plan_cache, "extract_floor_plan", boom)
        assert api.get(f"/projects/{project_id}/floor-plan").json()["storeys"] == body["storeys"]

        props = api.get(f"/projects/{project_id}/floor-plan/properties/{space['guid']}")
        assert props.status_code == 200 and props.json()["type"] == "IfcSpace"
        missing = api.get(f"/projects/{project_id}/floor-plan/properties/khong-co")
        assert missing.status_code == 404
        assert api.get("/projects/khong-co/floor-plan").status_code == 404

        # Engine đặt thiết bị → mọi thiết bị draft thuộc một tầng của mặt bằng (overlay vẽ được).
        submit_questionnaire(api, project_id)
        assert api.post(f"/projects/{project_id}/stages/devices/run", json={}).status_code == 202
        wait_review(api, project_id)
        base = f"/projects/{project_id}/stages/devices/draft"
        items = api.get(base, params={"section": "devices", "limit": 1000}).json()["items"]
        assert items and {d["storey_id"] for d in items} <= storey_ids

        # Kéo thả (ops do ui.dragOperation sinh): đổi x, y, giữ z; trường bị khóa bởi kỹ sư.
        target = items[0]
        old = target["position_m"]
        op = {
            "op": "set",
            "entity_type": "device",
            "entity_id": target["device_id"],
            "path": "position_m",
            "value": {"x": old["x"], "y": round(old["y"] + 0.2, 4), "z": old["z"]},
            "reason": "Kéo thả trên mặt bằng",
        }
        moved = api.post(f"{base}/operations", json={"expected_version": 1, "operations": [op]})
        assert moved.status_code == 200, moved.text
        after = api.get(base, params={"section": "devices", "limit": 1000}).json()["items"]
        edited = next(d for d in after if d["device_id"] == target["device_id"])
        assert edited["position_m"]["z"] == old["z"]
        assert "position_m" in edited["meta"]["locked_fields"]

        # Edge case: thả lại với version cũ (tab khác đã sửa) → 409 VERSION_CONFLICT, draft không đổi.
        stale = api.post(f"{base}/operations", json={"expected_version": 1, "operations": [op]})
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
        assert api.get(base).json()["version"] == 2
