"""M63 — nút trả lời trong chat đến từ câu hỏi của model, không từ giai đoạn đang mở (node, không DOM)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[3] / "api" / "static"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const { createChat } = await import(pathToFileURL(process.argv[2] + "/chat.js").href);
const node = (tag = "", props = {}, ...kids) => ({ tag, className: "", value: "", ...props, kids, on: {},
  append(...more) { this.kids.push(...more); }, replaceChildren(...all) { this.kids = all; },
  addEventListener(type, fn) { this.on[type] = fn; },
  scrollIntoView() {}, focus() {}, getBoundingClientRect: () => ({ bottom: 0 }) });
const nodes = {}; const $ = (id) => (nodes[id] ||= node(id));
const state = { projectId: "p", stage: "devices", view: { stages: [{ stage: "devices", status: "in_review" }, { stage: "panels", status: "in_review" }] }, draft: { version: 3 } };
const question = { conversation_id: "c", seq: 4, question: "Làm tiếp <b>tủ điện</b>?", options: ["Đồng ý, đi tiếp", "Sửa thêm"] };
let status = "idle", current = null; const posts = [];
const api = async (url, options) => {
  if (options) { posts.push([url, options.json]); status = "running"; current = null; return { status }; }
  return { configured: true, items: [], question: current, turn_elapsed_s: 0, conversation: { status, used_tokens: 1, token_limit: 9, last_outcome: null } };
};
const chat = createChat({ $, el: node, api, getState: () => state, changeEntries: () => [], async onTurnEnd() {} });
const box = $("chat-answers");
const shown = () => (box.hidden ? null : box.kids.map((b) => [b.textContent, b.className]));
const settle = () => new Promise((done) => setTimeout(done, 5));
const out = {};
await chat.load(); out.none = shown();
for (const stage of ["panels", "routing", "devices"]) { state.stage = stage; chat.render(); chat.onView(); }
out.tabs = shown();                      // đổi tab không sinh nút
current = question; await chat.load(); out.asked = shown(); out.label = box.ariaLabel;
const first = box.kids[0];
state.stage = "routing"; chat.render(); chat.onView();
out.same = [shown(), box.kids[0] === first]; // đổi tab không đổi gợi ý, nút không dựng lại
await first.on.click(); out.posts = posts; out.pressed = shown();
status = "idle"; current = question; await chat.load();
status = "running"; await chat.load(); out.running = shown();
status = "idle"; await chat.load(); $("btn-new-chat").on.click(); out.fresh = shown();
await chat.load(); chat.reset(); out.reset = shown();
console.log(JSON.stringify(out)); process.exit(0);
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static")
    script = tmp_path_factory.mktemp("answers") / "run.mjs"
    script.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        [NODE, str(script), str(STATIC)], capture_output=True, encoding="utf-8", timeout=60
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


BUTTONS = [["Đồng ý, đi tiếp", "primary"], ["Sửa thêm", ""]]


def test_switching_stage_never_makes_or_changes_a_button(out):
    assert out["none"] is None and out["tabs"] is None
    assert out["asked"] == BUTTONS and out["same"] == [BUTTONS, True]
    assert out["label"] == "Làm tiếp <b>tủ điện</b>?"


def test_pressing_answers_at_once_and_closes_the_buttons(out):
    sent = {"conversation_id": "c", "seq": 4, "option": 0}
    assert out["posts"] == [["/projects/p/agent/answers", sent]]
    assert out["pressed"] is None and out["running"] is None
    assert out["fresh"] is None and out["reset"] is None


def test_the_old_button_is_gone():
    for name in ("index.html", "app.js", "flow.js", "ui.js", "chat.js", "styles.css"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert "btn-agree" not in text and "agreeState" not in text and "/agree" not in text, name
