"""M39 — logic của thanh giai đoạn, đi tiếp, danh sách thay đổi và duyệt cuối (``api/static/ui.js``)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[3] / "api" / "static"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
const STAGES = ["devices", "panels", "routing", "sizing"];
const view = (needs, status = {}) => ({
  stages: STAGES.map((stage) => ({ stage, status: status[stage] || "in_review" })),
  bundle: { blockers: [], stages: STAGES.map((stage, i) => ({ stage, version: i + 1, errors: 0, warnings: i,
    needs_update: needs.includes(stage) ? { changed_stage: "devices" } : null })) },
});
const draft = (...severities) => ({ version: 3, validation: { issues: severities.map((severity) => ({ severity })) } });
const change = (extra) => ({ stage: "routing", entity_type: "route", entity_id: "r", label: "Tuyến C1",
  kind: "modified", cause: "dependency", reason: "vì devices đổi", fields: [], ...extra });
const set = (extra) => ({ change_set_id: "s1", actor: "engineer", basis: "own_initiative", undone: false, undo_of: null,
  versions: { devices: { before: 1, after: 2 } }, changes: [], created_at: "2026-12-26T09:05:00Z", ...extra });
console.log(JSON.stringify({
  update_none: ui.updateState(view([])),
  update_empty: ui.updateState(null),
  update_all: ui.updateState(view(["panels", "routing"])),
  update_devices: ui.updateState(view(["devices", "panels"])),
  update_busy: ui.updateState(view(["routing"], { panels: "running" })),
  agree: ui.agreeState(view([]), "devices", draft()),
  agree_errors: ui.agreeState(view([]), "routing", draft("error", "warning", "error")),
  agree_running: ui.agreeState(view([], { panels: "running" }), "panels", draft()),
  agree_no_draft: ui.agreeState(view([]), "panels", null),
  agree_last: ["sizing", "questionnaire", "export"].map((s) => ui.agreeState(view([]), s, draft()).hidden),
  labels: [["questionnaire", "approved"], ["export", "approved"], ["devices", "approved"], ["export", "stale"]]
    .map(([stage, status]) => ui.statusLabel(stage, status)),
  rows: ui.finalizeRows(view([])),
  texts: [
    { path: "position_m", before: { x: 1, y: 1, z: 0 }, after: { x: 1.3, y: 1.4, z: 0 } },
    { path: "length_total_m", before: 64.642, after: 54.4641 },
    { path: "cable", before: "Cu/PVC 1×1.5 mm²", after: "Cu/PVC 1×2.5 mm²" },
    { path: "cable", before: null, after: "Cu/PVC 1×2.5 mm²" },
    { path: "ib_a", before: 10, after: 12.5 },
    { path: "path", before: [[0, 0, 0]], after: [[1, 0, 0]] },
    { path: "host_id", before: "a", after: "b" },
    { path: "trường_lạ", before: "a", after: "b" },
  ].map(ui.changeText),
  mine: ui.changeSetView(set({ changes: [change({ fields: [{ path: "name", before: "A", after: "B" }] })] })),
  agent: ui.changeSetView(set({ actor: "agent", basis: "own_initiative" })),
  asked: ui.changeSetView(set({ actor: "agent", basis: "engineer_request",
    request_quote: "dời ổ cắm <b>này</b>" })),
  recomputed: ui.changeSetView(set({ actor: "system", basis: "recompute",
    versions: { sizing: { before: 1, after: 2 }, panels: { before: 1, after: 2 } },
    changes: [change({ kind: "kept_locked" }), change({ kind: "added" })] })),
  undone: ui.changeSetView(set({ undone: true })),
  undo: ui.changeSetView(set({ undo_of: "s0" })),
  first: ui.changeSetView(set({ versions: { panels: { before: null, after: 1 } } })),
}));
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static/ui.js")
    runner = tmp_path_factory.mktemp("flow") / "runner.mjs"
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


def test_update_button_shows_only_when_something_is_out_of_date(out):
    assert out["update_none"]["hidden"] and out["update_empty"]["hidden"]
    every = out["update_all"]
    assert (every["hidden"], every["disabled"], every["target"]) == (False, False, "all")
    assert "2 giai đoạn" in every["text"] and "Tủ & mạch, Đi tuyến" in every["title"]
    # Bảng hỏi hoặc mặt bằng đổi: thiết bị phải chạy lại trước, /recompute từ chối.
    assert out["update_devices"]["target"] == "devices"
    assert out["update_busy"]["disabled"] and "đang chạy" in out["update_busy"]["title"]


def test_agree_names_the_next_stage_and_is_not_blocked_by_errors(out):
    assert not out["agree"]["disabled"] and out["agree"]["text"].endswith("→ Tủ & mạch")
    assert not out["agree_errors"]["disabled"] and "còn 2 lỗi" in out["agree_errors"]["hint"]
    assert out["agree_running"]["disabled"] and out["agree_no_draft"]["disabled"]
    assert out["agree_last"] == [True, True, True]


def test_only_design_stages_say_finally_approved(out):
    assert out["labels"] == ["Đã nộp", "Đã xuất", "Đã duyệt cuối", "Cần cập nhật"]


def test_finalize_dialog_lists_the_four_versions(out):
    assert [(r["label"], r["version"], r["warnings"]) for r in out["rows"]] == [
        ("Thiết bị", "v1", 0),
        ("Tủ & mạch", "v2", 1),
        ("Đi tuyến", "v3", 2),
        ("Tiết diện", "v4", 3),
    ]


def test_change_values_are_readable(out):
    assert out["texts"] == [
        "vị trí: dời 0,5 m",
        "chiều dài: 64,642 m → 54,464 m",
        "cáp: Cu/PVC 1×1.5 mm² → Cu/PVC 1×2.5 mm²",
        "cáp: trống → Cu/PVC 1×2.5 mm²",
        "dòng tính toán: 10 A → 12,5 A",
        "đổi đường đi",
        "đổi tường gắn",
        "trường_lạ: a → b",
    ]


def test_change_sets_say_who_and_offer_undo_only_when_possible(out):
    mine = out["mine"]
    assert mine["title"] == "Bạn sửa Thiết bị" and mine["undo"]
    assert mine["lines"][0]["text"] == "tên: A → B"
    assert mine["lines"][0]["reason"] == "vì devices đổi"
    assert out["agent"]["title"] == "AI sửa Thiết bị" and out["agent"]["empty"]
    assert out["agent"]["quote"] == ""
    assert out["asked"]["title"] == "AI sửa Thiết bị theo yêu cầu"  # M40
    assert out["asked"]["quote"] == "“dời ổ cắm <b>này</b>”"
    recomputed = out["recomputed"]
    assert recomputed["title"] == "Tính lại Tủ & mạch, Tiết diện" and not recomputed["undo"]
    assert [line["kept"] for line in recomputed["lines"]] == [True, False]
    assert recomputed["lines"][0]["text"] == "giữ nguyên vì đã khóa"
    assert out["undone"]["undone"] and not out["undone"]["undo"]
    assert out["undo"]["title"].startswith("Hoàn tác") and out["undo"]["undo"]
    assert not out["first"]["undo"]  # bản nháp đầu tiên không có bản trước để trở về


def test_flow_never_inserts_model_text_as_html():
    source = (STATIC / "flow.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML", source)
