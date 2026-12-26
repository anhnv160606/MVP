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


def rename_outlet(api: Any, backend: Any, pid: str, name: str) -> None:
    latest = backend.revisions.latest(pid, "devices")
    outlet = next(d for d in latest["payload"]["devices"] if d["device_type"] == "outlet")
    op = {
        "op": "set",
        "entity_type": "device",
        "entity_id": outlet["device_id"],
        "path": "form",
        "value": {"name": name},
        "reason": "Kỹ sư đổi tên",
    }
    edited = operate(api, pid, "devices", int(latest["version"]), [op])
    assert edited.status_code == 200, edited.text


def check_move_outlet(api: Any, backend: Any, pid: str) -> None:
    """M36: đang ở sizing, dời một ổ cắm → chỉ tuyến, cáp, CB của mạch đó được đổi."""
    before = {s: backend.revisions.latest(pid, s)["payload"] for s in STAGES}
    circuit_of = {i: c["circuit_id"] for c in before["panels"]["circuits"] for i in c["device_ids"]}
    routed = {r["owner_id"] for r in before["routing"]["routes"]}
    latest = backend.revisions.latest(pid, "devices")
    moved = None
    for device in latest["payload"]["devices"]:
        at = device["position_m"]
        if device["device_type"] != "outlet" or circuit_of.get(device["device_id"]) not in routed:
            continue
        for dx, dy in ((0.3, 0.0), (0.0, 0.3)):
            op = {
                "op": "set",
                "entity_type": "device",
                "entity_id": device["device_id"],
                "path": "form",
                "value": {"x_m": round(at["x"] + dx, 3), "y_m": round(at["y"] + dy, 3)},
                "reason": "Kỹ sư dời ổ cắm",
            }
            response = operate(api, pid, "devices", int(latest["version"]), [op])
            if response.status_code != 200:
                continue
            latest = backend.revisions.latest(pid, "devices")
            now = next(
                d for d in latest["payload"]["devices"] if d["device_id"] == device["device_id"]
            )
            if now["position_m"] != at:
                moved = device["device_id"]
                break
        if moved:
            break
    assert moved is not None, "không dời được ổ cắm nào"
    circuit = circuit_of[moved]
    for stage in STAGES[1:]:
        start(api, pid, stage, "reconcile")
    after = {s: backend.revisions.latest(pid, s)["payload"] for s in STAGES}

    where = [{p["panel_id"]: p["location"] for p in x["panels"]["panels"]} for x in (before, after)]
    assert where[0] == where[1]  # tủ đứng yên

    def paths(payload: Any) -> dict[str, tuple[Any, float]]:
        return {
            r["owner_id"]: (path_of(r["segments"]), r["length_total_m"])
            for r in payload["routing"]["routes"]
        }

    old, new = paths(before), paths(after)
    assert set(old) == set(new)
    assert {k for k in old if old[k] != new[k]} == {circuit}
    lines = [{x["owner_id"]: x for x in p["sizing"]["lines"]} for p in (before, after)]
    assert set(lines[0]) == set(lines[1])
    for owner in set(lines[0]) - {circuit}:
        for choice in ("cable", "protection"):
            assert lines[0][owner][choice] == lines[1][owner][choice], (owner, choice)
    for stage in STAGES[2:]:  # kiểm tra toàn hệ thống chạy lại cho bản mới
        assert backend.revisions.latest(pid, stage)["validation"]["checked_rules"]


def path_of(segments: list[dict[str, Any]]) -> list[Any]:
    """Các đỉnh của tuyến, không kể chỗ cắt đoạn do đổi ống/máng."""
    points = [segments[0]["start"], *(s["end"] for s in segments)]
    turns = [points[0]]
    for a, b, c in zip(points, points[1:], points[2:], strict=False):
        d1 = [round(b[k] - a[k], 3) for k in "xyz"]
        d2 = [round(c[k] - b[k], 3) for k in "xyz"]
        same_axis = [v != 0 for v in d1] == [v != 0 for v in d2]
        if not (same_axis and sum(x * y for x, y in zip(d1, d2, strict=True)) > 0):
            turns.append(b)
    return [*turns, points[-1]]


def check_power_change(api: Any, backend: Any, pid: str) -> None:
    """M35: đổi công suất một thiết bị → mạch của nó và mọi feeder phía trên đổi, mạch khác giữ cáp, CB."""
    before = {s: backend.revisions.latest(pid, s)["payload"] for s in STAGES}
    latest = backend.revisions.latest(pid, "devices")
    device = next(d for d in latest["payload"]["devices"] if d.get("p_w"))
    circuit = next(
        c for c in before["panels"]["circuits"] if device["device_id"] in c["device_ids"]
    )
    op = {
        "op": "set",
        "entity_type": "device",
        "entity_id": device["device_id"],
        "path": "form",
        "value": {"p_w": device["p_w"] + 40},
        "reason": "Kỹ sư đổi công suất",
    }
    edited = operate(api, pid, "devices", int(latest["version"]), [op])
    assert edited.status_code == 200, edited.text
    for stage in STAGES[1:]:
        start(api, pid, stage, "reconcile")
    after = {s: backend.revisions.latest(pid, s)["payload"] for s in STAGES}

    def by_id(payload: Any, section: str, key: str) -> dict[str, Any]:
        return {e[key]: e for e in payload[section]}

    old = by_id(before["panels"], "circuits", "circuit_id")
    new = by_id(after["panels"], "circuits", "circuit_id")
    changed = {i for i in old if old[i]["p_demand_w"] != new[i]["p_demand_w"]}
    assert changed == {circuit["circuit_id"]}
    parent = {f["downstream_panel_id"]: f for f in before["panels"]["feeders"]}
    chain, panel_id = set(), circuit["panel_id"]
    while panel_id in parent:
        chain.add(parent[panel_id]["feeder_id"])
        panel_id = parent[panel_id]["upstream_panel_id"]
    old_f = by_id(before["panels"], "feeders", "feeder_id")
    new_f = by_id(after["panels"], "feeders", "feeder_id")
    assert {i for i in old_f if old_f[i]["p_demand_w"] != new_f[i]["p_demand_w"]} == chain
    old_l = by_id(before["sizing"], "lines", "owner_id")
    new_l = by_id(after["sizing"], "lines", "owner_id")
    assert set(old_l) == set(new_l)
    for owner in set(old_l) - changed - chain:
        for choice in ("cable", "protection"):
            assert new_l[owner][choice] == old_l[owner][choice], (owner, choice)


def check_flow_without_locks(api: Any, backend: Any, pid: str) -> None:
    run_all_stages(api, backend, pid)
    assert [statuses(api, pid)[s] for s in STAGES] == ["in_review"] * 4
    assert all(
        s["approved_version"] is None
        for s in project_state(api, pid)["stages"]
        if s["stage"] in STAGES
    )

    # Đang ở sizing vẫn sửa được devices; ba stage sau báo "cần cập nhật" kèm nguồn.
    rename_outlet(api, backend, pid, "Ổ cắm đổi tên")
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

    check_power_change(api, backend, pid)
    check_move_outlet(api, backend, pid)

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
