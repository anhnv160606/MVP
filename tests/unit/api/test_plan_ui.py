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
  layers: (() => {
    const el = (guid, layer, extra = {}) => ({ guid, layer, category: "X", geometry: [], ...extra });
    const ground = { guid: "T1", role: "ground", elements: [
      el("w1", "wall"), el("f1", "furniture"), el("f2", "furniture"), el("e1", "equipment"),
      el("L1", "lighting", { electrical: true }), el("Gd1", "ifcelec", { electrical: true }),
      el("c1", "covering"), el("x1", "weird_layer"),
      { guid: "old", category: "IfcDoor", geometry: [] }, { guid: "oldL", category: "IfcLamp", type: "IfcLamp", electrical: true, geometry: [] } ] };
    const roof = { guid: "T9", role: "roof", elements: [el("s1", "slab"), el("k1", "lightning", { point: [0, 0] })] };
    const pick = (ls) => ls.map((l) => [l.key, l.count, l.empty]);
    return {
      ground: pick(ui.storeyLayers(ground, ui.planOverlay("T1", data))),
      roof: pick(ui.storeyLayers(roof, ui.planOverlay("T9", data))),
      lightDraft: ui.deviceLayer(data.devices[1]), outletDraft: ui.deviceLayer(data.devices[0]),
      hidden: [...ui.defaultHiddenLayers()],
      symbols: [ui.symbolKind({ layer: "grounding", type: "IfcBuildingElementProxy" }), ui.symbolKind({ layer: "lightning" })],
    };
  })(),
  widths: [
    ui.dragSidebarWidth("left", 270, 50, 1600), ui.dragSidebarWidth("right", 340, 50, 1600),
    ui.dragSidebarWidth("left", 270, -200, 1600), ui.dragSidebarWidth("right", 300, -900, 1000),
    ui.dragSidebarWidth("left", 270, -80, 1600), ui.dragSidebarWidth("left", 270, 900, 1000),
  ],
  layoutStates: [ui.parseLayoutState(null), ui.parseLayoutState("{bad"),
    ui.parseLayoutState(JSON.stringify({ left: 9999, right: 300, leftCollapsed: 1 })),
    ui.parseLayoutState(JSON.stringify({ left: "a", right: 970, rightCollapsed: true, chatMax: true })),
    ui.parseLayoutState("[]"), ui.parseLayoutState("7")],
  fits: (() => {
    const saved = (left, right, extra = {}) => ({ left, right, leftCollapsed: false, rightCollapsed: false, ...extra });
    const wide = saved(270, 1500);
    const out = {
      wide: ui.fitLayout(wide, 1600), leftClosed: ui.fitLayout({ ...wide, leftCollapsed: true }, 1600),
      normal: ui.fitLayout(saved(270, 340), 1600), small: ui.fitLayout(wide, 1100),
      closed: ui.fitLayout(saved(270, 900, { rightCollapsed: true }), 1600),
      info: ui.fitLayout(saved(270, 900, { rightCollapsed: true }), 1600, true),
      room: [801, 850, 1000, 1001, 1100, 1200, 1600].flatMap((w) => [saved(640, 2000), saved(270, 340), saved(180, 180)]
        .map((s) => { const f = ui.fitLayout(s, w); return [w - 40 - f.left - f.right, f.right]; })),
    };
    return { ...out, untouched: wide.right };
  })(),
  modes: (() => {
    const has = (key, layer) => ui.modeHiddenLayers(key).has(layer);
    const rec = (guid, layer, z_level) => ({ guid, layer, z_level });
    return {
      keys: ui.PLAN_MODES.map((m) => m.key),
      fallback: [ui.planMode(null), ui.planMode("cũ"), ui.planMode("architecture")],
      hidden: Object.fromEntries(ui.PLAN_MODES.map((m) => [m.key, [...ui.modeHiddenLayers(m.key)].sort()])),
      known: [...ui.FURNISHING_LAYERS, ...ui.ELECTRIC_LAYERS].every((k) => ui.PLAN_LAYERS.some((l) => l.key === k)),
      newLayers: ["sanitary", "kitchen", "plant"].map((layer) => ui.elementLayer({ layer })),
      wall: ui.PLAN_MODES.some((m) => has(m.key, "wall") || has(m.key, "space") || has(m.key, "door")),
      order: ui.drawSequence([rec("table", "furniture", 0.75), rec("wall", "wall"), rec("chair", "furniture", 0.5),
        rec("old", "furniture")]).map((r) => r.guid),
      detail: [ui.detailMinPx([[[0, 0], [1, 0]]]), ui.detailMinPx([Array(2500).fill([0, 0])]),
        ui.showsDetail(2, 30, 10), ui.showsDetail(2, 30, 20)],
    };
  })(),
  noCircuit: ui.circuitOfDevice(undefined, "d1"),
  deviceNames: [ui.deviceName({ ...data.devices[0], name: "Ổ cắm phòng khách 2" }),
    ui.deviceName(data.devices[1]), ui.deviceName({ ...data.devices[0], device_type: "appliance", name: null })],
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


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_storey_layers_split_lighting_and_role_layers(tmp_path):
    layers = run_ui(tmp_path)["layers"]
    ground = {k: (n, empty) for k, n, empty in layers["ground"]}
    # Mọi lớp có phần tử đều có chip; lớp lạ → "Khác"; cache cũ (không có `layer`) vẫn phân lớp được.
    assert ground["furniture"] == (2, False) and ground["equipment"] == (1, False)
    assert (
        ground["other"] == (1, False)
        and ground["door"] == (1, False)
        and ground["covering"] == (1, False)
    )
    # Chiếu sáng tách riêng: đèn IFC (kể cả cache cũ IfcLamp) + đèn draft; thiết bị IFC trùng draft bị ẩn.
    assert ground["lighting"] == (2, False)
    assert "ifcelec" not in ground  # Gd1 được vẽ từ draft (hiddenIfcGuids)
    assert ground["devices"] == (2, False)  # ổ cắm + công tắc draft, không gồm đèn
    # Tầng 1: lớp nối đất luôn có chip, IFC không có dữ liệu → empty; không có lớp chống sét.
    assert ground["grounding"] == (0, True) and "lightning" not in ground
    roof = {k: (n, empty) for k, n, empty in layers["roof"]}
    assert (
        roof["lightning"] == (1, False) and "grounding" not in roof and roof["slab"] == (1, False)
    )
    order = [k for k, _, _ in layers["ground"]]
    assert order.index("covering") < order.index("wall") < order.index("furniture")
    assert layers["lightDraft"] == "lighting" and layers["outletDraft"] == "devices"
    assert layers["hidden"] == ["covering"]  # trần/ốp tắt sẵn; sàn/mái hiện
    assert layers["symbols"] == ["earth", "lightning"]


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_display_modes_and_furniture_layers(tmp_path):
    modes = run_ui(tmp_path)["modes"]
    assert modes["keys"] == ["architecture", "design"]
    assert modes["fallback"] == ["design", "design", "architecture"]  # giá trị lạ → mặc định
    hidden = modes["hidden"]
    assert hidden["design"] == ["covering"]
    assert {"devices", "lighting", "panels", "routes", "ifcelec"} <= set(hidden["architecture"])
    assert not {"furniture", "sanitary", "kitchen", "plant"} & set(hidden["architecture"])
    assert modes["known"] and modes["newLayers"] == ["sanitary", "kitchen", "plant"]
    assert modes["wall"] is False  # tường, phòng, cửa hiện ở mọi chế độ
    # Món cao vẽ sau để che món thấp; bản ghi không có z_level giữ thứ tự, nằm dưới.
    assert modes["order"] == ["wall", "old", "chair", "table"]
    assert modes["detail"] == [24, 40, False, True]  # thu nhỏ: ẩn nét chi tiết


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_sidebar_drag_width_collapse_and_saved_state(tmp_path):
    out = run_ui(tmp_path)
    grow_left, grow_right, collapse, clamp, shrink, clamp_left = out["widths"]
    assert grow_left == {"width": 320, "collapsed": False}
    assert grow_right == {"width": 290, "collapsed": False}  # kéo sang phải làm cột phải hẹp lại
    assert collapse == {"width": 270, "collapsed": True}  # hẹp hơn ngưỡng → thu gọn, nhớ độ rộng cũ
    assert clamp == {"width": 700, "collapsed": False}  # M61: cột phải tối đa 70% cửa sổ
    assert clamp_left == {"width": 450, "collapsed": False}  # cột trái vẫn 45%
    assert shrink == {"width": 190, "collapsed": False}
    default, broken, saved, wide, array, number = out["layoutStates"]
    assert (
        default
        == broken
        == array
        == number
        == {"left": 270, "right": 340, "leftCollapsed": False, "rightCollapsed": False}
    )
    assert saved == {"left": 640, "right": 300, "leftCollapsed": True, "rightCollapsed": False}
    # M61: chat rộng hơn 640 vẫn nhớ; phóng to thì không
    assert wide == {"left": 270, "right": 970, "leftCollapsed": False, "rightCollapsed": True}


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_shown_widths_always_leave_room_for_the_plan(tmp_path):
    """M61: cửa sổ nhỏ lại chỉ làm hẹp độ rộng hiển thị, không sửa độ rộng đã lưu."""
    fits = run_ui(tmp_path)["fits"]
    assert fits["wide"] == {"left": 270, "right": 970, "infoOnly": False}
    assert fits["leftClosed"] == {"left": 0, "right": 1120, "infoOnly": False}  # đủ 70%
    assert fits["normal"] == {"left": 270, "right": 340, "infoOnly": False}
    assert fits["small"] == {"left": 270, "right": 470, "infoOnly": False}
    assert fits["untouched"] == 1500
    assert all(plan >= 320 and right >= 180 for plan, right in fits["room"])
    # chat thu gọn: chọn phần tử thì cột phải tạm mở, chỉ cho khung thông tin
    assert fits["closed"] == {"left": 270, "right": 0, "infoOnly": False}
    assert fits["info"] == {"left": 270, "right": 380, "infoOnly": True}


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_device_name_prefers_backend_name(tmp_path):
    """F042: tên thiết bị backend gán; draft cũ chưa có tên → nhãn loại."""
    assert run_ui(tmp_path)["deviceNames"] == ["Ổ cắm phòng khách 2", "Đèn", "Thiết bị tiêu thụ"]
