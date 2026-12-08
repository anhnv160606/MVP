"""F027 — e2e stage ``sizing`` qua API: Phase 0–2 trên IFC mẫu (nguồn 1 pha TT, một nhóm RCCB chung
cho mọi mạch) → đi tuyến → duyệt routing **tự chạy sizing** (engine 3.3–3.8 lưu draft, SLD hoàn
chỉnh) → Agent (LLM giả lập) đọc draft và giải thích → kỹ sư chọn tay cáp (tự khóa, kiểm tra lại,
SLD mới) → duyệt sizing.

Store: fake Supabase với playbook giả (giá trị chỉ dùng trong test), chạy không cần mạng.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase2_flow import (
    approve_devices,
    device_proposals,
    result_of,
    stages,
)
from tests.e2e.test_phase2_flow import panel_script as phase2_script
from tests.e2e.test_routing_flow import routing_script
from tests.fakes.scripted_llm import ScriptedLLM, call, factory, say
from tests.support.devices_script import upsert_call
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import _meta, fake_playbook_client
from tests.support.routing_playbook import add_routing_playbook
from tests.support.sizing_playbook import add_sizing_playbook
from tests.support.stage_api import approve as approve  # noqa: PLC0414 — tái xuất cho test khác
from tests.support.stage_api import draft, operate, run_stage
from tests.support.storage_read import stored_ifc
from tools.phase2.panel_sld import sld_object_path


def add_rcd_rule(client) -> None:  # noqa: ANN001
    """Quy tắc RCD test (giá trị chỉ dùng trong test): mọi mạch có tải dùng chung RCCB 30 mA loại A
    (nguồn TT). F043: ``panel_build_plan`` tự gom nhóm RCD từ quy tắc này."""
    client.tables["quy_tac_bao_ve_dong_ro"] = [
        {
            "ma_quy_tac": "RCD-TEST",
            "nhom_mach": None,
            "loai_khong_gian": None,
            "muc_yeu_cau": "bat_buoc",
            "idn_ma": 30,
            "loai_rcd": "A",
            "cach_thuc_hien": "shared_rccb",
            "uu_tien": 10,
            "so_hieu_van_ban": None,
            **_meta(),
        }
    ]


def panel_script(context_id: list[str]):
    return phase2_script(context_id, "e2e-panels-rcd")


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
    add_rcd_rule(client)
    add_routing_playbook(client)
    add_sizing_playbook(client)
    settings = Settings(_env_file=None, workspace_dir=str(tmp_path / "ws"), max_agent_rounds=10)
    context_ids: list[str] = []
    llm_factory = factory(
        [
            upsert_call(device_proposals(), "d-1"),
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


def review(api, project_id: str, stage: str) -> dict:
    plan = draft(api, project_id, stage)
    assert plan is not None, f"{stage}: chưa có draft"
    return plan


def edit(api, project_id: str, version: int, operations: list[dict]):
    return operate(api, project_id, "sizing", version, operations)


def test_sizing_flow(app):
    api, client, llm_factory = app
    project_id = approve_devices(api)
    run_stage(api, project_id, "panels", "Phân tủ")
    panels = review(api, project_id, "panels")
    assert panels["validation"]["valid"], panels["validation"]["issues"]
    assert approve(api, project_id, "panels", panels["plan_id"], 1).status_code == 200
    run_stage(api, project_id, "routing", "Đi tuyến")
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
    (group,) = panels["payload"]["rcd_groups"]
    assert group["implementation"] == "shared_rccb" and sorted(group["circuit_ids"]) == sorted(
        wired
    )
    assert [r["rcd_group_id"] for r in payload["rcd_selections"]] == [group["rcd_group_id"]]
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
    edited = edit(api, project_id, 1, [op])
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
    assert edit(api, project_id, 1, [op]).status_code == 409
    bad = edit(api, project_id, 2, [{**op, "value": "KHONG-CO"}])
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
    layer = stored_ifc(client.storage.from_("ifc-files"), files["layer_routing"]["object_path"])
    assert b"IFCCABLESEGMENT" in layer and b"IFCDISTRIBUTIONCIRCUIT" in layer
    panels_layer = stored_ifc(
        client.storage.from_("ifc-files"), files["layer_panels"]["object_path"]
    )
    assert b"IFCPROTECTIVEDEVICE" in panels_layer
    applied = [
        r for r in client.tables["artifacts"] if r["stage"] == "sizing" and r["kind"] == "ifc_layer"
    ]
    assert {r["file_id"] for r in applied} == {
        files["layer_panels"]["id"],
        files["layer_routing"]["id"],
    }
