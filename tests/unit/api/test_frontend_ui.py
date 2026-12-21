"""Logic thuần ``api/static/ui.js`` khi stage chưa có bản nháp (section null, không có item).

Hồi quy: ``renderEditForm()`` gọi ``editableFields(null, undefined)`` → ``entityOf`` chạy
``section.replace`` trên ``null`` và frontend báo "Cannot read properties of null (reading 'replace')".
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[3] / "api" / "static" / "ui.js"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
console.log(JSON.stringify({
  fields: ui.editableFields(null, undefined),
  entity: ui.entityOf(null, undefined),
  known: ui.entityOf("devices", { device_id: "d1" }),
  unknown: ui.entityOf("widgets", { widget_id: "w1" }),
  content: ui.contentFields("devices", {
    p_w: null, host_id: "h1", rule_ids: [], device_id: "d1",
    ifc_class: "IfcLightFixture", meta: { locked_fields: [] },
  }),
  contentEmpty: ui.contentFields(null, undefined),
  message: ui.describeEvent({ type: "message", payload: { text: "Bắt đầu" } }),
}));
"""


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_ui_helpers_tolerate_missing_draft(tmp_path):
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(UI)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    out = json.loads(result.stdout)
    assert out["fields"] == []
    assert out["entity"] == {"entity_type": "", "entity_id": ""}
    assert out["known"] == {"entity_type": "device", "entity_id": "d1"}
    assert out["unknown"] == {"entity_type": "widget", "entity_id": "w1"}
    assert out["contentEmpty"] == []
    assert out["message"] == "Hệ thống: Bắt đầu"  # engine chạy, không phải Agent


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_content_fields_show_ifc_class_first_untruncated(tmp_path):
    """Cột "Nội dung" không cắt JSON: ifc_class lên đầu, bỏ meta và id thực thể."""
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(UI)], capture_output=True, text=True, timeout=60, check=True
    )
    out = json.loads(result.stdout)
    assert out["content"] == [
        ["ifc_class", "IfcLightFixture"],
        ["p_w", "null"],
        ["host_id", "h1"],
        ["rule_ids", "[]"],
    ]


@pytest.mark.parametrize("path", ["/", "/static/app.js"])
def test_pages_and_assets_are_revalidated_together(path):
    """Hồi quy F046: ``/`` thiếu ``Cache-Control`` → trình duyệt ghép HTML cũ với JS mới, ``plan.js``
    lỗi vì thiếu ``#plan-add-outlet`` và danh sách project không được tải."""
    from fastapi.testclient import TestClient

    from api.frontend import create_preview_app

    response = TestClient(create_preview_app()).get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


DEEP_LINK = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
const pid = "0b9f8c1e-1111-4222-8333-444455556666";
console.log(JSON.stringify({
  ok: ui.deepLink(`?project=${pid}&stage=devices`),
  badStage: ui.deepLink(`?project=${pid}&stage=hack`),
  badProject: ui.deepLink("?project=../../x&stage=devices"),
  none: ui.deepLink(""),
}));
"""


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_review_url_deep_link_opens_project_and_stage(tmp_path):
    """M02: ``review_url`` = ``/?project=<uuid>&stage=<stage>``; giá trị lạ bị bỏ qua."""
    runner = tmp_path / "runner.mjs"
    runner.write_text(DEEP_LINK, encoding="utf-8")
    out = json.loads(
        subprocess.run(
            [NODE, str(runner), str(UI)], capture_output=True, text=True, timeout=60, check=True
        ).stdout
    )
    pid = "0b9f8c1e-1111-4222-8333-444455556666"
    assert out["ok"] == {"project": pid, "stage": "devices"}
    assert out["badStage"] == {"project": pid, "stage": None}
    assert out["badProject"] is None and out["none"] is None
    app = (UI.parent / "app.js").read_text(encoding="utf-8")
    assert "deepLink(location.search)" in app and "selectProject(link.project)" in app
