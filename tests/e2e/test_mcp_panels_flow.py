"""M05 — stage ``panels`` qua MCP bằng client giả lập (không gọi LLM), kỹ sư duyệt ở Workbench.

Kịch bản cố định trên nhà mẫu, fake Supabase, playbook giả đủ cho engine đặt thiết bị (M12–M15) và
engine tủ điện (M20, ``add_full_panel_playbook``):

1. ``devices`` qua host rồi kỹ sư duyệt ở Workbench.
2. Host ``stage_start(panels)`` khi chưa có tủ tổng → ``main_panel_missing`` kèm việc kỹ sư cần làm.
3. Kỹ sư đặt tủ tổng sát tường phòng khách (``POST .../panels/main-panel``).
4. Host ``stage_start(panels)``: engine dựng phương án; ``panel_get_draft`` đọc và giải thích; đổi tên một
   mạch bằng ``panel_modify_draft``; xóa tủ tổng kỹ sư đã khóa bị từ chối (``LOCK_CONFLICT``); ``stage_submit``.
5. SLD sơ bộ có trong artifact; kỹ sư duyệt → ``panels`` ``approved``.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.app import create_app
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import (
    LIVING,
    create_project,
    full_playbook_backend,
    run_client,
    submit_survey,
)
from tests.support.panel_playbook import add_full_panel_playbook
from workflow.host_tools import HostTools


def test_host_runs_panels_through_mcp_and_engineer_approves(tmp_path):
    settings, client, backend = full_playbook_backend(tmp_path)
    add_full_panel_playbook(client)
    with TestClient(create_app(settings, backend=backend)) as api:
        pid = create_project(settings, backend, name="mcp-m05-e2e")
        submit_survey(api, pid)
        server = create_server(build_adapter(settings, tools=HostTools(backend, settings)))

        def host(*steps):
            async def scenario(client):
                out = []
                for name, arguments in steps:
                    result = await client.call_tool(name, {"project_id": pid, **arguments})
                    out.append((result.structured_content, result.is_error))
                return out

            return run_client(server, scenario)

        def approve(stage):
            latest = backend.revisions.latest(pid, stage)
            done = api.post(
                f"/projects/{pid}/stages/{stage}/approve",
                json={"plan_id": str(latest["plan_id"]), "version": latest["version"]},
            )
            assert done.status_code == 200, done.text

        # 1. devices: host chạy và nộp, kỹ sư duyệt.
        (start, e1), (submit, e2) = host(
            ("stage_start", {"stage": "devices"}), ("stage_submit", {"stage": "devices"})
        )
        assert not (e1 or e2), (start, submit)
        approve("devices")

        # 2. Chưa có tủ tổng: engine không chạy, host được bảo nhờ kỹ sư đặt tủ.
        ((missing, e3),) = host(("stage_start", {"stage": "panels"}))
        assert e3 and missing["issues"][0]["data"]["reason"] == "main_panel_missing"
        assert "tủ tổng" in missing["issues"][0]["message"]

        # 3. Kỹ sư đặt tủ tổng sát tường phòng khách.
        ((spaces, _),) = host(("ifc_get_spaces", {}))
        living = next(s for s in spaces["data"] if s["space_id"] == LIVING)
        box = living["bbox"]
        placed = api.post(
            f"/projects/{pid}/stages/panels/main-panel",
            json={
                "storey_id": living["storey_id"],
                "x_m": box["max"]["x"] - 0.02,
                "y_m": box["min"]["y"] + 2.5,
                "mounting": "surface",
            },
        )
        assert placed.status_code == 200, placed.text

        # 4. Host chạy engine, đọc, giải thích, sửa nhỏ, nộp.
        ((start, e4),) = host(("stage_start", {"stage": "panels"}))
        assert not e4, start
        assert set(start["data"]["tools"]) >= {"panel_get_draft", "panel_modify_draft"}
        assert "tủ" in start["data"]["engine_summary"]
        (panels, e5), (circuits, e6) = host(
            ("panel_get_draft", {"section": "panels"}),
            ("panel_get_draft", {"section": "circuits", "limit": 200}),
        )
        assert not (e5 or e6), (panels, circuits)
        summary = circuits["data"]["summary"]
        assert summary["panels"] >= 1 and summary["circuits"] == circuits["page"]["total"] > 0
        assert summary["rationale"]  # lý do chia tủ để host giải thích
        circuit = circuits["data"]["items"][0]
        assert "device_count" in circuit and "device_ids" not in circuit  # dạng gọn
        version = circuits["data"]["version"]
        (renamed, e7), (refused, e8) = host(
            (
                "panel_modify_draft",
                {
                    "expected_version": version,
                    "operations": [
                        {
                            "op": "set",
                            "entity_type": "circuit",
                            "entity_id": circuit["circuit_id"],
                            "path": "name",
                            "value": "Mạch đèn khách",
                            "reason": "Kỹ sư muốn đặt tên dễ đọc",
                        }
                    ],
                },
            ),
            (
                "panel_modify_draft",
                {
                    "expected_version": version + 1,
                    "operations": [
                        {
                            "op": "remove",
                            "entity_type": "panel",
                            "entity_id": panels["data"]["items"][0]["panel_id"],
                            "reason": "thử bỏ tủ",
                        }
                    ],
                },
            ),
        )
        assert not e7 and renamed["data"]["version"] == version + 1, renamed
        assert e8 and refused["issues"][0]["code"] == "LOCK_CONFLICT"
        ((submitted, e9),) = host(("stage_submit", {"stage": "panels"}))
        assert not e9 and submitted["data"]["status"] == "in_review", submitted
        assert submitted["data"]["review_url"].endswith(f"stage=panels&version={version + 1}")

        # 5. SLD sơ bộ và duyệt.
        latest = backend.revisions.latest(pid, "panels")
        names = {c["circuit_id"]: c["name"] for c in latest["payload"]["circuits"]}
        assert names[circuit["circuit_id"]] == "Mạch đèn khách"
        artifacts = api.get(f"/projects/{pid}/artifacts", params={"stage": "panels"}).json()
        assert any(a["status"] == "ready" for a in artifacts["items"]), artifacts
        approve("panels")
        ((status, _),) = host(("pipeline_get_status", {}))
        stages = {s["stage"]: s["status"] for s in status["data"]["stages"]}
        assert stages["panels"] == "approved"
