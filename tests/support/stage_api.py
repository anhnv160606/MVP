"""Helper test cho API stage chuẩn (docs/architecture.md §16.1): ``/projects/{id}/stages/{stage}/...``.

``run``/``reconcile`` trả 202 và chạy nền trên event loop của ``TestClient`` (phải dùng ``with
TestClient(app)``); helper chờ lượt chạy kết thúc rồi đọc lại trạng thái project.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

WAIT_S = 120.0
# Workbench chặn Host lạ (api/host_guard.py); ``TestClient`` gửi ``Host: testserver``.
TESTCLIENT_HOSTS = ["127.0.0.1", "localhost", "[::1]", "testserver"]


def wait_idle(api, project_id: str, timeout_s: float = WAIT_S) -> None:  # noqa: ANN001
    """Chờ lượt chạy nền của project (``Orchestrator.background``) kết thúc."""
    orchestrator = api.app.state.orchestrator
    deadline = time.monotonic() + timeout_s
    while True:
        task = orchestrator.background.get(project_id)
        if task is None or task.done():
            return
        if time.monotonic() > deadline:
            raise TimeoutError(f"Lượt chạy nền của {project_id} chưa xong sau {timeout_s}s")
        time.sleep(0.02)


def run_stage(
    api,  # noqa: ANN001
    project_id: str,
    stage: str = "devices",
    message: str = "",
    *,
    feedback: str = "",
) -> dict[str, Any]:
    """``POST .../run`` (202) → chờ xong → ``{"run_id", "state"}`` (state = ``GET /projects/{id}``)."""
    started = api.post(
        f"/projects/{project_id}/stages/{stage}/run",
        json={"message": message, "feedback": feedback},
    )
    assert started.status_code == 202, started.text
    wait_idle(api, project_id)
    return {"run_id": started.json()["run_id"], "state": project_state(api, project_id)}


def project_state(api, project_id: str) -> dict[str, Any]:  # noqa: ANN001
    response = api.get(f"/projects/{project_id}")
    assert response.status_code == 200, response.text
    return response.json()


def draft(api, project_id: str, stage: str) -> dict[str, Any] | None:  # noqa: ANN001
    """Draft mới nhất kèm payload đầy đủ (``GET .../draft`` + ``GET .../revisions/{version}``)."""
    head = api.get(f"/projects/{project_id}/stages/{stage}/draft")
    if head.status_code == 404:
        return None
    assert head.status_code == 200, head.text
    version = head.json()["version"]
    row = api.get(f"/projects/{project_id}/stages/{stage}/revisions/{version}")
    assert row.status_code == 200, row.text
    return {**row.json(), "plan_id": str(row.json()["plan_id"])}


def finalize_body(view: dict[str, Any]) -> dict[str, Any]:
    """Thân ``POST /finalize``: đúng bộ đang hiện, đã tick mọi cảnh báo cần xác nhận."""
    stages = view["bundle"]["stages"]
    keys = ("plan_id", "version", "payload_hash")
    return {
        "request_id": str(uuid.uuid4()),
        "bundle": {s["stage"]: {k: s[k] for k in keys} for s in stages},
        "acknowledged": sorted({code for s in stages for code in s["confirm"]}),
    }


def finalize(api, project_id: str):  # noqa: ANN001, ANN201
    body = finalize_body(project_state(api, project_id))
    return api.post(f"/projects/{project_id}/finalize", json=body)


def operate(api, project_id: str, stage: str, expected_version: int, operations: list[dict]):  # noqa: ANN001, ANN201
    return api.post(
        f"/projects/{project_id}/stages/{stage}/draft/operations",
        json={"expected_version": expected_version, "operations": operations},
    )
