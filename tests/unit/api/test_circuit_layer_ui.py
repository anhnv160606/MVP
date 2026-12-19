"""M21 — Workbench: lớp phân mạch trên mặt bằng và tab SLD, logic thuần trong ``api/static/ui.js``."""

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
const ui = await import(pathToFileURL(process.argv[2]).href);
const dev = (id, x, y, s = "T1") => ({ device_id: id, storey_id: s, position_m: { x, y, z: 0.4 } });
const panel = (id, name, storey, x, y) => ({ panel_id: id, name, storey_id: storey,
  location: { position_m: { x, y, z: 1.5 } } });
const data = {
  devices: [dev("a", 0, 0), dev("b", 3, 0), dev("c", 1, 0), dev("d", 5, 5, "T2"), { device_id: "nopos", storey_id: "T1" }],
  panels: [panel("P1", "TĐ-T1", "T1", -1, 0), panel("P2", "TĐ-T2", "T2", 9, 9)],
  circuits: [
    { circuit_id: "c2", panel_id: "P1", number: 2, device_ids: ["b", "a", "c", "nopos"] },
    { circuit_id: "c1", panel_id: "P1", number: 1, device_ids: ["d"] },
    { circuit_id: "c3", panel_id: "P2", number: 1, device_ids: ["d"] },
    { circuit_id: "empty", panel_id: "P1", number: 3, device_ids: [] },
  ],
  rcd_groups: [{ rcd_group_id: "G1", name: "RCD1", required_idn_ma: 30, required_type: "A" }],
};
const t1 = ui.circuitSchematic("T1", data);
const t2 = ui.circuitSchematic("T2", data);
const shuffled = ui.circuitSchematic("T1", { ...data, devices: [...data.devices].reverse(),
  circuits: [...data.circuits].reverse() });
const circuit = { circuit_id: "c9", panel_id: "P1", name: "C9 – Ổ cắm WC", number: 9, kind: "socket",
  circuit_group: "Ổ cắm", device_ids: ["a"], phases: ["L2"], p_installed_w: 1440, demand_factor: 0.7,
  p_demand_w: 1008, power_factor: 0.85, ib_a: 5.39, rcd_group_id: "G1", dedicated: false };
const noRcd = { ...circuit, rcd_group_id: null, ib_a: null, demand_factor: null };
console.log(JSON.stringify({
  t1, t2, shuffled,
  overlayCount: ui.planOverlay("T1", data).circuits.length,
  layers: ui.storeyLayers({ elements: [] }, ui.planOverlay("T1", data)).filter((l) => l.key === "circuits"),
  electric: ui.ELECTRIC_LAYERS.includes("circuits"),
  archHides: ui.modeHiddenLayers("architecture").has("circuits"),
  info: ui.circuitInfoSections(circuit, data),
  infoNoRcd: ui.circuitInfoSections(noRcd, data),
}));
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> dict:
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static/ui.js")
    runner = tmp_path_factory.mktemp("m21") / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(STATIC / "ui.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_circuit_chain_starts_near_panel_and_runs_home(out):
    by_id = {c["circuit_id"]: c for c in out["t1"]}
    # mạch không có thiết bị ở tầng này (c1, c3, empty) không vẽ; thiết bị thiếu vị trí bị bỏ
    assert set(by_id) == {"c2"}
    c2 = by_id["c2"]
    assert c2["device_ids"] == ["a", "c", "b"]  # gần tủ (-1, 0) nhất trước, rồi láng giềng gần nhất
    assert c2["label"] == "TĐ-T1/C2"
    assert len(c2["segments"]) == 2
    assert c2["homeRun"]["x2"] == -1 and c2["homeRun"]["y2"] == 0 and c2["offStorey"] is None
    assert c2["anchor"] == {"x": 0, "y": 0}
    # cung lệch vuông góc 25 % độ dài đoạn, cùng một phía
    seg = c2["segments"][1]
    assert (seg["cx"], seg["cy"]) == (2, 0.5)


def test_off_storey_panel_shows_label_instead_of_home_run(out):
    by_id = {c["circuit_id"]: c for c in out["t2"]}
    assert set(by_id) == {"c1", "c3"}
    assert by_id["c1"]["homeRun"] is None and by_id["c1"]["offStorey"] == "TĐ-T1"
    assert by_id["c3"]["homeRun"] is not None and by_id["c3"]["offStorey"] is None


def test_schematic_is_deterministic_and_colours_are_stable(out):
    assert out["shuffled"] == out["t1"]
    colours = {c["circuit_id"]: c["color"] for c in out["t2"]}
    assert colours["c1"] != colours["c3"]


def test_circuit_layer_chip_follows_electric_layers(out):
    assert out["overlayCount"] == 1
    assert out["layers"] == [{"key": "circuits", "label": "Phân mạch", "count": 1, "empty": False}]
    assert out["electric"] is True and out["archHides"] is True


def test_circuit_info_is_read_only_with_dash_for_missing_values(out):
    info = {title: dict(rows) for title, rows in out["info"]}
    assert info["Mạch"]["Tủ"] == "TĐ-T1" and info["Mạch"]["Pha"] == "L2"
    assert info["Tải"] == {
        "Công suất đặt": "1.44 kW",
        "Hệ số nhu cầu": "0.70",
        "Công suất tính toán": "1.01 kW",
        "Hệ số công suất": "0.85",
        "Dòng Ib": "5.4 A",
    }
    assert info["Bảo vệ & cáp"]["Chống dòng rò (RCD)"] == "RCD1 · IΔn 30 mA · loại A"
    assert info["Bảo vệ & cáp"]["Cáp"].startswith("—")
    plain = {title: dict(rows) for title, rows in out["infoNoRcd"]}
    assert plain["Bảo vệ & cáp"]["Chống dòng rò (RCD)"] == "không"
    assert plain["Tải"]["Dòng Ib"] == "—" and plain["Tải"]["Hệ số nhu cầu"] == "—"


def test_page_wires_sld_tab_and_drops_inline_viewer():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    plan = (STATIC / "plan.js").read_text(encoding="utf-8")
    sld = (STATIC / "sld.js").read_text(encoding="utf-8")
    assert (
        'data-view="sld-view"' in html and 'id="sld-canvas"' in html and 'id="sld-scroll"' in html
    )
    assert 'id="sld-viewer"' not in html
    assert 'from "./sld.js"' in app and "plan.showEntity(" in app and "plan.focus(" in app
    assert '"rcd_groups"' in plan and "drawCircuit(" in plan and "rooms: st.rooms" in plan
    # SLD vẽ từ bản nháp bằng createElementNS + textContent, không chèn markup
    assert 'from "./sld_layout.js"' in sld and "innerHTML" not in sld and "DOMParser" not in sld
