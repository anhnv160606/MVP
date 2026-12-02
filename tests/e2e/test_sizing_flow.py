"""F027 — e2e stage ``sizing`` qua API: Phase 0–2 trên IFC mẫu (nguồn 1 pha TT, một nhóm RCCB chung
cho mọi mạch) → đi tuyến → duyệt routing **tự chạy sizing** (engine 3.3–3.8 lưu draft, SLD hoàn
chỉnh) → Agent (LLM giả lập) đọc draft và giải thích → kỹ sư chọn tay cáp (tự khóa, kiểm tra lại,
SLD mới) → duyệt sizing.

Store: fake Supabase với playbook giả (giá trị chỉ dùng trong test), chạy không cần mạng.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase2_flow import (
    approve_devices,
    currents,
    device_proposals,
    locate,
    plan,
    propose,
    result_of,
    stages,
)
from tests.e2e.test_routing_flow import routing_script
from tests.fakes.scripted_llm import ScriptedLLM, call, factory, say
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.routing_playbook import add_routing_playbook
from tests.support.sizing_playbook import add_sizing_playbook
from tools.phase2.panel_sld import sld_object_path

RCD = "RCD-1"


def plan_with_rcd(llm: ScriptedLLM, context_id: str) -> dict:
    """Phương án tủ của F017 + một nhóm RCCB chung 30 mA cho mọi mạch có tải (nguồn TT)."""
    payload = plan(llm, context_id)
    wired = [c for c in payload["circuits"] if c["kind"] != "spare"]
    for c in wired:
        c["rcd_group_id"] = RCD
    payload["rcd_groups"] = [
        {
            "rcd_group_id": RCD,
            "panel_id": payload["panels"][0]["panel_id"],
            "name": "RCCB 1",
            "circuit_ids": [c["circuit_id"] for c in wired],
            "implementation": "shared_rccb",
            "required_idn_ma": 30,
            "required_type": "A",
            "reason": "Nguồn TT: bảo vệ chống điện giật bằng RCD",
            "rule_ids": [],
            "meta": {
                "origin": "agent",
                "locked_fields": [],
                "inputs_fingerprint": "0" * 64,
                "updated_in_version": 1,
            },
        }
    ]
    return payload


def panel_script(context_id: list[str]):
    def remember(llm: ScriptedLLM):
        marker = '"context_id": "'
        start = llm.system_prompt.index(marker) + len(marker)
        context_id.append(llm.system_prompt[start : llm.system_prompt.index('"', start)])
        return call("panel_get_load_summary", {})

    def save(llm: ScriptedLLM):
        payload = plan_with_rcd(llm, context_id[-1])
        return call("panel_save_draft", {"payload": payload, "request_id": "e2e-panels-rcd"})

    return [
        remember,
        call("panel_suggest_topology", {"mode": "centralized"}),
        propose,
        currents,
        locate,
        save,
        say("Đã lưu bản nháp phân tủ."),
    ]


def first_circuit(llm: ScriptedLLM) -> str:
    items = result_of(llm, "sizing_get_draft")["data"]["items"]
    return next(i["owner_id"] for i in items if i["owner_type"] == "circuit")


def sizing_script():
    return [
        call("sizing_get_draft", {"section": "lines"}),
        lambda llm: call(
            "sizing_explain_entity", {"entity_type": "line", "entity_id": first_circuit(llm)}
        ),
        say("Đã rà soát kết quả sizing."),
    ]


@pytest.fixture
def app(tmp_path):
    client = fake_playbook_client()
    add_panel_playbook(client)
    add_routing_playbook(client)
    add_sizing_playbook(client)
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=10)
    context_ids: list[str] = []
    llm_factory = factory(
        [
            call("placement_save_draft", {"proposals": device_proposals(), "request_id": "d-1"}),
            say("Đã lưu bố trí thiết bị."),
        ],
        panel_script(context_ids),
        routing_script(),
        sizing_script(),
    )
    backend = PlacementBackend(
        settings, client, QuestionnaireStore(client), llm_factory=llm_factory
    )
    with TestClient(create_app(settings, backend=backend)) as api:
        yield api, client, llm_factory


def approve(api, project_id: str, stage: str, plan_id: str, version: int):
    return api.post(
        f"/projects/{project_id}/review/approve",
        params={"stage": stage},
        json={"plan_id": plan_id, "version": version, "reviewer_id": str(uuid.uuid4())},
    )


def review(api, project_id: str, stage: str) -> dict:
    return api.get(f"/projects/{project_id}/review", params={"stage": stage}).json()["plan"]


def edit(api, project_id: str, plan_id: str, version: int, operations: list[dict]):
    return api.post(
        f"/projects/{project_id}/review/operations",
        params={"stage": "sizing"},
        json={"plan_id": plan_id, "expected_version": version, "operations": operations},
    )


def test_sizing_flow(app):
    api, client, llm_factory = app
    project_id = approve_devices(api)
    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert run.status_code == 200, run.text
    panels = review(api, project_id, "panels")
    assert panels["validation"]["valid"], panels["validation"]["issues"]
    assert approve(api, project_id, "panels", panels["plan_id"], 1).status_code == 200
    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Đi tuyến", "stage": "routing"}
    )
    assert run.status_code == 200, run.text
    routing = review(api, project_id, "routing")

    # Duyệt routing → Orchestrator tự chạy sizing (engine lưu draft v1, Agent rà soát 3.9).
    done = approve(api, project_id, "routing", routing["plan_id"], 1)
    assert done.status_code == 200, done.text
    state = done.json()
    assert stages(state)["routing"]["status"] == "approved"
    assert stages(state)["sizing"]["status"] == "in_review", state["last_error"]
    assert state["phase"] == "REVIEW_SIZING"

    sizing = review(api, project_id, "sizing")
    assert sizing["version"] == 1
    payload = sizing["payload"]
    wired = [c["circuit_id"] for c in panels["payload"]["circuits"] if c["kind"] != "spare"]
    assert sorted(x["owner_id"] for x in payload["lines"]) == sorted(wired)
    assert [r["rcd_group_id"] for r in payload["rcd_selections"]] == [RCD]
    assert payload["rcd_selections"][0]["protection"]["kind"] == "rccb"
    assert len(payload["panel_selections"]) == 1
    assert sizing["validation"]["valid"], sizing["validation"]["issues"]
    codes = {i["code"] for i in sizing["validation"]["issues"]}
    assert "PLAYBOOK_UNVERIFIED" in codes  # catalog test "Cần xác minh"
    assert "NO_ROUTE" in codes  # feeder từ điểm đấu nối nguồn chưa có route (cảnh báo)
    assert [r["stage"] for r in sizing["source_refs"]["upstream"]] == ["panels", "routing"]

    # AC1: SLD hoàn chỉnh có CB, cáp, ΔU%, Ik (artifact sld_final cho v1).
    arts = [r for r in client.tables["artifacts"] if r["stage"] == "sizing"]
    assert arts and {r["kind"] for r in arts} == {"sld_final"}
    assert {r["status"] for r in arts} == {"ready"} and {r["version"] for r in arts} == {1}
    panel_id = payload["panel_selections"][0]["panel_id"]
    svg = client.storage.buckets["artifacts"][
        sld_object_path(project_id, sizing["plan_id"], 1, panel_id, "sizing")
    ].decode()
    line = payload["lines"][0]
    assert "SLD hoàn chỉnh" in svg and "RCCB" in svg
    assert f"MCB C{line['protection']['in_a']:g}" in svg
    assert f"Cu/PVC {line['cable']['phase_mm2']:g}" in svg
    assert f"{line['voltage_drop']['du_total_pct']:.2f}" in svg
    assert f"Ik max {payload['panel_selections'][0]['busbar_ik_max_ka']:.2f} kA" in svg

    # Agent 3.9: chỉ có tool đọc/giải thích/sửa/rerun, không có approve/apply/export.
    llm = llm_factory.created[-1]
    assert {"sizing_get_draft", "sizing_explain_entity", "sizing_modify_draft"} <= llm.tool_names
    assert "sizing_run" not in llm.tool_names
    assert not any(
        n.endswith(("_approve", "_apply")) or n.startswith("export_") for n in llm.tool_names
    )
    explained = result_of(llm, "sizing_explain_entity")
    assert explained["status"] == "ok"
    assert any("ΔU%" in s for s in explained["data"]["calculation_steps"])

    # AC2: kỹ sư chọn tay cáp lớn hơn → trường tự khóa, kiểm tra lại, SLD mới cho v2.
    target = line["owner_id"]
    op = {
        "op": "set",
        "entity_type": "line",
        "entity_id": target,
        "path": "cable.catalog_id",
        "value": "CU-PVC-1C-10",
        "reason": "Kỹ sư chọn cáp 10 mm²",
    }
    edited = edit(api, project_id, sizing["plan_id"], 1, [op])
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == 2 and edited.json()["validation"]["valid"]
    after = review(api, project_id, "sizing")
    changed = next(x for x in after["payload"]["lines"] if x["owner_id"] == target)
    assert changed["cable"]["catalog_id"] == "CU-PVC-1C-10"
    assert changed["meta"]["locked_fields"] == ["cable.catalog_id"]
    assert changed["meta"]["origin"] == "engineer"
    assert changed["voltage_drop"]["du_own_pct"] < line["voltage_drop"]["du_own_pct"]
    assert changed["overload"]["iz_a"] > line["overload"]["iz_a"]
    v2 = [r for r in client.tables["artifacts"] if r["stage"] == "sizing" and r["version"] == 2]
    assert v2 and {r["kind"] for r in v2} == {"sld_final"}

    # Edge: sửa trên bản cũ → 409; catalog không tồn tại → 422; duyệt bản cũ → 409.
    assert edit(api, project_id, sizing["plan_id"], 1, [op]).status_code == 409
    bad = edit(api, project_id, sizing["plan_id"], 2, [{**op, "value": "KHONG-CO"}])
    assert bad.status_code == 422
    assert approve(api, project_id, "sizing", sizing["plan_id"], 1).status_code == 409
    final = approve(api, project_id, "sizing", sizing["plan_id"], 2)
    assert final.status_code == 200, final.text
    assert stages(final.json())["sizing"]["status"] == "approved"

    # F028: duyệt sizing → design_apply ghi layer_panels cuối + layer_routing (artifact ifc_layer).
    files = {
        r["file_kind"]: r
        for r in client.tables["project_files"]
        if r["object_path"].endswith(f"sizing-{sizing['plan_id']}-v2.ifc")
    }
    assert set(files) == {"layer_panels", "layer_routing", "working_model"}
    layer = client.storage.from_("ifc-files").download(files["layer_routing"]["object_path"])
    assert b"IFCCABLESEGMENT" in layer and b"IFCDISTRIBUTIONCIRCUIT" in layer
    panels_layer = client.storage.from_("ifc-files").download(files["layer_panels"]["object_path"])
    assert b"IFCPROTECTIVEDEVICE" in panels_layer
    applied = [
        r for r in client.tables["artifacts"] if r["stage"] == "sizing" and r["kind"] == "ifc_layer"
    ]
    assert {r["file_id"] for r in applied} == {
        files["layer_panels"]["id"],
        files["layer_routing"]["id"],
    }
