"""F029 — e2e toàn pipeline qua API trên IFC mẫu: bảng hỏi → thiết bị → tủ → đi tuyến → sizing →
duyệt sizing (``design_apply``) → ``POST /projects/{id}/export`` (``export_build``).

Store: fake Supabase với playbook giả (giá trị chỉ dùng trong test), LLM giả lập theo kịch bản của
``tests/e2e/test_sizing_flow.py``; chạy không cần mạng.
"""

from __future__ import annotations

import csv
import io

from tests.e2e.test_phase2_flow import approve_devices, stages
from tests.e2e.test_sizing_flow import app, approve, review  # noqa: F401 — fixture ``app``
from tools.phase3.export_build import export_object_path


def export(api, project_id: str):  # noqa: ANN001, ANN201
    return api.post(f"/projects/{project_id}/export")


def test_full_pipeline_exports_ifc_csv_and_sld(app):  # noqa: F811
    api, client, _ = app
    project_id = approve_devices(api)
    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Phân tủ", "stage": "panels"}
    )
    assert run.status_code == 200, run.text
    panels = review(api, project_id, "panels")
    assert approve(api, project_id, "panels", panels["plan_id"], 1).status_code == 200

    # Edge: xuất khi sizing chưa duyệt → 409, export giữ not_started.
    early = export(api, project_id)
    assert early.status_code == 409, early.text
    assert stages(api.get(f"/projects/{project_id}").json())["export"]["status"] == "not_started"

    run = api.post(
        f"/projects/{project_id}/agent/run", json={"message": "Đi tuyến", "stage": "routing"}
    )
    assert run.status_code == 200, run.text
    routing = review(api, project_id, "routing")
    assert approve(api, project_id, "routing", routing["plan_id"], 1).status_code == 200
    sizing = review(api, project_id, "sizing")
    done = approve(api, project_id, "sizing", sizing["plan_id"], sizing["version"])
    assert done.status_code == 200, done.text
    assert done.json()["phase"] == "DESIGN_APPROVED"

    # Xuất: export → approved, phase EXPORTED, manifest có IFC gộp + CSV + SLD hoàn chỉnh.
    response = export(api, project_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert stages(body)["export"]["status"] == "approved"
    assert body["phase"] == "EXPORTED"
    manifest = body["export"]
    export_id = manifest["export_id"]
    assert [s["stage"] for s in manifest["sources"]] == ["devices", "panels", "routing", "sizing"]
    assert manifest["sources"][-1]["version"] == sizing["version"]
    assert manifest["ifc_validation"]["valid"]
    assert manifest["sld"] and {a["kind"] for a in manifest["sld"]} == {"sld_final"}
    for key, kind in (("ifc", "ifc_export"), ("cable_schedule", "cable_schedule"), ("boq", "boq")):
        assert manifest[key]["kind"] == kind and manifest[key]["status"] == "ready"
    model = client.storage.from_("ifc-files").download(
        export_object_path(project_id, export_id, "model.ifc")
    )
    assert b"IFCCABLESEGMENT" in model and b"IFCPROTECTIVEDEVICE" in model
    assert export_id.encode() in model  # Pset_MVP_Design.ExportId
    schedule = client.storage.from_("artifacts").download(
        export_object_path(project_id, export_id, "cable_schedule.csv")
    )
    assert schedule.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(schedule.decode("utf-8-sig"))))
    assert sorted(r["line_id"] for r in rows) == sorted(
        x["sizing_id"] for x in sizing["payload"]["lines"]
    )
    boq = client.storage.from_("artifacts").download(
        export_object_path(project_id, export_id, "boq.csv")
    )
    categories = {r["category"] for r in csv.DictReader(io.StringIO(boq.decode("utf-8-sig")))}
    assert {"device", "cabinet", "protective_device", "cable"} <= categories

    # Manifest lưu làm payload revision stage export (created_by=system).
    saved = [r for r in client.tables["design_revisions"] if r["stage"] == "export"]
    assert len(saved) == 1 and saved[0]["created_by"] == "system"
    assert saved[0]["payload"]["export_id"] == export_id

    # Xuất lại cùng nguồn: cùng manifest, không thêm revision/file/artifact.
    files_before = len(client.tables["project_files"])
    arts_before = len(client.tables["artifacts"])
    again = export(api, project_id)
    assert again.status_code == 200, again.text
    again_manifest = {k: v for k, v in again.json()["export"].items()}
    assert again_manifest == manifest
    assert len([r for r in client.tables["design_revisions"] if r["stage"] == "export"]) == 1
    assert len(client.tables["project_files"]) == files_before
    assert len(client.tables["artifacts"]) == arts_before
