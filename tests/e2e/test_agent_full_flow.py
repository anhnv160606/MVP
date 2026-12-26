"""M47 — agent (LLM giả) đi từ bảng hỏi tới lúc kỹ sư bấm Duyệt cuối, engine thật, fake Supabase."""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi.testclient import TestClient

from agent_core.providers.scripted import ScriptedProvider, Step
from api.app import create_app
from tests.support.free_flow import STAGES, create_dxf_project, place_main, statuses
from tests.support.mcp_harness import full_playbook_backend
from tests.support.panel_playbook import add_full_panel_playbook
from tests.support.routing_playbook import add_routing_playbook
from tests.support.sizing_playbook import add_sizing_playbook
from tests.support.stage_api import finalize, project_state, wait_idle


def judged(request: Any) -> dict[str, Any]:
    data = json.loads(request.messages[-1].content)["data"]
    return {
        "stage": data["stage"],
        "findings": [
            {"item_id": i, "result": "needs_engineer", "note": "kỹ sư xem giúp mục này"}
            for i in data["missing"]
        ],
    }


def review(stage: str, text: str) -> list[Step]:
    return [
        Step(calls=[("design_review", {"stage": stage})]),
        Step(calls=[("design_review", judged)]),
        Step(text=text),
    ]


def test_from_questionnaire_to_the_engineers_final_approval(tmp_path):
    settings, client, backend = full_playbook_backend(tmp_path)
    for add in (add_full_panel_playbook, add_routing_playbook, add_sizing_playbook):
        add(client)
    provider = ScriptedProvider(
        [
            Step(calls=[("stage_start", {"stage": "devices"})]),
            Step(calls=[("stage_submit", {"stage": "devices"})]),
            *review("devices", "Thiết bị xong. Bạn đặt tủ tổng rồi bấm đi tiếp."),
            *review("panels", "Tủ điện xong."),
            *review("routing", "Tuyến xong."),
            *review("sizing", "Cả hệ thống xong, mời bạn bấm Duyệt cuối."),
        ]
    )
    app = create_app(settings, backend=backend, agent_provider=provider)
    with TestClient(app) as api:
        pid = create_dxf_project(api, "Agent đi hết luồng")
        url = f"/projects/{pid}/agent"

        def press(kind: str) -> dict[str, Any]:
            deadline = time.monotonic() + 300
            while not api.post(f"{url}/events", json={"kind": kind}).json()["started"]:
                assert time.monotonic() < deadline
                time.sleep(0.05)
            while (body := api.get(url).json())["conversation"]["status"] == "running":
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert body["conversation"]["last_outcome"]["status"] == "done", body
            return body

        press("questionnaire_submitted")
        devices = backend.revisions.latest(pid, "devices")["payload"]["devices"]
        place_main(api, pid, devices, api.get(f"/projects/{pid}/rooms").json())
        for stage in STAGES[:3]:
            versions = {s["stage"]: s["draft_version"] for s in project_state(api, pid)["stages"]}
            agreed = api.post(
                f"/projects/{pid}/stages/{stage}/agree", json={"version": versions[stage]}
            )
            assert agreed.status_code == 200, agreed.text
            body = press("agreed")
            wait_idle(api, pid)
        assert provider.finished

        # Mỗi giai đoạn có một danh sách rà đủ mục, đúng version đang có; chat không hiện lời nhắc.
        cards = [i["review"] for i in body["items"] if i["role"] == "review"]
        assert [c["stage"] for c in cards] == list(STAGES)
        now = {s["stage"]: s["draft_version"] for s in project_state(api, pid)["stages"]}
        assert {c["stage"]: c["version"] for c in cards} == {s: now[s] for s in STAGES}
        assert all(i["result"] for c in cards for i in c["items"])
        assert "Duyệt cuối" in cards[-1]["next_step"]

        # Agent dừng ở đây: chưa có gì được duyệt cho tới khi kỹ sư bấm nút.
        assert [statuses(api, pid)[s] for s in STAGES] == ["in_review"] * 4
        assert client.tables.get("design_approvals", []) == []
        done = finalize(api, pid)
        assert done.status_code == 200, done.text
        assert [statuses(api, pid)[s] for s in STAGES] == ["approved"] * 4
