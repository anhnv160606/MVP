"""F040 — e2e qua API: Agent (LLM giả lập) đặt thiết bị từng phòng bằng ``devices_get_room_brief`` +
``placement_upsert_room`` (slot ứng viên, chiếu sáng F038, điểm chờ F039) → trace đọc qua
``GET /dev/agent/runs/{id}`` → replay đúng lượt đó (``agent/replay.py``) trên project thứ hai → cùng
bố trí, cùng số vòng/tool call. Store: fake Supabase (không mạng).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.replay import ReplayLLM, responses_from_trace
from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.fakes.scripted_llm import ScriptedLLM, call, say
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.stage_api import draft, run_stage
from tools.phase0.questionnaire_submit import requirement_id

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "Ifc4_SampleHouse.ifc"
HALL, BEDROOM = "3w0zWKm7n8SB1qbfwUzt0G", "3w0zWKm7n8SB1qbfwUzt0J"


def room_script(llm: ScriptedLLM, room: str, n: int):
    """Đọc brief vừa nhận rồi chọn slot: mọi đèn L*, công tắc S1, ổ cắm O* đầu tiên (+ yêu cầu)."""
    brief = llm.tool_results[-1][1]["data"]
    items = [{"type": "light", "slot": s} for s in brief["slots"] if s.startswith("L")]
    items.append({"type": "switch", "slot": "S1"})
    outlet = {"type": "outlet", "slot": next(s for s in brief["slots"] if s.startswith("O"))}
    if brief["requirements"]:
        outlet["req"] = brief["requirements"][0]["req"]
    items.append(outlet)
    if room == BEDROOM:
        items.append({"id": "ac-bed", "type": "appliance", "wall": "W2@2.00", "tc": "ĐIỂM-006"})
    args = {"space_id": room, "items": items, "request_id": f"room-{n}"}
    return call("placement_upsert_room", args, f"u{n}")


@pytest.fixture
def app(tmp_path):
    client = fake_playbook_client()
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=8)
    script = [
        call("devices_get_room_brief", {"space_id": HALL}, "b1"),
        lambda llm: room_script(llm, HALL, 1),
        call("devices_get_room_brief", {"space_id": BEDROOM}, "b2"),
        lambda llm: room_script(llm, BEDROOM, 2),
        say("Đã lưu 2 phòng."),
    ]
    replay: list = []
    created: list = []

    def llm_factory(system_prompt=None, settings=None):
        llm = (
            ScriptedLLM(script, system_prompt) if not created else ReplayLLM(replay, system_prompt)
        )
        created.append(llm)
        return llm

    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    with TestClient(create_app(settings, backend=backend)) as api:
        yield api, created, replay


def new_project(api, name):
    with FIXTURE.open("rb") as stream:
        created = api.post(
            "/projects",
            data={"name": name},
            files={"file": (FIXTURE.name, stream, "application/octet-stream")},
        )
    project_id = created.json()["project_id"]
    template = api.get(f"/projects/{project_id}/questionnaire/template").json()["data"]
    submitted = api.post(
        f"/projects/{project_id}/questionnaire/submit",
        json={
            "model_revision": template["model_revision"],
            "expected_revision": None,
            "answers": [
                {"question_id": "supply.phases", "value": "1"},
                {"question_id": "supply.earthing_system", "value": "TT"},
                {
                    "question_id": "load.TẢI-002",
                    "scope_id": HALL,
                    "value": {"count": 1, "p_w": 150},
                },
            ],
        },
    )
    assert submitted.status_code == 200, submitted.text
    return project_id


def layout(review):
    return sorted(
        (
            d["proposed_id"].split("-", 1)[0]
            if d["proposed_id"].startswith("tp-")
            else d["proposed_id"],
            d["device_type"],
            tuple(round(d["position_m"][k], 3) for k in ("x", "y", "z")),
        )
        for d in review["payload"]["devices"]
    )


def test_room_by_room_flow_trace_and_replay(app):
    api, created, replay = app
    first = new_project(api, "e2e-rooms")
    run = run_stage(api, first, "devices", "Đặt thiết bị")
    assert {s["stage"]: s for s in run["state"]["stages"]}["devices"]["status"] == "in_review"
    llm = created[0]
    assert llm.tool_names == {
        "devices_get_room_brief",
        "placement_upsert_room",
        "placement_get_draft",
        "placement_modify_draft",
        "ifc_get_placement_context",
        "pipeline_get_status",
        "pipeline_propose_change",
    }
    assert "rooms" in (llm.system_prompt or "") and HALL in (llm.system_prompt or "")
    results = dict(llm.tool_results)
    hall = results["b1"]["data"]
    assert hall["requirements"][0]["req"] == requirement_id(HALL, "TẢI-002")
    assert hall["lighting"]["std"] == "CS-SANH" and hall["lighting"]["E"] >= hall["lighting"]["lux"]
    saved_hall, saved_bed = results["u1"]["data"], results["u2"]["data"]
    assert (saved_hall["version"], saved_bed["version"]) == (1, 2)
    assert saved_hall["valid"] and saved_hall["issues"] == []
    assert saved_bed["terminal_points"] == 1  # điều hòa Agent đặt → điểm chờ tự sinh (F039)
    assert not [i for i in saved_bed["issues"] if i["code"] == "TERMINAL_POINT_MISSING"]

    review = draft(api, first, "devices")
    devices = review["payload"]["devices"]
    assert {d["space_id"] for d in devices} == {HALL, BEDROOM}  # lưu phòng ngủ giữ thiết bị sảnh
    point = next(d for d in devices if d["device_type"] == "junction_box")
    assert (
        point["load_class_id"] == "TẢI-006"
        and point["properties"]["terminal_point"]["source"] == "agent"
    )
    assert review["validation"]["valid"] is True

    (summary,) = api.get("/dev/agent/runs", params={"project_id": first}).json()["items"]
    assert (summary["status"], summary["rounds"], summary["tool_calls"]) == ("done", 5, 4)
    trace = api.get(f"/dev/agent/runs/{summary['id']}").json()
    assert trace["static_chars"]["tools_total"] < 10_000  # baseline F037: ~21 600 ký tự schema tool

    # Replay đúng lượt đã ghi trên project thứ hai → cùng bố trí.
    replay.extend(responses_from_trace(trace["steps"]))
    second = new_project(api, "e2e-replay")
    run_stage(api, second, "devices", "Đặt thiết bị")
    (again,) = api.get("/dev/agent/runs", params={"project_id": second}).json()["items"]
    assert (again["status"], again["rounds"], again["tool_calls"]) == ("done", 5, 4)
    assert layout(draft(api, second, "devices")) == layout(review)
