"""M43 — logic thẻ đề xuất (``api/static/ui.js``): số trước/sau, câu báo sau quyết định, điều kiện."""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from tests.unit.api.test_flow_ui import NODE, STATIC

RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
const metric = (key, before, after, entity_id = null) => ({ key, before, after, entity_id, label: entity_id ? "C1" : "Cả hệ thống" });
const proposal = (extra) => ({ proposal_id: "p1", summary: "Dời ổ cắm 1", explanation: "<b>vì</b>",
  problem: { severity: "warning", message: "Tuyến C1 đi vòng" }, markers: [{}],
  dry_run: { resolved_issues: [{}], new_issues: [{ message: "Gần cửa" }], changes: [{ cause: "direct" }, { cause: "dependency" }],
    metrics: [metric("cable_length_m", 608.976, 605.826), metric("voltage_drop_pct", 4.989, 4.9891),
      metric("cable_length_m", 79.8, 99.9, "c1"), metric("voltage_drop_pct", null, 2.966, "c2"),
      metric("error_count", 1, 0), metric("la", 1, 2)] }, ...extra });
const view = (status, needs = null, panels = 3) => ({
  stages: [{ stage: "devices", status: "in_review", draft_version: 1 }, { stage: "panels", status, draft_version: panels }],
  bundle: { stages: [{ stage: "devices", needs_update: null }, { stage: "panels", needs_update: needs }] } });
const decided = (asked, result, message) => ui.decisionNotice(asked, { result, reasons: message ? [{ message }] : [] });
console.log(JSON.stringify({
  card: ui.proposalView(proposal(), 1),
  split: ui.proposalView(proposal({ markers: [], explanation: null }), 0),
  applied: decided("accept", "applied"), kept: decided("keep", "kept"), stale: decided("accept", "changed"),
  other: decided("alternative", "changed"), outdated: decided("accept", "outdated", "Trường đã khóa"),
  nowhere: decided("alternative", "not_possible", "Hãy bấm sát tường"),
  gates: [view("in_review"), view("running"), view("stale", { changed_stage: "devices" }), view("in_review", null, null), null]
    .map(ui.proposalGate),
  set: ui.changeSetView({ change_set_id: "s", actor: "agent", basis: "proposal", undone: false, undo_of: null, changes: [],
    versions: { devices: { before: 1, after: 2 } }, created_at: null }),
}));
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static/ui.js")
    script = tmp_path_factory.mktemp("ui") / "run.mjs"
    script.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        [NODE, str(script), str(STATIC / "ui.js")], capture_output=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_card_shows_only_numbers_that_change_and_says_which_way(out):
    card = out["card"]
    assert (card["number"], card["move"], card["resolved"]) == (2, True, 1)
    assert [(m["label"], m["before"], m["after"], m["trend"]) for m in card["metrics"]] == [
        ("Chiều dài dây · cả hệ thống", "609 m", "605,8 m", "better"),
        ("Chiều dài dây · C1", "79,8 m", "99,9 m", "worse"),
        ("Sụt áp · C1", "chưa có", "2,97 %", ""),
        ("Số lỗi · cả hệ thống", "1", "0", "better"),
    ]
    assert card["warnings"] == ["Gần cửa"] and card["others"].endswith("1 phần tử khác")
    assert card["explanation"] == "<b>vì</b>"
    assert out["split"]["move"] is False and out["split"]["explanation"] == ""


def test_every_decision_says_whether_anything_changed(out):
    assert "Đã áp dụng" in out["applied"]["text"] and out["kept"]["tone"] == "ok"
    assert "Chưa áp dụng" in out["stale"]["text"] and out["stale"]["tone"] == "warn"
    assert "vị trí bạn chọn" in out["other"]["text"]
    assert "Trường đã khóa" in out["outdated"]["text"] and "Chưa đổi gì" in out["outdated"]["text"]
    assert out["nowhere"] == {"tone": "warn", "text": "Hãy bấm sát tường"}


def test_finding_and_accepting_need_a_consistent_idle_design(out):
    ready, running, stale, no_panels, empty = out["gates"]
    assert ready == ""
    assert "đang chạy" in running and "Cập nhật" in stale
    assert no_panels == empty and "tủ" in empty


def test_applied_proposal_is_named_in_the_change_list(out):
    assert out["set"]["title"] == "Áp dụng đề xuất · Thiết bị" and out["set"]["undo"]


def test_cards_never_insert_model_text_as_html():
    source = (STATIC / "proposals.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|insertAdjacentHTML|outerHTML|document\.write", source)
