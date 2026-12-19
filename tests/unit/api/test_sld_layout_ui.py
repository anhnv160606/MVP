"""M21 — Workbench: bố cục SLD vẽ trên trình duyệt (``api/static/sld_layout.js``, chạy bằng node, không DOM)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[3] / "api" / "static"
NODE = shutil.which("node")

RUNNER = r"""
import { pathToFileURL } from "node:url";
const L = await import(pathToFileURL(process.argv[2]).href);
const loc = (space, x) => ({ space_id: space, position_m: { x, y: 0, z: 1.5 } });
const panel = (id, name, storey, role, location) => ({ panel_id: id, name, storey_id: storey, role,
  phases: ["L1", "L2", "L3"], location });
const feeder = (id, up, down) => ({ feeder_id: id, name: "F-" + down, upstream_panel_id: up,
  downstream_panel_id: down, phases: ["L1", "L2", "L3"], p_installed_w: 9000, p_demand_w: 6000, ib_a: 9.6 });
const circuit = (id, panelId, number, rcd = null) => ({ circuit_id: id, panel_id: panelId, name: "C" + number +
  " – Ổ cắm", number, phases: ["L1"], p_installed_w: 1440, p_demand_w: 1008, ib_a: 5.39, rcd_group_id: rcd,
  device_ids: [] });
const data = {
  storeys: [{ guid: "T1", name: "Tầng 1", elevation: 0 }, { guid: "T2", name: "Tầng 2", elevation: 3.6 }],
  panels: [
    panel("P", "TĐ-T1", "T1", "main", loc("S1", 2)),
    panel("Q", "TĐ-T2", "T2", "storey", loc("S2", 5)),
    panel("R", "TĐ-T2B", "T2", "sub", loc("S2", 1)),
  ],
  feeders: [feeder("f-P", null, "P"), feeder("f-Q", "P", "Q"), feeder("f-R", "Q", "R")],
  circuits: [circuit("c3", "P", 3), circuit("c1", "P", 1, "G1"), circuit("c2", "P", 2), circuit("c4", "P", 4, "G1")],
  rcd_groups: [{ rcd_group_id: "G1", panel_id: "P", name: "RCD1 – Khu ướt", implementation: "shared_rccb",
    required_idn_ma: 30, required_type: "A" }],
  roomName: (id) => ({ S1: "Kho", S2: "Hành lang" })[id] || id,
};
const protection = { kind: "mcb", curve: "C", in_a: 16, poles: 1, breaking_capacity_ka: 6, idn_ma: null };
const line = (owner) => ({ owner_id: owner, length_m: 12.34, protection, cable: { material: "Cu", insulation: "PVC",
  cores: 1, phase_mm2: 2.5 }, installation: { method: "B1" }, voltage_drop: { du_total_pct: 1.234 },
  short_circuit: { ik_max_origin_ka: 4.5, ik_min_end_ka: 0.8123 } });
const sizing = L.sizingIndex({ lines: [line("c2"), line("f-P")], rcd_selections: [],
  panel_selections: [{ panel_id: "P", main_protection: { ...protection, kind: "mccb", in_a: 63, poles: 4 },
    cabinet_catalog_id: "VT-24", modules_used: 18, modules_available: 24, spare_pct: 25, busbar_ik_max_ka: 6.2 }] });
const tree = L.treeLayout(data);
const again = L.treeLayout({ ...data, panels: [...data.panels].reverse(), feeders: [...data.feeders].reverse() });
const prelim = L.panelLayout("P", data, null);
const final = L.panelLayout("P", data, sizing);
console.log(JSON.stringify({
  tree, same: JSON.stringify(again) === JSON.stringify(tree),
  prelim, final, missing: L.panelLayout("X", data, null),
  emptyQ: L.panelLayout("Q", data, null).empty,
  blocks: L.circuitBlocks(data.circuits, data.rcd_groups).map((b) => [b.group && b.group.rcd_group_id, b.circuits.map((c) => c.circuit_id)]),
  device: L.deviceText({ kind: "rcbo", curve: "C", in_a: 20, poles: 2, idn_ma: 30, rcd_type: "A" }),
  cable: [L.cableText({ material: "Cu", insulation: "XLPE", cores: 3, phase_mm2: 4 }), L.cableText({ material: "Cu", insulation: "PVC", cores: 1, phase_mm2: 1.5 })],
}));
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> dict:
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static/sld_layout.js")
    runner = tmp_path_factory.mktemp("sld") / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(STATIC / "sld_layout.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_tree_has_one_band_per_storey_highest_on_top(out):
    bands = out["tree"]["bands"]
    assert [b["name"] for b in bands] == ["Tầng 2", "Tầng 1"]
    assert bands[0]["y"] < bands[1]["y"]
    boxes = {p["panel_id"]: p for p in out["tree"]["panels"]}
    assert boxes["Q"]["y"] == boxes["R"]["y"] < boxes["P"]["y"]
    assert boxes["P"]["circuits"] == 4 and boxes["P"]["sub"] == "Tủ tổng · 3P"


def test_tree_groups_panels_in_room_columns_sorted_by_position(out):
    cols = [(c["storey_id"], c["label"]) for c in out["tree"]["columns"]]
    assert cols == [("T2", "Hành lang"), ("T1", "Kho")]
    boxes = {p["panel_id"]: p for p in out["tree"]["panels"]}
    # cùng phòng S2: R (x = 1) đứng trước Q (x = 5)
    assert boxes["R"]["x"] < boxes["Q"]["x"]


def test_feeders_run_from_source_or_upstream_bottom_to_downstream_panel(out):
    tree = out["tree"]
    boxes = {p["panel_id"]: p for p in tree["panels"]}
    lines = {f["feeder_id"]: f for f in tree["feeders"]}
    assert set(lines) == {"f-P", "f-Q", "f-R"}
    src = tree["source"]
    root = lines["f-P"]["points"]
    assert root[0][1] == src["y"] and root[-1] == [boxes["P"]["x"] + 52, boxes["P"]["y"] + 66]
    up = lines["f-Q"]["points"]
    assert up[0][1] == boxes["P"]["y"] + 66  # ra từ đáy tủ tổng
    assert up[-1] == [boxes["Q"]["x"] + 52, boxes["Q"]["y"] + 66]  # lên đáy tủ tầng trên
    assert all(
        a[0] == b[0] or a[1] == b[1]
        for f in lines.values()
        for a, b in zip(f["points"], f["points"][1:])
    )
    assert len({f["color"] for f in lines.values()}) == 3
    assert lines["f-Q"]["info"] == "F-Q · L1/L2/L3 · Ptt 6.00 kW · Ib 9.6 A"
    assert out["same"] is True  # không phụ thuộc thứ tự danh sách


def test_panel_sld_groups_rcd_circuits_and_keeps_content(out):
    assert out["blocks"] == [["G1", ["c1", "c4"]], [None, ["c2"]], [None, ["c3"]]]
    p = out["prelim"]
    assert p["head"]["title"] == "SLD sơ bộ — TĐ-T1"
    assert p["head"]["subtitle"] == "Tủ tổng · 3 pha (L1/L2/L3)"
    assert p["bus"]["label"] == "TĐ-T1 · L1/L2/L3 + N"
    assert p["incoming"]["lines"][0] == "F-P — từ Điểm đấu nối nguồn"
    assert [c["circuit_id"] for c in p["circuits"]] == ["c1", "c4", "c2", "c3"]
    assert [r["label"] for r in p["rowLabels"]] == ["Pha", "Pb (kW)", "Ptt (kW)", "Ib (A)"]
    assert p["circuits"][0]["values"] == ["L1", "1.44", "1.01", "5.4"]
    group = p["groups"][0]
    assert group["shared"] is True and group["subBus"] is not None
    assert group["info"] == "RCCB chung · IΔn 30 mA · loại A"
    xs = [c["x"] for c in p["circuits"]]
    assert group["x"] < xs[0] and xs[1] < group["x"] + group["w"] < xs[2]
    assert out["missing"] is None and out["emptyQ"] is True


def test_final_sld_adds_breaker_cable_and_panel_selection(out):
    f = out["final"]
    assert f["head"]["title"] == "SLD hoàn chỉnh — TĐ-T1"
    assert "Vỏ tủ VT-24 · mô đun 18/24 (dự phòng 25 %)" in f["head"]["subtitle"]
    assert f["bus"]["label"].endswith("CB tổng MCCB C63A 4P · Ik max 6.20 kA")
    assert len(f["rowLabels"]) == 12
    c2 = next(c for c in f["circuits"] if c["circuit_id"] == "c2")
    assert c2["values"][4:] == [
        "MCB C16 1P",
        "6",
        "Cu/PVC 2.5",
        "12.3",
        "B1",
        "1.23",
        "4.50",
        "0.812",
    ]
    assert c2["breaker"] is True
    c3 = next(c for c in f["circuits"] if c["circuit_id"] == "c3")
    assert c3["values"][4:] == ["—"] * 8 and c3["breaker"] is False
    assert f["incoming"]["lines"][2].startswith("MCB C16A 1P · Cu/PVC 2.5 mm² · L 12.3 m")
    assert out["device"] == "RCBO C20A 2P 30mA A"
    assert out["cable"] == ["Cu/XLPE 3×4", "Cu/PVC 1.5"]
