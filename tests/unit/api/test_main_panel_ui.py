"""M20 — Workbench: kỹ sư đặt tủ tổng trên mặt bằng và chọn kiểu tủ trước khi chạy (``api/static/``)."""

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
const loc = (mounting) => ({ space_id: "S", host_id: "W", mounting, position_m: { x: 1, y: 2, z: 1.5 },
  orientation: { yaw_deg: 0 } });
const main = { panel_id: "P1", role: "main", storey_id: "T1", location: loc("recessed") };
const storeyPanel = { panel_id: "P2", role: "storey", storey_id: "T2", location: loc("surface") };
const env = { width_m: 0.4, height_m: 0.25, depth_m: 0.1 };
const moved = { validation: { issues: [{ code: "STALE_SOURCE", data: { check: "main_panel_moved" } }] } };
console.log(JSON.stringify({
  main: ui.mainPanelOf([storeyPanel, main])?.panel_id ?? null,
  noMain: ui.mainPanelOf([storeyPanel, { ...main, location: null }]),
  gateNoMain: ui.runGate("panels", null),
  gateMain: ui.runGate("panels", main),
  gateOther: ui.runGate("devices", null),
  bodyPanels: ui.runBody("panels", "single"),
  bodyOdd: ui.runBody("panels", "lạ"),
  bodyDevices: ui.runBody("devices", "single"),
  request: ui.mainPanelRequest("T1", { x: 1.234567, y: -2.000049 }, "surface", 4, true),
  requestNew: ui.mainPanelRequest("T1", { x: 1, y: 2 }, "khác", null, false),
  fits: ui.mainPanelVerdict({ fits: true, envelope_m: env, location: loc("recessed") }),
  bad: ui.mainPanelVerdict({ fits: false, envelope_m: env, location: loc("recessed"),
    problem: { reason: "door", shortfall_m: 0.237, message: "tủ vướng cửa đi, thiếu 23,7 cm" } }),
  moved: ui.mainPanelMoved(moved),
  notMoved: [ui.mainPanelMoved({ validation: { issues: [] } }), ui.mainPanelMoved(null)],
  modes: ui.PANEL_TREE_MODES.map((m) => m.value),
  labels: [ui.treeModeLabel("per_storey"), ui.treeModeLabel("auto")],
}));
"""


def run_ui(tmp_path) -> dict:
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
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_run_needs_main_panel_and_sends_tree_mode(tmp_path):
    out = run_ui(tmp_path)
    assert out["main"] == "P1" and out["noMain"] is None
    # Chưa có tủ tổng: nút Chạy của stage panels bị khóa và nói rõ phải làm gì.
    assert out["gateNoMain"]["disabled"] is True and "đặt tủ tổng" in out["gateNoMain"]["reason"]
    assert out["gateMain"] == {"disabled": False, "reason": ""}
    assert out["gateOther"]["disabled"] is False
    assert out["bodyPanels"]["panel_tree_mode"] == "single"
    assert out["bodyOdd"]["panel_tree_mode"] == "auto"  # giá trị lạ → mặc định
    assert "panel_tree_mode" not in out["bodyDevices"]
    assert out["modes"] == ["auto", "single", "per_storey"]
    assert out["labels"] == ["Mỗi tầng một tủ", "Tự động"]


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_main_panel_request_and_verdict(tmp_path):
    out = run_ui(tmp_path)
    assert out["request"] == {
        "storey_id": "T1",
        "x_m": 1.2346,
        "y_m": -2.0,
        "mounting": "surface",
        "expected_version": 4,
        "dry_run": True,
    }
    # Chưa có bản nháp: expected_version null; cách lắp lạ → âm tường.
    assert out["requestNew"]["expected_version"] is None
    assert out["requestNew"]["mounting"] == "recessed" and out["requestNew"]["dry_run"] is False
    assert out["fits"] == {"ok": True, "text": "Vừa chỗ: tủ lắp âm cỡ 0,40 × 0,25 m."}
    # Không vừa: giữ lý do và số cm thiếu của engine, vẫn cho lưu.
    assert out["bad"]["ok"] is False
    assert "thiếu 23,7 cm" in out["bad"]["text"] and "Vẫn lưu được" in out["bad"]["text"]
    assert out["moved"] is True and out["notMoved"] == [False, False]


def test_pages_wire_main_panel_and_tree_mode():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    plan = (STATIC / "plan.js").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    # Nút đặt tủ tổng chỉ hiện ở stage panels; kiểu tủ nằm cạnh nút Chạy.
    assert "hidden" in html.split('id="plan-main-panel"')[1][:30]
    for element in ("panel-tree-mode", "tree-mode-box", "run-hint", "panel-run-note"):
        assert f'id="{element}"' in html, element
    # Kiểm tra từng lần bấm bằng dry_run, lưu một lần với expected_version của bản nháp.
    assert "/stages/panels/main-panel" in plan and plan.count("mainPanelRequest(") == 2
    assert "checkPlace(" in plan and "savePlace(" in plan and "if (!ptr.moved && st.place)" in plan
    assert "setStage:" in plan and "mainPanel:" in plan
    assert "runBody(state.stage" in app and "runGate(state.stage, plan.mainPanel())" in app
    # không còn feedback LLM ở stage nào (M07 bỏ hẳn ô feedback, trước chỉ ẩn ở panels)
    assert "feedback-form" not in app and "feedback-form" not in html
    assert "?section=rationale" in app and "mainPanelMoved(draft)" in app
