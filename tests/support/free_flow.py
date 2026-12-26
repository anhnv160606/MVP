"""Kịch bản luồng không khóa phase (docs/agent-flow.md §1) trên nhà DXF mẫu, engine thật.

Dùng chung cho e2e (fake Supabase) và integration (project test); không gọi LLM.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from tests.support.stage_api import operate, project_state, wait_idle
from tests.unit.dxf_engine.conftest import files

STAGES = ("devices", "panels", "routing", "sizing")


def create_dxf_project(api: Any, name: str) -> str:
    """``POST /projects/from-dxf`` với mặt bằng tổng hợp mẫu, rồi nộp bảng hỏi tối thiểu."""
    [(file_name, data)] = files("00_mat_bang_tong_hop.dxf")
    parts = [("files", (file_name, data, "application/octet-stream"))]
    analysis = api.post("/dxf/analyze", files=parts).json()
    values = {v["key"]: v["value_m"] for v in analysis["values"] if v["value_m"] is not None}
    created = api.post(
        "/projects/from-dxf",
        files=parts,
        data={
            "name": name,
            "request_id": str(uuid.uuid4()),
            "confirmation": json.dumps({"values": values, "room_names": {}}),
        },
    )
    assert created.status_code == 201, created.text
    pid = str(created.json()["project_id"])
    template = api.get(f"/projects/{pid}/questionnaire/template").json()["data"]
    submitted = api.post(
        f"/projects/{pid}/questionnaire/submit",
        json={
            "model_revision": template["model_revision"],
            "expected_revision": None,
            "answers": [
                {"question_id": "supply.phases", "value": "1"},
                {"question_id": "supply.earthing_system", "value": "TT"},
            ],
        },
    )
    assert submitted.status_code == 200, submitted.text
    return pid


def statuses(api: Any, pid: str) -> dict[str, str]:
    return {s["stage"]: s["status"] for s in project_state(api, pid)["stages"]}


def start(api: Any, pid: str, stage: str, action: str = "run", **body: Any) -> None:
    """Chạy hoặc đối soát một stage tới khi xong; engine lỗi thì test lỗi."""
    response = api.post(f"/projects/{pid}/stages/{stage}/{action}", json=body)
    assert response.status_code == 202, response.text
    wait_idle(api, pid, timeout_s=300)
    state = project_state(api, pid)
    assert state["last_error"] is None, (stage, action, state["last_error"])


def place_main(
    api: Any, pid: str, devices: list[dict[str, Any]], rooms: list[dict[str, Any]]
) -> None:
    living = next(r["space_id"] for r in rooms if r["long_name"] == "PHÒNG KHÁCH")
    storey = next(d["storey_id"] for d in devices if d.get("space_id") == living)
    placed = api.post(
        f"/projects/{pid}/stages/panels/main-panel",
        json={"storey_id": storey, "x_m": 3.0, "y_m": 0.13, "mounting": "surface"},
    )
    assert placed.status_code == 200, placed.text


def run_all_stages(api: Any, backend: Any, pid: str) -> None:
    """devices → sizing, không duyệt lần nào; thiếu tủ tổng thì panels báo việc cần làm."""
    start(api, pid, "devices")
    devices = backend.revisions.latest(pid, "devices")["payload"]["devices"]
    refused = api.post(f"/projects/{pid}/stages/panels/run", json={})
    assert refused.status_code == 409, refused.text
    error = refused.json()["error"]
    assert error["details"]["reason"] == "main_panel_missing" and "tủ tổng" in error["message"]
    place_main(api, pid, devices, api.get(f"/projects/{pid}/rooms").json())
    for stage in STAGES[1:]:
        start(api, pid, stage)


def check_flow_without_locks(api: Any, backend: Any, pid: str) -> None:
    run_all_stages(api, backend, pid)
    assert [statuses(api, pid)[s] for s in STAGES] == ["in_review"] * 4
    assert all(
        s["approved_version"] is None
        for s in project_state(api, pid)["stages"]
        if s["stage"] in STAGES
    )

    # Đang ở sizing vẫn sửa được devices; ba stage sau báo "cần cập nhật" kèm nguồn.
    latest = backend.revisions.latest(pid, "devices")
    outlet = next(d for d in latest["payload"]["devices"] if d["device_type"] == "outlet")
    op = {
        "op": "set",
        "entity_type": "device",
        "entity_id": outlet["device_id"],
        "path": "form",
        "value": {"name": "Ổ cắm đổi tên"},
        "reason": "Kỹ sư đổi tên",
    }
    edited = operate(api, pid, "devices", int(latest["version"]), [op])
    assert edited.status_code == 200, edited.text
    now = {s["stage"]: s for s in project_state(api, pid)["stages"]}
    assert [now[s]["status"] for s in STAGES] == ["in_review", "stale", "stale", "stale"]
    assert now["panels"]["stale_reason"]["changed_stage"] == "devices"

    # Cập nhật xuôi: nội dung có thể không đổi nhưng version mới ghim đúng nguồn.
    for stage in STAGES[1:]:
        start(api, pid, stage, "reconcile")
        assert statuses(api, pid)[stage] == "in_review"
    assert [statuses(api, pid)[s] for s in STAGES] == ["in_review"] * 4
    for stage in STAGES[1:]:
        for ref in backend.revisions.latest(pid, stage)["source_refs"]["upstream"]:
            current = backend.revisions.stage_state(pid, ref["stage"]).draft_version
            assert ref["version"] == current, (stage, ref)

    # M33: bộ khớp; "Đồng ý, đi tiếp" chỉ ghi mốc, sai version thì từ chối.
    state = project_state(api, pid)
    assert state["bundle"]["consistent"], state["bundle"]
    assert state["current_stage"] == "sizing"
    version = next(s["draft_version"] for s in state["stages"] if s["stage"] == "devices")
    stale = api.post(f"/projects/{pid}/stages/devices/agree", json={"version": version + 1})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "VERSION_CONFLICT"
    agreed = api.post(f"/projects/{pid}/stages/devices/agree", json={"version": version})
    assert agreed.status_code == 200, agreed.text
    assert agreed.json()["current_stage"] == "panels"
    assert [statuses(api, pid)[s] for s in STAGES] == ["in_review"] * 4
