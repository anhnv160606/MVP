"""F037 — logic thuần trang dev ``api/static/dev.js`` (chạy bằng node, không DOM)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "api" / "static" / "dev.js"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const d = await import(pathToFileURL(process.argv[2]).href);
const steps = [
  { seq: 0, round: 0, kind: "llm", prompt_tokens: 1000, completion_tokens: 50, cached_tokens: 512,
    duration_ms: 900, content: { text: "", reasoning: "nghĩ", tool_calls: [{ id: "a", name: "x", arguments: {} }] } },
  { seq: 1, round: 0, kind: "tool", name: "placement_validate", status: "error", error_codes: ["PLACEMENT_INVALID"],
    result_chars: 9000, sent_chars: 6000, duration_ms: 30 },
  { seq: 2, round: 0, kind: "tool", name: "ifc_get_spaces", status: "ok", error_codes: [], result_chars: 400, sent_chars: 400, duration_ms: 5 },
  { seq: 3, round: 1, kind: "llm", prompt_tokens: 2400, completion_tokens: 20, content: { text: "Xong" } },
  { seq: 4, round: 1, kind: "tool", name: "placement_validate", status: "ok", error_codes: [], result_chars: 100, sent_chars: null, duration_ms: 10 },
];
const run = { static_chars: { system_prompt: 2000, history: 0, message: 40, tools_total: 3000, tools: { placement_validate: 1800, ifc_get_spaces: 1200 } } };
const out = {
  est: d.estTokens(4001),
  breakdown: d.staticBreakdown(run).map((r) => [r.label, r.chars, r.est_tokens, r.share_pct]),
  rounds: d.roundRows(steps).map((r) => [r.round, r.prompt_tokens, r.tools.length, r.result_chars, r.sent_chars, r.reasoning, r.text]),
  tools: d.toolTotals(steps).map((t) => [t.name, t.calls, t.errors, t.sent_chars, t.codes]),
  payload: d.policyPayload(
    [
      { tool_name: "b_tool", enabled: true, max_calls: "" },
      { tool_name: "a_tool", enabled: false, max_calls: "" },
      { tool_name: "c_tool", enabled: true, max_calls: "3" },
    ],
    { max_rounds: "12", max_total_tokens: "abc" },
  ),
  rows: d.policyRows({ available_tools: ["t1", "t2"], policy: { tools: [{ tool_name: "t2", enabled: false, max_calls: 2 }] } }),
};
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static/dev.js")
    runner = tmp_path_factory.mktemp("devui") / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(runner), str(MODULE)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(done.stdout)


def test_static_breakdown_sorted_with_share(result):
    assert result["est"] == 1000
    assert result["breakdown"][0] == ["Prompt hệ thống", 2000, 500, 39.7]  # 2000 / 5040
    assert [row[0] for row in result["breakdown"]][:3] == [
        "Prompt hệ thống",
        "tool: placement_validate",
        "tool: ifc_get_spaces",
    ]


def test_round_rows_group_llm_and_tools(result):
    assert result["rounds"] == [
        [0, 1000, 2, 9400, 6400, "nghĩ", ""],
        [1, 2400, 1, 100, 100, "", "Xong"],
    ]


def test_tool_totals_by_sent_chars(result):
    assert result["tools"] == [
        ["placement_validate", 2, 1, 6100, ["PLACEMENT_INVALID"]],
        ["ifc_get_spaces", 1, 0, 400, []],
    ]


def test_policy_payload_only_non_default_tools(result):
    assert result["payload"] == {
        "tools": [
            {"tool_name": "a_tool", "enabled": False, "max_calls": None},
            {"tool_name": "c_tool", "enabled": True, "max_calls": 3},
        ],
        "budget": {"max_rounds": 12, "max_total_tokens": None},
    }
    assert result["rows"] == [
        {"tool_name": "t1", "enabled": True, "max_calls": None},
        {"tool_name": "t2", "enabled": False, "max_calls": 2},
    ]


def test_dev_page_served_and_linked():
    html = (ROOT / "api" / "static" / "dev.html").read_text(encoding="utf-8")
    assert 'src="/static/dev.js"' in html and 'href="/static/dev.css"' in html
    index = (ROOT / "api" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'href="/dev"' in index
