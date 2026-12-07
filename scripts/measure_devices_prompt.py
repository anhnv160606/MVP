"""Đo kích thước tĩnh của lượt Agent stage devices (prompt hệ thống + schema tool) trên IFC mẫu.

Không gọi mạng, không gọi LLM: dùng fake Supabase + playbook giả của test. Ước lượng token = ký tự/4
(cùng quy ước với trang /dev). Dùng để so sánh trước/sau F040.

    uv run python scripts/measure_devices_prompt.py [đường_dẫn_ifc]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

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


def measure(ifc: Path) -> dict:
    client = fake_playbook_client()
    snapshot = PlaybookRepository(client).snapshot("measure")
    backend = PlacementBackend(Settings(_env_file=None), client, QuestionnaireStore(client))
    state = {
        "project_id": "measure",
        "architecture_path": str(ifc),
        "ifc_path": str(ifc),
        "architecture_file_id": "f",
        "model_revision": "m",
        "playbook_revision": snapshot.playbook_revision,
        "questionnaire_revision": None,
        "object_rules": [r for r in snapshot.object_rules if r.terminal_class_id is None],
    }
    service = backend.service(state)
    registry = backend.registry(state, None, service)
    schemas = registry.subset(TOOLSETS[Stage.DEVICES]).schemas()
    tools = {s["name"]: len(json.dumps(s, ensure_ascii=False)) for s in schemas}
    prompt = build_device_context(state, {"requirements": []}, "", room_index(service))
    total = len(prompt) + sum(tools.values())
    return {
        "ifc": ifc.name,
        "system_prompt_chars": len(prompt),
        "tools": len(tools),
        "tools_chars": sum(tools.values()),
        "static_chars": total,
        "static_tokens_est": round(total / 4),
        "per_tool": dict(sorted(tools.items(), key=lambda kv: -kv[1])),
    }


if __name__ == "__main__":
    target = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else ROOT / "tests" / "fixtures" / "Ifc4_SampleHouse.ifc"
    )
    print(json.dumps(measure(target), ensure_ascii=False, indent=1))
