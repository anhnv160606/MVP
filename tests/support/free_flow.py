"""Kịch bản luồng không khóa phase (docs/agent-flow.md §1) trên nhà DXF mẫu, engine thật.

Dùng chung cho e2e (fake Supabase) và integration (project test); không gọi LLM.
"""

from __future__ import annotations

import copy
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest

from contracts.changes import EditRequest
from contracts.common import Stage, canonical_hash
from contracts.dry_run import StageOperations
from tests.fakes.fake_supabase import FakeSupabase
from tests.support.stage_api import (
    finalize,
    finalize_body,
    operate,
    project_state,
    wait_idle,
)
from tests.unit.dxf_engine.conftest import files
from workflow.dry_run import DryRunner

# Kịch bản sửa ngược nhiều stage: agent chỉ làm được khi kỹ sư yêu cầu (M40).
ASKED = EditRequest(basis="engineer_request", request_quote="sửa giúp tôi")
STAGES = ("devices", "panels", "routing", "sizing")


def create_dxf_project(api: Any, name: str, earthing: str = "TN-C-S") -> str:
    """``POST /projects/from-dxf`` với mặt bằng tổng hợp mẫu, rồi nộp bảng hỏi tối thiểu.

    Mặc định TN-C-S: hệ TT đòi RCD cho mọi mạch nên bản engine còn lỗi, chưa duyệt cuối được."""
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
                {"question_id": "supply.earthing_system", "value": earthing},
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


def really_moved(before: dict[str, float], after: Any) -> bool:
    """Điểm bấm bắt vào tường nên có thể rơi về chỗ cũ, chỉ lệch do làm tròn: không tính là dời."""
    return isinstance(after, dict) and any(abs(after[k] - before[k]) > 0.05 for k in ("x", "y"))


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
            if really_moved(at, now["position_m"]):
                moved = device["device_id"]
                break
        if moved:
            break
    assert moved is not None, "không dời được ổ cắm nào"
    circuit = circuit_of[moved]
    updated = recompute(api, pid)
    assert set(updated["change_set"]["versions"]) == set(STAGES[1:])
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
    check_change_list(api, pid, moved, circuit, after)
    check_undo_move(api, backend, pid, before)


def recompute(api: Any, pid: str) -> dict[str, Any]:
    response = api.post(f"/projects/{pid}/recompute")
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    assert result["status"] == "updated", result
    assert result["state"]["bundle"]["consistent"], result["state"]["bundle"]
    return result


def change_sets(api: Any, pid: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = api.get(f"/projects/{pid}/changes").json()["items"]
    return items


def check_change_list(
    api: Any, pid: str, moved: str, circuit: str, after: dict[str, dict[str, Any]]
) -> None:
    """M37: đợt sửa nêu đúng thiết bị; đợt tính lại chỉ nêu tuyến, cáp, CB của mạch đó, có lý do."""
    computed, edit = change_sets(api, pid)[:2]
    assert (computed["actor"], computed["basis"]) == ("system", "recompute")
    assert edit["actor"] == "engineer" and set(edit["versions"]) == {"devices"}
    [direct] = [c for c in edit["changes"] if c["cause"] == "direct"]
    assert direct["entity_id"] == moved and direct["reason"] == "Kỹ sư dời ổ cắm"
    assert "position_m" in {f["path"] for f in direct["fields"]}
    owner = {r["route_id"]: r["owner_id"] for r in after["routing"]["routes"]}
    owner |= {x["sizing_id"]: x["owner_id"] for x in after["sizing"]["lines"]}
    routes = [c for c in computed["changes"] if c["entity_type"] == "route"]
    lines = [c for c in computed["changes"] if c["entity_type"] == "line"]
    assert {owner[c["entity_id"]] for c in routes} == {circuit}
    assert {owner[c["entity_id"]] for c in lines} <= {circuit}
    for change in computed["changes"]:
        assert change["cause"] != "direct" and change["reason"] and change["label"], change
    name = next(c["name"] for c in after["panels"]["circuits"] if c["circuit_id"] == circuit)
    assert routes[0]["label"] == f"Tuyến {name}"


def check_undo_move(api: Any, backend: Any, pid: str, before: dict[str, dict[str, Any]]) -> None:
    """Hoàn tác lần dời: thiết bị về chỗ cũ, các stage sau được tính lại trong cùng đợt."""
    edit = change_sets(api, pid)[1]
    undone = api.post(f"/projects/{pid}/changes/{edit['change_set_id']}/undo")
    assert undone.status_code == 200, undone.text
    body = undone.json()
    assert body["kept"] == [] and body["change_set"]["undo_of"] == edit["change_set_id"]
    assert set(body["change_set"]["versions"]) == set(STAGES)
    assert body["state"]["bundle"]["consistent"]
    now = {s: backend.revisions.latest(pid, s)["payload"] for s in STAGES}
    assert now["devices"] == before["devices"]
    lengths = [
        {r["owner_id"]: r["length_total_m"] for r in p["routing"]["routes"]} for p in (before, now)
    ]
    assert lengths[0] == lengths[1]
    chosen = [
        {x["owner_id"]: (x["cable"], x["protection"]) for x in p["sizing"]["lines"]}
        for p in (before, now)
    ]
    assert chosen[0] == chosen[1]
    again = api.post(f"/projects/{pid}/changes/{edit['change_set_id']}/undo")
    assert (
        again.status_code == 409 and again.json()["error"]["details"]["reason"] == "already_undone"
    )


def agent_edit(api: Any, backend: Any, pid: str, stage: str, op: dict[str, Any]) -> str:
    """Agent sửa bản nháp hiện tại; trả id của đợt thay đổi."""
    latest = backend.revisions.latest(pid, stage)
    op = {"op": "set", "reason": "Agent chỉnh", **op}
    api.app.state.orchestrator.edit_now(
        pid, Stage(stage), str(latest["plan_id"]), int(latest["version"]), [op], "agent", ASKED
    )
    found = change_sets(api, pid)[0]
    assert found["actor"] == "agent" and set(found["versions"]) == {stage}
    return str(found["change_set_id"])


def engineer_edit(api: Any, backend: Any, pid: str, stage: str, op: dict[str, Any]) -> None:
    latest = backend.revisions.latest(pid, stage)
    op = {"op": "set", "reason": "Kỹ sư chỉnh", **op}
    response = operate(api, pid, stage, int(latest["version"]), [op])
    assert response.status_code == 200, response.text


def check_undo_after_later_edits(api: Any, backend: Any, pid: str) -> None:
    """Agent sửa một phần tử, kỹ sư sửa phần tử khác cùng stage rồi hoàn tác lần của agent: chỉ phần
    của agent trở lại, qua đúng dịch vụ thật của panels, routing và sizing."""

    def undo(change_set_id: str) -> dict[str, Any]:
        response = api.post(f"/projects/{pid}/changes/{change_set_id}/undo")
        assert response.status_code == 200, response.text
        result: dict[str, Any] = response.json()
        assert result["kept"] == []
        return result

    def entities(stage: str, section: str, key: str) -> dict[str, dict[str, Any]]:
        payload = backend.revisions.latest(pid, stage)["payload"]
        return {str(e[key]): e for e in payload[section]}

    # sizing: agent chọn cáp lớn hơn cho một tuyến, kỹ sư chọn cho tuyến khác
    old = entities("sizing", "lines", "sizing_id")
    form = api.app.state.orchestrator.edit_form
    picks: list[tuple[str, str]] = []
    for key, line in old.items():
        fields = form(pid, Stage.SIZING, key, {}, "line")["fields"]
        cable = next(f for f in fields if f["key"].startswith("cable"))
        values = [o["value"] for o in cable["options"] if o["value"]]
        at = values.index(line["cable"]["catalog_id"])
        if at + 1 < len(values):
            picks.append((key, values[at + 1]))
    (mine, bigger), (theirs, other) = picks[:2]
    target = {"entity_type": "line", "path": "cable.catalog_id"}
    done = agent_edit(api, backend, pid, "sizing", {**target, "entity_id": mine, "value": bigger})
    engineer_edit(api, backend, pid, "sizing", {**target, "entity_id": theirs, "value": other})
    edited = entities("sizing", "lines", "sizing_id")
    assert edited[mine]["cable"]["catalog_id"] == bigger
    undo(done)
    now = entities("sizing", "lines", "sizing_id")
    assert now[mine]["cable"] == old[mine]["cable"]
    assert now[mine]["meta"]["locked_fields"] == old[mine]["meta"]["locked_fields"]
    assert now[theirs]["cable"]["catalog_id"] == other

    # routing: agent đảo thứ tự thiết bị của một mạch, kỹ sư đảo mạch khác
    old = entities("routing", "routes", "route_id")
    many = [r for r in old.values() if r["owner_type"] == "circuit" and len(r["stops"]) > 1][:2]
    first, second = many
    flip = {"entity_type": "route", "path": "stops"}
    done = agent_edit(
        api,
        backend,
        pid,
        "routing",
        {**flip, "entity_id": first["route_id"], "value": first["stops"][::-1]},
    )
    engineer_edit(
        api,
        backend,
        pid,
        "routing",
        {**flip, "entity_id": second["route_id"], "value": second["stops"][::-1]},
    )
    undo(done)
    now = entities("routing", "routes", "route_id")
    assert now[first["route_id"]]["stops"] == first["stops"]
    assert now[first["route_id"]]["length_total_m"] == first["length_total_m"]
    assert now[second["route_id"]]["stops"] == second["stops"][::-1]

    # panels: agent và kỹ sư đổi tên hai mạch khác nhau
    old = entities("panels", "circuits", "circuit_id")
    a, b = [c for c in old.values() if c["kind"] != "spare"][:2]
    rename = {"entity_type": "circuit", "path": "name"}
    done = agent_edit(
        api, backend, pid, "panels", {**rename, "entity_id": a["circuit_id"], "value": "Tên agent"}
    )
    engineer_edit(
        api, backend, pid, "panels", {**rename, "entity_id": b["circuit_id"], "value": "Tên kỹ sư"}
    )
    undo(done)
    now = entities("panels", "circuits", "circuit_id")
    assert (now[a["circuit_id"]]["name"], now[b["circuit_id"]]["name"]) == (a["name"], "Tên kỹ sư")
    recompute(api, pid)


@contextmanager
def no_writes(client: Any) -> Iterator[None]:
    """Không lượt ghi nào vào Supabase: RPC, bảng, Storage (fake lẫn project test qua httpx)."""
    seen: list[str] = []
    real = httpx.Client.send

    def send(self: httpx.Client, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        if request.method not in ("GET", "HEAD"):
            seen.append(f"{request.method} {request.url.path}")
        return real(self, request, **kwargs)

    fake = isinstance(client, FakeSupabase)
    before = copy.deepcopy(client.tables) if fake else None
    calls = len(client.rpc_calls) if fake else 0
    buckets = {k: len(v) for k, v in client.storage.buckets.items()} if fake else None
    httpx.Client.send = send  # type: ignore[method-assign, assignment]
    try:
        yield
    finally:
        httpx.Client.send = real  # type: ignore[method-assign]
    assert seen == []
    if fake:
        assert client.tables == before and client.rpc_calls[calls:] == []
        assert {k: len(v) for k, v in client.storage.buckets.items()} == buckets


def check_dry_run(api: Any, backend: Any, pid: str) -> None:
    """M41: tính thử dời một ổ cắm không ghi gì; sửa thật rồi "Cập nhật", hoặc áp dụng thẳng, cho đúng
    kết quả đã báo."""
    orch = api.app.state.orchestrator
    dry = DryRunner(orch)

    def call(work: Any) -> Any:
        return api.portal.call(work)

    def heads() -> dict[str, Any]:
        return {s: backend.revisions.latest(pid, s) for s in STAGES}

    def result_hash() -> str:
        return canonical_hash({s: row["payload_hash"] for s, row in heads().items()})

    start_rows = heads()
    circuits = start_rows["panels"]["payload"]["circuits"]
    circuit_of = {i: c["circuit_id"] for c in circuits for i in c["device_ids"]}
    routed = {r["owner_id"] for r in start_rows["routing"]["payload"]["routes"]}
    tried = plan = chosen = None
    for device in start_rows["devices"]["payload"]["devices"]:
        locked = {"position_m", "host_id"} & set(device["meta"]["locked_fields"])
        if device["device_type"] != "outlet" or locked:
            continue
        if circuit_of.get(device["device_id"]) not in routed:
            continue
        at = device["position_m"]
        for dx, dy in ((0.3, 0.0), (0.0, 0.3)):
            op = {
                "op": "set",
                "entity_type": "device",
                "entity_id": device["device_id"],
                "path": "form",
                "value": {"x_m": round(at["x"] + dx, 3), "y_m": round(at["y"] + dy, 3)},
                "reason": "thử vị trí",
            }
            plan = [StageOperations.model_validate({"stage": "devices", "operations": [op]})]
            with no_writes(backend.client):
                tried = call(lambda plan=plan: dry.dry_run(pid, plan))
            moved = any(
                f.path == "position_m" and really_moved(at, f.after)
                for c in tried.changes
                if c.entity_id == device["device_id"]
                for f in c.fields
            )
            if tried.feasible and moved and any(m.entity_id for m in tried.metrics):
                chosen = device
                break
        if chosen:
            break
    assert tried is not None and plan is not None and chosen is not None
    assert heads() == start_rows
    circuit = circuit_of[chosen["device_id"]]
    own = [m for m in tried.metrics if m.entity_id]
    assert {m.entity_id for m in own} == {circuit}
    system = next(m for m in tried.metrics if m.key == "cable_length_m" and not m.entity_id)
    routes = start_rows["routing"]["payload"]["routes"]
    assert system.before == round(sum(r["length_total_m"] for r in routes), 3)

    # Đường thường: agent sửa theo yêu cầu rồi "Cập nhật".
    done = agent_edit(
        api, backend, pid, "devices", plan[0].operations[0].model_dump(exclude={"reason"})
    )
    recompute(api, pid)
    assert result_hash() == tried.result_hash
    assert api.post(f"/projects/{pid}/changes/{done}/undo").status_code == 200

    # Áp dụng thẳng: version nền đã khác nên tính thử lại, rồi lưu đúng kết quả đó trong một đợt.
    again = call(lambda: dry.dry_run(pid, plan))
    assert [m.after for m in again.metrics] == [m.after for m in tried.metrics]
    applied = call(lambda: dry.apply(pid, plan, expected_hash=again.result_hash))
    assert applied.change_set is not None and result_hash() == again.result_hash
    assert set(applied.change_set.versions) == set(STAGES)
    assert project_state(api, pid)["bundle"]["consistent"]

    # Trường vừa áp dụng là khóa của kỹ sư: phương án dời tiếp bị từ chối, không ghi gì.
    # Ổ cạnh cột không về lại chỗ cũ bằng cách bấm được (bám tường ra đúng chỗ đang đứng, không có gì đổi):
    # thử thêm vài điểm, điểm nào thật sự dời cũng phải bị khóa chặn.
    at, codes = chosen["position_m"], []
    for dx, dy in ((0.0, 0.0), (-0.6, 0.0), (0.6, 0.0), (0.0, -0.6), (0.0, 0.6)):
        spot = {"x_m": round(at["x"] + dx, 3), "y_m": round(at["y"] + dy, 3)}
        op = plan[0].operations[0].model_copy(update={"value": spot})
        with no_writes(backend.client):
            refused = call(
                lambda op=op: dry.dry_run(
                    pid, [StageOperations(stage=Stage.DEVICES, operations=[op])]
                )
            )
        assert not refused.feasible, refused
        codes.append(refused.new_issues[0].code)
    assert "LOCK_CONFLICT" in codes and set(codes) <= {"LOCK_CONFLICT", "INVALID_TOOL_CALL"}, codes
    undone = api.post(f"/projects/{pid}/changes/{applied.change_set.change_set_id}/undo")
    assert undone.status_code == 200, undone.text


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


def check_proposals(api: Any, backend: Any, pid: str, *, at_least: int = 2) -> None:
    """M42: engine tìm và tính thử, kỹ sư quyết định; đồng ý thì lưu đúng kết quả trên thẻ.

    ``at_least``: số thẻ tùy playbook. Playbook giả có mạch gần giới hạn sụt áp nên luôn có hai thẻ trở lên;
    playbook của project test chỉ có tuyến đi vòng, có thể chỉ còn một thẻ đáng nêu."""
    base = f"/projects/{pid}/proposals"

    def versions() -> dict[str, int]:
        return {s: backend.revisions.latest(pid, s)["version"] for s in STAGES}

    def post(path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        response = api.post(f"{base}/{path}", json=body)
        assert response.status_code == 200, response.text
        return dict(response.json())

    start = versions()
    cards = post("find")["items"]
    assert versions() == start
    assert at_least <= len(cards) <= 5, [c["summary"] for c in cards]
    assert cards == sorted(cards, key=lambda c: -c["benefit"])
    for card in cards:
        assert card["status"] == "pending" and card["dry_run"]["feasible"]
        assert not [i for i in card["dry_run"]["new_issues"] if i["severity"] == "error"]
    move = next(c for c in cards if c["markers"])
    (marker,) = move["markers"]
    moved = [abs(marker["after_m"][a] - marker["before_m"][a]) for a in "xy"]
    assert 0 < max(moved) <= 1.5 + 1e-6
    known = {c["situation_hash"] for c in cards}
    for keep in [c for c in cards if c is not move][:1]:
        assert post(f"{keep['proposal_id']}/keep")["result"] == "kept"
    assert not known & {c["situation_hash"] for c in post("find")["items"]}

    # Kỹ sư bấm chỗ khác: ngoài nhà thì thẻ cũ giữ nguyên, chỗ hợp lệ thì thẻ mới có số mới.
    outside = post(f"{move['proposal_id']}/alternative", {"x_m": 500.0, "y_m": 500.0})
    assert outside["result"] == "not_possible" and outside["reasons"]
    near = {f"{a}_m": (marker["after_m"][a] + marker["before_m"][a]) / 2 for a in "xy"}
    other = post(f"{move['proposal_id']}/alternative", near)
    assert other["result"] == "changed" and versions() == start
    shown = other["proposal"]
    old = api.post(f"{base}/{move['proposal_id']}/accept")
    assert old.status_code == 409, old.text  # thẻ đã bị thay

    done = post(f"{shown['proposal_id']}/accept")
    assert done["result"] == "applied" and done["change_set"]["proposal_id"] == shown["proposal_id"]
    assert versions() == {s: v + 1 for s, v in start.items()}
    now = {s: backend.revisions.latest(pid, s)["payload_hash"] for s in STAGES}
    assert canonical_hash(now) == shown["dry_run"]["result_hash"]
    assert project_state(api, pid)["bundle"]["consistent"]
    assert shown["proposal_id"] not in {c["proposal_id"] for c in api.get(base).json()["items"]}


def check_flow_without_locks(api: Any, backend: Any, pid: str, *, min_proposals: int = 2) -> None:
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
    check_undo_after_later_edits(api, backend, pid)
    check_dry_run(api, backend, pid)
    check_proposals(api, backend, pid, at_least=min_proposals)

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

    check_finalize_and_export(api, backend, pid)


def interrupt_after_sizing_layers(api: Any, pid: str) -> dict[str, Any]:
    """Đứt đúng lúc file IFC đã lên Storage mà DB chưa ghi nhận; trả lượt duyệt đang dở."""
    applier = api.app.state.orchestrator.appliers[Stage.SIZING]
    apply = applier.apply

    def cut(*args: Any) -> Any:
        apply(*args)
        raise OSError("mất kết nối")

    applier.apply = cut
    try:
        with pytest.raises(OSError, match="mất kết nối"):
            finalize(api, pid)
    finally:
        applier.apply = apply
    approval = project_state(api, pid)["approval"]
    assert approval["status"] == "applying"
    return approval


def check_finalize_and_export(api: Any, backend: Any, pid: str) -> None:
    """M38: duyệt cuối ghi IFC cho cả bộ; sửa sau duyệt không đổi bộ đó và hồ sơ xuất từ nó."""
    early = api.post(f"/projects/{pid}/export")
    assert early.status_code == 409, early.text
    view = project_state(api, pid)
    assert view["bundle"]["can_finalize"], view["bundle"]
    stale = finalize_body(view)
    stale["bundle"]["routing"]["version"] += 1
    refused = api.post(f"/projects/{pid}/finalize", json=stale)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "VERSION_CONFLICT"
    assert [statuses(api, pid)[s] for s in STAGES] == ["in_review"] * 4

    first_try = interrupt_after_sizing_layers(api, pid)
    assert [statuses(api, pid)[s] for s in STAGES] == ["applying"] * 4
    done = finalize(api, pid)
    assert done.status_code == 200, done.text
    approval = done.json()["approval"]
    assert approval["approval_id"] == first_try["approval_id"]
    assert approval["status"] == "applied"
    assert [statuses(api, pid)[s] for s in STAGES] == ["approved"] * 4
    items = api.get(f"/projects/{pid}/artifacts").json()["items"]
    layers = [a for a in items if a["kind"] == "ifc_layer"]
    assert sorted(a["stage"] for a in layers) == ["devices", "panels", "sizing", "sizing"]
    devices = backend.revisions.latest(pid, "devices")
    layer = api.get(next(a for a in layers if a["stage"] == "devices")["download_url"])
    assert layer.content.startswith(b"ISO-10303-21")
    outlet = next(d for d in devices["payload"]["devices"] if d["device_type"] == "outlet")
    assert outlet["ifc_global_id"].encode() in layer.content
    retry = api.post(f"/projects/{pid}/artifacts/{layers[0]['id']}/retry")
    assert retry.status_code == 409  # chỉ SLD lỗi mới render lại

    rename_outlet(api, backend, pid, "Đổi tên sau duyệt cuối")
    assert statuses(api, pid)["devices"] == "in_review"
    assert project_state(api, pid)["approval"] == approval
    exported = api.post(f"/projects/{pid}/export")
    assert exported.status_code == 200, exported.text
    sources = {s["stage"]: s["version"] for s in exported.json()["export"]["sources"]}
    assert sources == {s: approval["bundle"][s]["version"] for s in STAGES}
    assert statuses(api, pid)["export"] == "approved"
