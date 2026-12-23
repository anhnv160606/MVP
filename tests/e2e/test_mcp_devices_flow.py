"""M03 — stage ``devices`` qua MCP bằng client giả lập (không gọi LLM), kỹ sư duyệt ở Workbench.

Kịch bản cố định trên nhà mẫu, playbook giả đủ bốn engine, MCP và Workbench mỗi bên một
``Orchestrator`` trên cùng store (như hai tiến trình):

1. Host: ``stage_start(devices)`` → ``placement_get_draft`` → dời một đèn → ``stage_submit``.
2. Kỹ sư khóa vị trí một công tắc trên Workbench (stage ``in_review``; khi phiên đang chạy Workbench
   không sửa được draft — docs/mcp-architecture.md §4).
3. Host sửa đúng trường đó → ``LOCK_CONFLICT``, chỗ khóa còn nguyên.
4. Host làm tiếp: ``stage_start`` chạy lại engine → công tắc khóa và đèn AI đã dời đều giữ nguyên (M25)
   → ``stage_submit``.
5. Kỹ sư duyệt qua API → stage ``approved``, layer IFC thiết bị được ghi và có công tắc đó.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.app import create_app
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import (
    create_project,
    full_playbook_backend,
    run_client,
    submit_survey,
)
from workflow.host_tools import HostTools


def test_host_runs_devices_through_mcp_and_engineer_lock_survives(tmp_path):
    settings, _client, backend = full_playbook_backend(tmp_path)
    with TestClient(create_app(settings, backend=backend)) as api:
        pid = create_project(settings, backend, name="mcp-m03-e2e")
        submit_survey(api, pid)
        base = f"/projects/{pid}/stages/devices"
        server = create_server(build_adapter(settings, tools=HostTools(backend, settings)))

        def host(*steps):
            async def scenario(client):
                out = []
                for name, arguments in steps:
                    result = await client.call_tool(name, {"project_id": pid, **arguments})
                    out.append((result.structured_content, result.is_error))
                return out

            return run_client(server, scenario)

        # 1. Host chạy stage, đọc, dời một đèn, nộp.
        (start, e1), (read, e2) = host(
            ("stage_start", {"stage": "devices"}), ("placement_get_draft", {"limit": 200})
        )
        assert not (e1 or e2), (start, read)
        items = read["data"]["items"]
        assert {"light", "switch", "outlet"} <= {i["device_type"] for i in items}
        light = next(i for i in items if i["device_type"] == "light")
        switch = next(i for i in items if i["device_type"] == "switch")
        moved = {**light["position_m"], "x": round(light["position_m"]["x"] + 0.05, 3)}
        version = read["data"]["version"]
        (edit, e3), (submit, e4) = host(
            (
                "placement_modify_draft",
                {
                    "expected_version": version,
                    "operations": [
                        {
                            "op": "set",
                            "entity_type": "device",
                            "entity_id": light["device_id"],
                            "path": "position_m",
                            "value": moved,
                            "reason": "Kỹ sư muốn đèn lệch về phía cửa sổ",
                        }
                    ],
                },
            ),
            ("stage_submit", {"stage": "devices"}),
        )
        assert not (e3 or e4), (edit, submit)
        assert edit["data"]["version"] == version + 1
        assert submit["data"]["status"] == "in_review"
        assert submit["data"]["review_url"].endswith(
            f"/?project={pid}&stage=devices&version={version + 1}"
        )  # M07: mở đúng version vừa nộp

        # 2. Kỹ sư mở review_url, khóa vị trí công tắc trên Workbench.
        draft = api.get(f"{base}/draft").json()
        assert draft["version"] == version + 1 and draft["stage_status"] == "in_review"
        locked = api.post(
            f"{base}/draft/operations",
            json={
                "expected_version": draft["version"],
                "operations": [
                    {
                        "op": "lock",
                        "entity_type": "device",
                        "entity_id": switch["device_id"],
                        "path": "position_m",
                        "reason": "Giữ công tắc cạnh cửa",
                    }
                ],
            },
        )
        assert locked.status_code == 200, locked.text
        engineer_version = locked.json()["version"]

        # 3. Host sửa đúng trường đã khóa → LOCK_CONFLICT, draft không đổi.
        ((conflict, e5),) = host(
            (
                "placement_modify_draft",
                {
                    "expected_version": engineer_version,
                    "operations": [
                        {
                            "op": "set",
                            "entity_type": "device",
                            "entity_id": switch["device_id"],
                            "path": "position_m",
                            "value": {**switch["position_m"], "x": switch["position_m"]["x"] + 0.3},
                            "reason": "Dời công tắc",
                        }
                    ],
                },
            )
        )
        assert e5 and conflict["issues"][0]["code"] == "LOCK_CONFLICT"
        assert api.get(f"{base}/draft").json()["version"] == engineer_version

        # 4. Host làm tiếp: chạy lại engine trong phiên mới, rồi nộp.
        (again, e6), (after, e7), (resubmit, e8) = host(
            ("stage_start", {"stage": "devices"}),
            ("placement_get_draft", {"entity_ids": [switch["device_id"], light["device_id"]]}),
            ("stage_submit", {"stage": "devices"}),
        )
        assert not (e6 or e7 or e8), (again, after, resubmit)
        assert not again["data"]["resumed"]
        rows = {i["device_id"]: i for i in after["data"]["items"]}
        kept = rows[switch["device_id"]]
        assert kept["locked_fields"] == ["position_m"]
        assert kept["position_m"] == switch["position_m"]  # chỗ khóa còn nguyên
        # M25: sửa của AI tự khóa, giữ nguyên khi engine chạy lại.
        assert rows[light["device_id"]]["position_m"] == moved
        assert rows[light["device_id"]]["agent_locked_fields"] == ["position_m"]
        assert resubmit["data"]["status"] == "in_review"

        # 5. Kỹ sư duyệt → approved, layer thiết bị được ghi.
        final = api.get(f"{base}/draft").json()
        approved = api.post(
            f"{base}/approve", json={"plan_id": final["plan_id"], "version": final["version"]}
        )
        assert approved.status_code == 200, approved.text
        ((status, _),) = host(("pipeline_get_status", {}))
        devices = next(s for s in status["data"]["stages"] if s["stage"] == "devices")
        assert devices["status"] == "approved" and devices["approved_version"] == final["version"]

        artifacts = api.get(f"/projects/{pid}/artifacts", params={"stage": "devices"}).json()
        layer = next(a for a in artifacts["items"] if a["kind"] == "ifc_layer")
        assert layer["status"] == "ready"
        content = api.get(layer["download_url"]).content
        assert content.startswith(b"ISO-10303-21")
        full = api.get(f"{base}/draft", params={"section": "devices", "limit": 200}).json()["items"]
        gid = next(d["ifc_global_id"] for d in full if d["device_id"] == switch["device_id"])
        assert gid.encode() in content
