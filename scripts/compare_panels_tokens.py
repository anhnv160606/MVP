"""So sánh token stage panels: luồng trước F043 (21 tool hàm thuần, Agent chép payload qua từng bước)
với luồng F043 (``panel_get_overview`` + ``panel_build_plan``) trên CÙNG thiết bị đã bố trí.

Chạy tool thật trên IFC mẫu + fake Supabase (không mạng, không LLM). Mỗi vòng LLM nhận lại: prompt hệ
thống + schema tool + toàn bộ lịch sử (tham số tool call + kết quả tool, mỗi kết quả cắt ở 6000 ký tự
như ``OpenAIProvider.max_tool_chars``). Token ước lượng = ký tự/4 (cùng quy ước trang /dev).

Luồng cũ là luồng TỐI THIỂU của prompt cũ (giả định LLM chép lại đúng payload dù kết quả bị cắt):
load summary → 3 topology → propose → calc → group RCD → location từng tủ → validate → save.

    uv run python scripts/compare_panels_tokens.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.context_builder import build_panel_prompt  # noqa: E402
from agent.pipeline import TOOLSETS  # noqa: E402
from agent.runtime import PlacementBackend  # noqa: E402
from agent.runtime_panels import PanelBackend  # noqa: E402
from config.settings import Settings  # noqa: E402
from contracts.common import Stage  # noqa: E402
from database.playbook_store import PlaybookRepository  # noqa: E402
from database.questionnaire_store import QuestionnaireStore  # noqa: E402
from scripts.compare_devices_tokens import TOOL_RESULT_CAP, Session, _chars, room_items  # noqa: E402
from tests.support.panel_playbook import add_panel_playbook  # noqa: E402
from tests.support.playbook_fixture import _meta, fake_playbook_client  # noqa: E402

BASELINE_COMMIT = "7174502"  # trước F043
FIXTURE = ROOT / "tests" / "fixtures" / "Ifc4_SampleHouse.ifc"
SUPPLY = "N-1P-TT"
OLD_TOOLSET = frozenset(
    {
        "ifc_get_building_summary",
        "ifc_get_storeys",
        "ifc_get_spaces",
        "ifc_get_space_geometry",
        "ifc_get_doors_windows",
        "ifc_get_space_adjacency",
        "ifc_search_elements",
        "pipeline_get_status",
        "pipeline_propose_change",
        "panel_get_load_summary",
        "panel_suggest_topology",
        "panel_propose_circuits",
        "panel_calc_currents",
        "panel_balance_phases",
        "panel_group_rcd",
        "panel_suggest_location",
        "panel_validate",
        "panel_save_draft",
        "panel_get_draft",
        "panel_modify_draft",
        "playbook_get_parameters",
    }
)


def _old_prompt(state: dict, context: Any) -> str:
    source = subprocess.run(
        ["git", "show", f"{BASELINE_COMMIT}:agent/prompts/phase_panels.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    scope: dict[str, Any] = {}
    exec(source, scope)  # noqa: S102 — chỉ đọc hằng SYSTEM_PROMPT của commit baseline
    new = build_panel_prompt(state, context)
    from agent.prompts.phase_panels import SYSTEM_PROMPT

    return scope["SYSTEM_PROMPT"] + new[len(SYSTEM_PROMPT) :]


def _client() -> Any:
    client = fake_playbook_client()
    add_panel_playbook(client)
    client.tables["quy_tac_bao_ve_dong_ro"] = [
        {
            "ma_quy_tac": "RCD-OC",
            "nhom_mach": "Ổ cắm chung",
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
    return client


def setup(name: str) -> tuple[PanelBackend, dict, Any]:
    """Bố trí thiết bị mọi phòng (kịch bản slot cố định của compare_devices_tokens), ghim context."""
    client = _client()
    snapshot = PlaybookRepository(client).snapshot(name)
    base = PlacementBackend(Settings(_env_file=None), client, QuestionnaireStore(client))
    project = client.table("projects").insert({"name": name}).execute().data[0]["id"]
    state = {
        "project_id": project,
        "architecture_path": str(FIXTURE),
        "ifc_path": str(FIXTURE),
        "architecture_file_id": "f",
        "model_revision": "m",
        "playbook_revision": snapshot.playbook_revision,
        "questionnaire_revision": None,
        "supply_profile_id": SUPPLY,
    }
    service = base.service(state)
    registry = base.registry(state, None, service)
    for i, space in enumerate(service.spaces()):
        brief = registry.execute("devices_get_room_brief", {"space_id": space.space_id})
        if brief["status"] not in ("ok", "partial") or not brief.get("data"):
            continue
        items = room_items(brief["data"])
        if items:
            registry.execute(
                "placement_upsert_room",
                {"space_id": space.space_id, "items": items, "request_id": f"r{i}"},
            )
    panels = PanelBackend(base)
    context = panels.build_context(state, service.latest())
    return panels, state, context


def new_flow() -> tuple[dict, dict]:
    backend, state, context = setup("new")
    registry = backend.registry(state, context)
    session = Session(registry, TOOLSETS[Stage.PANELS], build_panel_prompt(state, context))
    overview = session.call("panel_get_overview", {})
    built = session.call("panel_build_plan", {"mode": "centralized", "request_id": "b1"})
    assert built["status"] in ("ok", "partial"), built
    data = built["data"]
    info = {
        "devices": sum(1 for d in context.devices if d.requires_supply),
        "circuits": len(data["circuits"]),
        "valid": data["valid"],
        "overview_chars": _chars(overview),
        "build_chars": _chars(built),
    }
    return session.finish("Đã lưu bản nháp phân tủ."), info


def old_flow() -> tuple[dict, dict]:
    backend, state, context = setup("old")
    registry = backend.registry(state, context)
    session = Session(registry, OLD_TOOLSET, _old_prompt(state, context))
    summary = session.call("panel_get_load_summary", {})["data"]
    options = {
        mode: session.call("panel_suggest_topology", {"mode": mode})
        for mode in ("centralized", "per_storey", "service_groups")
    }
    option = options["centralized"]["data"]["option"]
    proposed = session.call(
        "panel_propose_circuits",
        {"panels": option["panels"], "storey_to_panel": option["storey_to_panel"]},
    )["data"]
    currents = session.call(
        "panel_calc_currents",
        {
            "circuits": proposed["circuits"],
            "feeders": option["feeders"],
            "panels": option["panels"],
        },
    )["data"]
    rcd = session.call(
        "panel_group_rcd", {"circuits": currents["circuits"], "panels": option["panels"]}
    )["data"]
    panels = []
    for panel in option["panels"]:
        centre = next(
            c["point_m"] for c in summary["load_centers"] if c["scope_id"] == panel["storey_id"]
        )
        located = session.call(
            "panel_suggest_location",
            {
                "panel_id": panel["panel_id"],
                "panel_role": panel["role"],
                "storey_id": panel["storey_id"],
                "load_center_m": centre,
                "envelope_m": panel["envelope_m"],
            },
        )["data"]
        location = located["candidates"][0]["location"] if located["candidates"] else None
        panels.append({**panel, "location": location})
    payload = {
        "context_id": context.context_id,
        "topology_mode": "centralized",
        "supply_profile_id": SUPPLY,
        "panels": panels,
        "feeders": currents["feeders"],
        "circuits": rcd["circuits"] if rcd else currents["circuits"],
        "rcd_groups": rcd["rcd_groups"] if rcd else [],
        "phase_loads": [],
    }
    session.call("panel_validate", {"payload": payload})
    saved = session.call("panel_save_draft", {"payload": payload, "request_id": "old"})
    assert saved["status"] == "ok", saved
    truncated = sum(1 for r in session.results if _chars(r) > TOOL_RESULT_CAP)
    return session.finish("Đã lưu bản nháp phân tủ."), {"results_over_cap": truncated}


def compare() -> dict:
    new, info = new_flow()
    old, old_info = old_flow()
    return {
        "ifc": FIXTURE.name,
        **info,
        "baseline_before_F043": {**old, **old_info},
        "F043": new,
        "total_tokens_ratio": round(new["total_tokens_est"] / old["total_tokens_est"], 3),
    }


if __name__ == "__main__":
    print(json.dumps(compare(), ensure_ascii=False, indent=1))
