"""Logic thuần mặt bằng 2D trong ``api/static/ui.js`` (overlay theo tầng, kéo thả → draft/operations)."""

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
const meta = { locked_fields: [] };
const device = (id, storey, type, x) => ({ device_id: id, ifc_global_id: "G" + id, device_type: type,
  ifc_class: "IfcOutlet", storey_id: storey, space_id: "S1", position_m: { x, y: 1, z: 0.3 }, meta });
const seg = (storey, a, b) => ({ segment_id: "s", storey_id: storey, zone: "ceiling", length_m: 1,
  start: a, end: b, host_ids: [], containment_id: "c1", space_id: null });
const data = {
  devices: [device("d1", "T1", "outlet", 1), device("d2", "T2", "light", 2),
            { ...device("d3", "T1", "switch", 3), meta: { locked_fields: ["position_m"] } }],
  panels: [{ panel_id: "p1", name: "TĐ-T1", storey_id: "T1", meta,
             location: { position_m: { x: 5, y: 6, z: 1.5 }, orientation: { yaw_deg: 90 } } },
           { panel_id: "p2", name: "TĐ-T2", storey_id: "T1", location: null, meta }],
  routes: [{ route_id: "r1", owner_type: "circuit", owner_id: "c1", via_points: [], meta, segments: [
             seg("T1", { x: 0, y: 0, z: 2.8 }, { x: 3, y: 0, z: 2.8 }),
             seg("T1", { x: 3, y: 0, z: 2.8 }, { x: 3, y: 0, z: 0.3 }),
             seg("T2", { x: 0, y: 0, z: 5.8 }, { x: 0, y: 2, z: 5.8 })] },
           { route_id: "r2", owner_type: "feeder", owner_id: "f1", meta, segments: [
             seg("T2", { x: 0, y: 0, z: 5.8 }, { x: 1, y: 0, z: 5.8 })] }],
  containments: [{ containment_id: "c1", storey_id: "T1", path: [{ x: 0, y: 0, z: 2.8 }, { x: 3, y: 0, z: 2.8 }] }],
  risers: [{ riser_id: "R1", storey_ids: ["T1", "T2"], axis_point_m: { x: 9, y: 9, z: 0 } }],
  changes: { devices: new Map([["device:d1", "new"]]), panels: new Map(), routing: new Map([["route:r1", "affected"]]) },
};
const t1 = ui.planOverlay("T1", data);
const ops = {
  device: ui.dragOperation("device", data.devices[0], { x: 1.234567, y: 2.5 }, ""),
  panel: ui.dragOperation("panel", data.panels[0], { x: 4, y: 6.5 }, "gần cửa"),
  route: ui.dragOperation("route", data.routes[0], { x: 1, y: 1, z: 2.8 }, "tránh dầm"),
};
let feederError = null;
try { ui.dragOperation("route", data.routes[1], { x: 0, y: 0, z: 0 }, ""); } catch (e) { feederError = e.message; }
console.log(JSON.stringify({
  devices: t1.devices.map((d) => [d.id, d.kind, d.status, d.locked]),
  panels: t1.panels.map((p) => [p.id, p.x, p.y, p.yaw]),
  routes: t1.routes.map((r) => [r.id, r.lines.length, r.verticals.length, r.status]),
  containments: t1.containments.map((c) => c.points),
  risers: t1.risers.map((r) => r.id),
  hidden: [...t1.hiddenIfcGuids].sort(),
  t2routes: ui.planOverlay("T2", data).routes.map((r) => r.id),
  empty: ui.planOverlay("T1", null),
  ops, feederError,
  kinds: [ui.symbolKind({ ifc_class: "IfcLightFixture" }), ui.symbolKind({ type: "IfcElectricDistributionBoard" }),
          ui.symbolKind({ device_type: "junction_box", ifc_class: "IfcJunctionBox" }), ui.symbolKind({ type: "IfcSensor" })],
  events: [
    ui.isOverlayEvent({ type: "tool_result", payload: { name: "placement_save_draft" } }),
    ui.isOverlayEvent({ type: "tool_result", payload: { name: "routing_modify_draft" } }),
    ui.isOverlayEvent({ type: "tool_result", payload: { name: "placement_validate" } }),
    ui.isOverlayEvent({ type: "stage_status", payload: {} }),
    ui.isOverlayEvent({ type: "done", replayed: true }),
  ],
  circuit: ui.circuitOfDevice([{ circuit_id: "c1", device_ids: ["d1"] }], "d1").circuit_id,
  noCircuit: ui.circuitOfDevice(undefined, "d1"),
}));
"""


def run_ui(tmp_path: Path) -> dict:
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(UI)], capture_output=True, text=True, encoding="utf-8", timeout=60
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_plan_overlay_filters_by_storey(tmp_path):
    out = run_ui(tmp_path)
    assert out["devices"] == [["d1", "outlet", "new", False], ["d3", "switch", "", True]]
    assert out["panels"] == [["p1", 5, 6, 90]]  # tủ chưa có vị trí không vẽ
    assert out["routes"] == [["r1", 1, 1, "affected"]]  # đoạn đứng thành điểm
    assert out["containments"] == [[[0, 0], [3, 0]]]
    assert out["risers"] == ["R1"]
    assert out["hidden"] == ["Gd1", "Gd2", "Gd3"]  # thiết bị draft không vẽ trùng từ IFC
    assert out["t2routes"] == ["r1", "r2"]
    assert out["empty"]["devices"] == [] and out["empty"]["routes"] == []


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_drag_operations_keep_height_and_reason(tmp_path):
    ops = run_ui(tmp_path)["ops"]
    assert ops["device"] == {
        "op": "set",
        "entity_type": "device",
        "entity_id": "d1",
        "path": "position_m",
        "value": {"x": 1.2346, "y": 2.5, "z": 0.3},
        "reason": "Kéo thả trên mặt bằng",
    }
    assert ops["panel"]["path"] == "location.position_m"
    assert (
        ops["panel"]["value"] == {"x": 4, "y": 6.5, "z": 1.5}
        and ops["panel"]["reason"] == "gần cửa"
    )
    assert ops["route"]["entity_type"] == "route" and ops["route"]["path"] == "via_points"
    assert ops["route"]["value"] == [{"x": 1, "y": 1, "z": 2.8}]


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_feeder_route_rejects_via_points_and_event_filter(tmp_path):
    out = run_ui(tmp_path)
    assert "mạch nhánh" in out["feederError"]  # backend chỉ hỗ trợ via_points cho mạch nhánh
    assert out["kinds"] == ["light", "panel", "junction_box", "other"]
    assert out["events"] == [True, True, False, True, False]
    assert out["circuit"] == "c1" and out["noCircuit"] is None
