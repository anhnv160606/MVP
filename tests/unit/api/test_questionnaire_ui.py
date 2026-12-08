"""Logic thuần phiếu khảo sát trong ``api/static/questionnaire.js`` (chạy bằng node, không DOM)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[3] / "api" / "static" / "questionnaire.js"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const q = await import(pathToFileURL(process.argv[2]).href);
const choice = (id, scope, values, extra = {}) => ({ question_id: id, scope, text: id, answer_type: "choice",
  options: values, choices: values.map((v) => ({ value: v, label: v.toUpperCase() })), required: false, show_if: null, ...extra });
const template = {
  questions: [
    choice("supply.phases", "building", ["1", "3"], { required: true }),
    { question_id: "P.ac", scope: "room", text: "Số điều hòa", answer_type: "integer", options: [], choices: [],
      min_value: 0, max_value: 6, column: "Điều hòa", show_if: null },
    choice("P.cap", "room", ["9000", "12000"], { column: "Điều hòa", show_if: { question_id: "P.ac", any_of: [], greater_than: 0 } }),
    { question_id: "P.dev", scope: "room", text: "Thiết bị khác", answer_type: "count_by_option", options: ["tu_lanh", "den_suoi"],
      choices: [{ value: "tu_lanh", label: "Tủ lạnh", item_no: "4.1" }, { value: "den_suoi", label: "Đèn sưởi", item_no: "4.3" }],
      column: "Thiết bị", show_if: null },
    choice("KS.bep", "building", ["bep_tu", "bep_gas"]),
  ],
  sections: [{ title: "I", items: [
    { item_no: "1.1", question_ids: ["supply.phases"], room_question_ids: [], room_options: [] },
    { item_no: "2.1", question_ids: [], room_question_ids: ["P.ac"], room_options: [] },
    { item_no: "4.1", question_ids: ["KS.bep"], room_question_ids: [], room_options: ["P.dev:tu_lanh"] },
    { item_no: "4.3", question_ids: [], room_question_ids: [], room_options: ["P.dev:den_suoi"] },
  ] }],
  rooms: [{ space_id: "R1", storey_name: "T1", name: "PK", long_name: null, area_m2: 18 },
          { space_id: "R2", storey_name: "T1", name: "WC", long_name: null, area_m2: 3 }],
  room_question_ids: ["P.ac", "P.cap", "P.dev"],
  statuses: ["Đã chốt", "Chưa rõ", "Không áp dụng"],
  prefill: [
    { question_id: "KS.bep", scope_id: null, value: "bep_gas", source: "ifc", option_sources: {}, evidence: [], notes: ["Thấy bếp gas"] },
    { question_id: "P.dev", scope_id: "R1", value: { tu_lanh: 1 }, source: "ifc", option_sources: { tu_lanh: "ifc" }, evidence: [], notes: [] },
    { question_id: "P.dev", scope_id: "R2", value: { den_suoi: 1 }, source: "inferred", option_sources: { den_suoi: "inferred" }, evidence: [], notes: [] },
    { question_id: "P.ac", scope_id: "R1", value: 2, source: "inferred", option_sources: {}, evidence: [], notes: [] },
  ],
};
const item = (no) => template.sections[0].items.find((i) => i.item_no === no);
const out = {};
let s = q.createState(template);
out.badges = { bep: q.badgeOf(s.answers.get(q.keyOf("KS.bep", null))), ac: q.badgeOf(s.answers.get(q.keyOf("P.ac", "R1"))),
  suoi: q.badgeOf(s.answers.get(q.keyOf("P.dev", "R2")), "den_suoi") };
out.capHiddenR2 = !q.isVisible(template, s, template.questions[2], "R2");
out.capShownR1 = q.isVisible(template, s, template.questions[2], "R1");
out.before = Object.fromEntries(["1.1", "2.1", "4.1", "4.3"].map((n) => [n, q.itemStatus(template, s, item(n))]));
q.setAnswer(s, "supply.phases", null, "1");
q.confirmAnswer(s, "P.ac", "R1");
q.setAnswer(s, "P.ac", "R2", 0);
q.confirmAnswer(s, "P.dev", "R2");
out.after = Object.fromEntries(["1.1", "2.1", "4.1", "4.3"].map((n) => [n, q.itemStatus(template, s, item(n))]));
out.badgeAfterEdit = q.badgeOf(s.answers.get(q.keyOf("supply.phases", null)));
s.status.set("4.3", "Không áp dụng");
out.progress = q.progress(template, s);
q.setAnswer(s, "P.cap", "R2", "9000");  // câu ẩn (R2 có 0 điều hòa) → không gửi
q.setAnswer(s, "P.dev", "R1", { tu_lanh: 0 });
out.answers = q.buildAnswers(template, s);
out.columns = q.roomColumns(template).map((c) => [c.label, c.questions.map((x) => x.question_id)]);
const resumed = q.createState(template, { answers: [{ question_id: "KS.bep", scope_id: null, value: "bep_tu" }], item_status: { "4.1": "Đã chốt" }, notes: { "4.1": "n" } });
out.resumed = [resumed.answers.get(q.keyOf("KS.bep", null)).value, q.badgeOf(resumed.answers.get(q.keyOf("KS.bep", null))), resumed.status.get("4.1"), resumed.notes.get("4.1")];
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static/questionnaire.js")
    runner = tmp_path_factory.mktemp("qui") / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(runner), str(MODULE)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(done.stdout)


def test_prefill_badges_by_source(result):
    assert result["badges"] == {"bep": "ifc", "ac": "inferred", "suoi": "inferred"}
    assert result["badgeAfterEdit"] is None


def test_show_if_per_room(result):
    assert result["capHiddenR2"] and result["capShownR1"]


def test_item_status_needs_confirmed_answers(result):
    # Gợi ý chưa xác nhận không làm mục "Đã chốt"; mục chỉ có lựa chọn bảng kê cần thiết bị đã xác nhận.
    assert result["before"] == {
        "1.1": "Chưa rõ",
        "2.1": "Chưa rõ",
        "4.1": "Đã chốt",
        "4.3": "Chưa rõ",
    }
    assert result["after"] == {
        "1.1": "Đã chốt",
        "2.1": "Đã chốt",
        "4.1": "Đã chốt",
        "4.3": "Đã chốt",
    }


def test_progress_counts_manual_status(result):
    assert result["progress"] == {"total": 4, "done": 3, "unknown": 0, "not_applicable": 1}


def test_build_answers_skips_hidden_and_empty_and_adds_status(result):
    answers = {(a["question_id"], a["scope_id"]): a["value"] for a in result["answers"]}
    assert answers[("supply.phases", None)] == "1"
    assert answers[("P.ac", "R1")] == 2 and answers[("P.ac", "R2")] == 0
    assert ("P.cap", "R2") not in answers  # đang ẩn
    assert ("P.dev", "R1") not in answers  # mọi số lượng = 0
    assert answers[("P.dev", "R2")] == {"den_suoi": 1}
    assert answers[("status.4.3", None)] == "Không áp dụng"
    assert answers[("status.1.1", None)] == "Đã chốt"


def test_room_columns_group_questions(result):
    assert result["columns"] == [["Điều hòa", ["P.ac", "P.cap"]], ["Thiết bị", ["P.dev"]]]


def test_resume_from_submitted_survey(result):
    assert result["resumed"] == ["bep_tu", None, "Đã chốt", "n"]
