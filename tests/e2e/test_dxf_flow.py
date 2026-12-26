"""M30 — từ file DXF mẫu tới bản nháp đi tuyến, qua Workbench API (fake Supabase, không gọi LLM).

1. Kỹ sư tải mặt bằng tổng hợp, xác nhận chiều cao, tạo project (``POST /projects/from-dxf``).
2. Nộp phiếu khảo sát; engine đặt thiết bị; không đèn nào nằm dưới thông tầng phòng khách.
3. Kỹ sư đặt tủ tổng ở phòng khách; engine dựng mỗi tầng một tủ, hoặc một tủ cả nhà (``auto``).
4. Engine đi tuyến; trục đứng nằm trong hộp kỹ thuật vẽ trên mặt bằng, mạch nào cũng có tuyến.
"""

from __future__ import annotations

import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from tests.integration.api.test_stage_routes import stage_of
from tests.support.mcp_harness import full_playbook_backend
from tests.support.panel_playbook import add_full_panel_playbook
from tests.support.routing_playbook import add_routing_playbook
from tests.unit.dxf_engine.conftest import files


@pytest.mark.parametrize("panel_mode", ["per_storey", "auto"])
def test_dxf_runs_through_devices_panels_and_routing(tmp_path, panel_mode):
    settings, client, backend = full_playbook_backend(tmp_path)
    add_full_panel_playbook(client)
    add_routing_playbook(client)
    [(name, data)] = files("00_mat_bang_tong_hop.dxf")
    parts = [("files", (name, data, "application/octet-stream"))]
    with TestClient(create_app(settings, backend=backend)) as api:
        # 1. Tạo project từ DXF.
        analysis = api.post("/dxf/analyze", files=parts).json()
        # kỹ sư đặt tên hành lang chữ L ôm thông tầng (vùng không tên lớn nhất của tầng 2)
        blank = [r for r in analysis["draft"]["storeys"][1]["rooms"] if not r["name"]]
        hall = max(blank, key=lambda r: r["area_m2"])["room_key"]
        names = {hall: "HÀNH LANG"} if panel_mode == "auto" else {}
        values = {v["key"]: v["value_m"] for v in analysis["values"] if v["value_m"] is not None}
        created = api.post(
            "/projects/from-dxf",
            files=parts,
            data={
                "name": "Nhà từ DXF",
                "request_id": str(uuid.uuid4()),
                "confirmation": json.dumps({"values": values, "room_names": names}),
            },
        )
        assert created.status_code == 201, created.text
        pid = created.json()["project_id"]
        rooms = api.get(f"/projects/{pid}/rooms").json()

        def run(stage, **options):
            base = f"/projects/{pid}/stages/{stage}"
            started = api.post(f"{base}/run", json=options)
            assert started.status_code == 202, started.text
            deadline = time.monotonic() + 180
            while stage_of(api, pid, stage)["status"] == "running":
                assert time.monotonic() < deadline, "run không kết thúc"
                time.sleep(0.1)
            assert stage_of(api, pid, stage)["status"] == "in_review", stage_of(api, pid, stage)
            return backend.revisions.latest(pid, stage)

        def approve(row, stage):
            done = api.post(
                f"/projects/{pid}/stages/{stage}/approve",
                json={"plan_id": str(row["plan_id"]), "version": row["version"]},
            )
            assert done.status_code == 200, done.text

        # 2. Khảo sát và thiết bị.
        template = api.get(f"/projects/{pid}/questionnaire/template").json()["data"]
        submitted = api.post(
            f"/projects/{pid}/questionnaire/submit",
            json={
                "model_revision": template["model_revision"],
                "expected_revision": None,
                "answers": [
                    {"question_id": "supply.phases", "value": "1"},
                    {"question_id": "supply.earthing_system", "value": "TT"},
                ],
            },
        )
        assert submitted.status_code == 200, submitted.text
        devices = run("devices")
        placed = devices["payload"]["devices"]
        lights = [d for d in placed if d["device_type"] == "light"]
        assert lights and any(d["device_type"] == "outlet" for d in placed)
        living = next(r["space_id"] for r in rooms if r["long_name"] == "PHÒNG KHÁCH")
        living_lights = [d for d in lights if d.get("space_id") == living]
        assert living_lights and all(d["position_m"]["z"] < 3.3 for d in living_lights)
        approve(devices, "devices")

        # 3. Tủ điện.
        storey = next(d["storey_id"] for d in placed if d.get("space_id") == living)
        panel = api.post(
            f"/projects/{pid}/stages/panels/main-panel",
            json={"storey_id": storey, "x_m": 3.0, "y_m": 0.13, "mounting": "surface"},
        )
        assert panel.status_code == 200, panel.text
        panels = run("panels", panel_tree_mode=panel_mode)
        assert panels["payload"]["circuits"]
        approve(panels, "panels")

        # 4. Đi tuyến.
        routing = run("routing")
        payload = routing["payload"]
        shafts = {r["space_id"] for r in rooms if r["long_name"] == "HỘP KỸ THUẬT"}
        best = payload["riser_candidates"][0]
        assert best["kind"] == "shaft_space" and best["space_id"] in shafts
        assert [r["riser_id"] for r in payload["risers"]] == [best["riser_id"]]
        errors = [i for i in routing["validation"]["issues"] if i["severity"] == "error"]
        assert errors == []
        routed = {r["owner_id"] for r in payload["routes"]}
        assert {c["circuit_id"] for c in panels["payload"]["circuits"] if c["device_ids"]} <= routed
        if panel_mode == "auto":  # một tủ: mạch tầng trên tự đi qua trục
            assert len(panels["payload"]["panels"]) == 1
            storey_of = {d["device_id"]: d["storey_id"] for d in placed}
            home = panels["payload"]["panels"][0]["storey_id"]
            upper = {
                c["circuit_id"]
                for c in panels["payload"]["circuits"]
                if any(storey_of[d] != home for d in c["device_ids"])
            }
            through = {r["owner_id"] for r in payload["routes"] if r["riser_id"]}
            assert upper and through == upper
