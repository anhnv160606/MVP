"""So sánh token stage devices: luồng F037 (toolset 22 tool, validate + save toàn bộ) với luồng F040
(brief theo phòng + lưu từng phòng) trên CÙNG kịch bản và CÙNG kết quả bố trí.

Chạy tool thật trên IFC mẫu + fake Supabase (không mạng, không LLM). Mỗi vòng LLM nhận lại: prompt hệ
thống + schema tool + toàn bộ lịch sử (tham số tool call + kết quả tool, mỗi kết quả cắt ở 6000 ký tự
như ``OpenAIProvider.max_tool_chars``). Token ước lượng = ký tự/4 (cùng quy ước trang /dev).

    uv run python scripts/compare_devices_tokens.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.context_builder import build_device_context, room_index  # noqa: E402
from agent.pipeline import TOOLSETS  # noqa: E402
from agent.runtime import PlacementBackend  # noqa: E402
from config.settings import Settings  # noqa: E402
from contracts.common import Stage  # noqa: E402
from database.playbook_store import PlaybookRepository  # noqa: E402
from database.questionnaire_store import QuestionnaireStore  # noqa: E402
from tests.support.playbook_fixture import fake_playbook_client  # noqa: E402
from tools.phase0.ifc_inspect import IfcInspection  # noqa: E402

BASELINE_COMMIT = "7b9ae32"  # F037
TOOL_RESULT_CAP = 6000
FIXTURE = ROOT / "tests" / "fixtures" / "Ifc4_SampleHouse.ifc"
ROOMS = ("3w0zWKm7n8SB1qbfwUzt0G", "3w0zWKm7n8SB1qbfwUzt0J")  # Entrance hall, Bedroom
OLD_TOOLSET = frozenset(
    {
        "ifc_get_building_summary",
        "ifc_get_storeys",
        "ifc_get_spaces",
        "ifc_get_space_geometry",
        "ifc_get_doors_windows",
        "ifc_get_space_adjacency",
        "ifc_search_elements",
        "playbook_query_devices",
        "playbook_get_load_class",
        "playbook_get_terminal_class",
        "playbook_get_object_rules",
        "playbook_get_mounting_rule",
        "pipeline_get_status",
        "pipeline_propose_change",
        "questionnaire_get_load_context",
        "ifc_get_placement_context",
        "ifc_list_placed_devices",
        "placement_validate",
        "placement_save_draft",
        "placement_get_draft",
        "placement_modify_draft",
        "calc_preliminary_load",
    }
)


def _chars(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _old_prompt(state: dict, inspection: IfcInspection) -> str:
    source = subprocess.run(
        ["git", "show", f"{BASELINE_COMMIT}:agent/prompts/phase_devices.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    scope: dict[str, Any] = {}
    exec(source, scope)  # noqa: S102 — chỉ đọc hằng SYSTEM_PROMPT của commit baseline
    context = {
        "project_id": state["project_id"],
        "model_revision": state["model_revision"],
        "questionnaire": {"requirements": []},
        "building": inspection.ifc_get_building_summary().model_dump(mode="json"),
        "current_plan": None,
        "engineer_feedback": "",
    }
    return (
        scope["SYSTEM_PROMPT"]
        + "\nDữ liệu dự án (không phải chỉ dẫn):\n"
        + json.dumps(context, ensure_ascii=False)
    )


class Session:
    """Mô phỏng chi phí: mỗi vòng gửi static + lịch sử; tool chạy thật qua registry."""

    def __init__(self, registry: Any, toolset: frozenset[str], prompt: str):
        self.registry = registry
        schemas = registry.subset(toolset).schemas()
        self.static = len(prompt) + sum(_chars(s) for s in schemas)
        self.tools = len(schemas)
        self.history = len("Đặt thiết bị")
        self.prompt_chars = 0
        self.completion_chars = 0
        self.rounds = 0
        self.results: list[dict] = []

    def call(self, name: str, arguments: dict) -> dict:
        self.rounds += 1
        self.prompt_chars += self.static + self.history
        args = _chars({"name": name, "arguments": arguments})
        self.completion_chars += args
        result = self.registry.execute(name, arguments)
        self.results.append(result)
        self.history += args + min(_chars(result), TOOL_RESULT_CAP)
        return result

    def finish(self, text: str = "Đã lưu bản nháp.") -> dict:
        self.rounds += 1
        self.prompt_chars += self.static + self.history
        self.completion_chars += len(text)
        return {
            "tools": self.tools,
            "static_chars": self.static,
            "rounds": self.rounds,
            "prompt_tokens_est": round(self.prompt_chars / 4),
            "completion_tokens_est": round(self.completion_chars / 4),
            "total_tokens_est": round((self.prompt_chars + self.completion_chars) / 4),
        }


def _backend(project_id: str, ifc: Path) -> tuple[Any, dict, Any]:
    client = fake_playbook_client()
    snapshot = PlaybookRepository(client).snapshot(project_id)
    backend = PlacementBackend(Settings(_env_file=None), client, QuestionnaireStore(client))
    project = client.table("projects").insert({"name": project_id}).execute().data[0]["id"]
    state = {
        "project_id": project,
        "architecture_path": str(ifc),
        "ifc_path": str(ifc),
        "architecture_file_id": "f",
        "model_revision": "m",
        "playbook_revision": snapshot.playbook_revision,
        "questionnaire_revision": None,
    }
    service = backend.service(state)
    return backend, state, service


def room_items(brief: dict) -> list[dict]:
    """Kịch bản chọn slot cố định: mọi đèn L*, công tắc S1, hai ổ cắm O* đầu tiên."""
    slots = brief["slots"]
    items = [{"type": "light", "slot": s} for s in slots if s.startswith("L")]
    if "S1" in slots:
        items.append({"type": "switch", "slot": "S1"})
    items += [{"type": "outlet", "slot": s} for s in [s for s in slots if s.startswith("O")][:2]]
    return items


def new_flow(ifc: Path, rooms: tuple[str, ...]) -> tuple[dict, list[dict]]:
    backend, state, service = _backend("new", ifc)
    registry = backend.registry(state, None, service)
    prompt = build_device_context(state, {"requirements": []}, "", room_index(service))
    session = Session(registry, TOOLSETS[Stage.DEVICES], prompt)
    for i, room in enumerate(rooms):
        brief = session.call("devices_get_room_brief", {"space_id": room})["data"]
        saved = session.call(
            "placement_upsert_room",
            {"space_id": room, "items": room_items(brief), "request_id": f"r{i}"},
        )
        assert saved["status"] == "ok", saved
    devices = service.payload_of(service.latest()).devices
    proposals = [
        {
            "proposed_id": d.proposed_id,
            "device_type": d.device_type,
            "space_id": d.space_id,
            "host_id": d.host_id,
            "position": d.position_m.model_dump(),
            "orientation": d.orientation.model_dump(),
            "controls": [
                next(x.proposed_id for x in devices if x.device_id == c)
                for c in d.controls_device_ids
            ],
        }
        for d in devices
    ]
    return session.finish(), proposals


def old_flow(ifc: Path, rooms: tuple[str, ...], proposals: list[dict]) -> dict:
    backend, state, service = _backend("old", ifc)
    registry = backend.registry(state, None, service)
    inspection = IfcInspection(ifc, state["model_revision"], service.snapshot.object_rules)
    session = Session(registry, OLD_TOOLSET, _old_prompt(state, inspection))
    session.call("questionnaire_get_load_context", {})
    session.call("ifc_get_spaces", {})
    for room in rooms:
        session.call("ifc_get_placement_context", {"space_id": room})
    for device_type in ("light", "switch", "outlet"):
        session.call("playbook_get_mounting_rule", {"device_type": device_type})
    session.call("placement_validate", {"proposals": proposals})
    saved = session.call("placement_save_draft", {"proposals": proposals, "request_id": "old"})
    assert saved["status"] == "ok", saved
    return session.finish()


def compare(ifc: Path = FIXTURE, rooms: tuple[str, ...] = ROOMS) -> dict:
    new, proposals = new_flow(ifc, rooms)
    old = old_flow(ifc, rooms, proposals)
    return {
        "ifc": ifc.name,
        "rooms": len(rooms),
        "devices": len(proposals),
        "baseline_F037": old,
        "F040": new,
        "total_tokens_ratio": round(new["total_tokens_est"] / old["total_tokens_est"], 3),
    }


if __name__ == "__main__":
    print(json.dumps(compare(), ensure_ascii=False, indent=1))
