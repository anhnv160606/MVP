"""M11 — phần giao diện của form sửa tủ, mạch, tuyến, tiết diện: logic thuần của ``ui.js`` chạy bằng node."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[3] / "api" / "static"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
const data = {
  panels: [{ panel_id: "P", name: "TĐT", role: "main" }, { panel_id: "Q", name: "TĐ-T2", role: "storey" }],
  feeders: [
    { feeder_id: "f0", upstream_panel_id: null, downstream_panel_id: "P" },
    { feeder_id: "f1", upstream_panel_id: "P", downstream_panel_id: "Q" },
    { feeder_id: "f2", upstream_panel_id: "Q", downstream_panel_id: "R" },
  ],
  circuits: [{ circuit_id: "c1", panel_id: "Q" }, { circuit_id: "c2", panel_id: "Q" }, { circuit_id: "c3", panel_id: "P" }],
};
const via = [{ key: "via_points", label: "Điểm đi qua", kind: "points" }];
let missing = "";
try { ui.formOperation("device", null, {}, ""); } catch (e) { missing = e.message; }
console.log(JSON.stringify({
  main: ui.sectionActions("panels", "panels", data.panels[0]),
  storey: ui.sectionActions("panels", "panels", data.panels[1]),
  circuit: ui.sectionActions("panels", "circuits", data.circuits[0]),
  route: ui.sectionActions("routing", "routes", {}),
  line: ui.sectionActions("sizing", "lines", {}),
  feeder: ui.sectionActions("panels", "feeders", data.feeders[0]),
  removePanel: ui.removalNote("panel", data.panels[1], data),
  removeCircuit: ui.removalNote("circuit", { device_ids: ["a", "b"] }, data),
  containment: ui.entityOf("containments", { containment_id: "k1" }),
  up: ui.moveItem(["a", "b", "c"], 1, -1),
  edge: ui.moveItem(["a", "b"], 0, -1),
  viaOk: ui.fieldErrors(via, { via_points: [{ x: 1, y: 2, z: null }] }),
  viaBad: ui.fieldErrors(via, { via_points: [{ x: 1, y: null }] }).length,
  viaCleared: ui.formChanges(via, { via_points: [{ x: 1, y: 2, z: 3 }] }, { via_points: [] }, new Set(["via_points"])),
  orderSame: ui.formChanges([{ key: "stops" }], { stops: ["a", "b"] }, { stops: ["a", "b"] }, new Set(["stops"])),
  number: ui.formChanges([{ key: "panel_id" }, { key: "number" }], { panel_id: "P", number: 2 }, { panel_id: "Q", number: 5 }, new Set(["panel_id"])),
  add: ui.formOperation("circuit", null, { panel_id: "Q", circuit_group: "Ổ cắm" }, ""),
  missing,
}));
"""


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_entity_form_logic(tmp_path):
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(STATIC / "ui.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["main"] == {"edit": True, "remove": False}  # tủ tổng chỉ dời, không xóa
    assert out["storey"] == out["circuit"] == {"edit": True, "remove": True}
    assert out["route"] == out["line"] == {"edit": True, "remove": False}
    assert out["feeder"] == {"edit": False, "remove": False}
    assert out["removePanel"].startswith("2 mạch và 1 tủ con chuyển về TĐT")
    assert out["removeCircuit"].startswith("2 thiết bị trở thành chưa gán mạch")
    assert out["containment"] == {"entity_type": "containment", "entity_id": "k1"}
    assert out["up"] == ["b", "a", "c"] and out["edge"] == ["a", "b"]
    assert out["viaOk"] == [] and out["viaBad"] == 1
    assert out["viaCleared"] == {"via_points": []} and out["orderSame"] == {}
    assert out["number"] == {"panel_id": "Q"}  # số do backend đề xuất không bị khóa theo
    assert out["add"]["op"] == "add" and out["add"]["entity_type"] == "circuit"
    assert "bên trong một phòng" in out["missing"]


def test_pages_wire_entity_forms_and_drop_old_form():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    plan = (STATIC / "plan.js").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    form = (STATIC / "entity_form.js").read_text(encoding="utf-8")
    assert 'id="plan-add-panel"' in html and 'id="draft-add"' in html
    assert "edit-form" not in html and "edit-form" not in app
    for snippet in ("entityActions(", "openEntity(", "confirmRemoveEntity(", "entity_type: type"):
        assert snippet in plan, snippet
    assert "plan.openEntity(" in app and "sectionActions(" in app
    assert "addPoint(" in form and "orderControl(" in form and "pointsControl(" in form
