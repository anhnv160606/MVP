"""M46 — logic chat và thẻ bảng hỏi (``api/static/ui.js``, ``questionnaire.js``)."""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from tests.unit.api.test_flow_ui import NODE, STATIC

RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2] + "/ui.js").href);
const q = await import(pathToFileURL(process.argv[2] + "/questionnaire.js").href);
const tool = (name, ok, text = "") => ({ at: "2026-12-26T09:00:02Z", role: "tool", name, ok, text });
const items = [{ at: "2026-12-26T09:00:00Z", role: "engineer", text: "dời <b>ổ</b>" }, tool("placement_get_draft", true, "12 mục"),
  tool("placement_modify_draft", false, "khóa"), { at: "2026-12-26T09:00:09+00:00", role: "assistant", text: "xong" }];
const talk = (extra = {}) => ({ configured: true, conversation: { status: "idle", used_tokens: 38200, token_limit: 200000, last_outcome: null, ...extra } });
const controls = (data, running = false, text = "a") => ui.chatControls({ projectId: "p", data, running, text });
const ended = (status, token_limit = 200000) => ({ last_outcome: { status, token_limit } });
const choice = (id, scope, extra = {}) => ({ question_id: id, scope, text: id, answer_type: "choice", choices: [{ value: "a", label: "A" }], required: false, show_if: null, ...extra });
const template = { questions: [choice("H", "header"), choice("B", "building", { required: true }), choice("R", "room"),
    choice("R2", "room", { show_if: { question_id: "R", any_of: ["a"], greater_than: null } })],
  header_question_ids: ["H"], room_question_ids: ["R", "R2"], prefill: [{ question_id: "H", scope_id: null, value: "a", source: "inferred" }],
  sections: [{ title: "I", items: [{ item_no: "1.1", title: "Nguồn", question: "Mấy pha?", question_ids: ["B"], room_question_ids: [], room_options: [] },
    { item_no: "1.2", title: "Theo phòng", question_ids: [], room_question_ids: ["R"], room_options: [] }] }],
  rooms: [{ space_id: "s1", storey_name: "T1", name: "PK", long_name: null }] };
const pages = q.cardPages(template);
const state = q.createState(template);
const pending = () => pages.map((p) => q.pagePending(template, state, p));
const card = { titles: pages.map((p) => p.title), start: pending(), required: pages.map((p) => q.pagePending(template, state, p, true)) };
q.confirmAnswer(state, "H", null); q.setAnswer(state, "B", null, "a"); q.setAnswer(state, "R", "s1", "a");
card.after = pending(); card.next = q.nextPending(template, state, pages, 2);
q.setAnswer(state, "R2", "s1", "a"); card.done = q.nextPending(template, state, pages, 0);
q.setAnswer(state, "H", null, null); state.notes.set("1.1", "ghi chú"); state.status.set("1.2", "Chưa rõ");
const draft = { version: 2, answers: [{ question_id: "B", scope_id: null, value: "a", source: "agent" }, { question_id: "R", scope_id: "s1", value: "a", source: "engineer" }] };
const again = q.carryOver(state, q.createState(template, null, draft));
console.log(JSON.stringify({
  entries: ui.chatEntries(items),
  order: ui.mergeTimeline(ui.chatEntries(items), [{ at: "2026-12-26T16:00:05+07:00", id: "set" }]).map((e) => e.role || e.id),
  review: ui.chatEntries([{ role: "review", at: "2026-12-26T09:00:00Z", review: { stage: "routing", version: 4, items: [{ item_id: "routes", title: "Đủ tuyến", result: "passed", note: "" }, { item_id: "riser", title: "Trục", result: "needs_engineer", issues: ["Trục chưa khóa", { message: "Tuyến C4 vòng", code: "ROUTE_DETOUR", entity_id: "c4" }] }] } }])[0],
  tokens: ui.tokenText(talk().conversation), warn: ui.tokenText({ used_tokens: 160000, token_limit: 200000 }).warn, none: ui.tokenText(null).text,
  ready: controls(talk()), busy: controls(talk(), true), blank: controls(talk(), false, "  "), setup: controls({ configured: false, conversation: null }),
  resume: ["interrupted", "error", "limit", "done", "cancelled", "needs_engineer"].map((s) => controls(talk(ended(s))).resume),
  dead: controls(talk({ status: "interrupted" })).resume,
  budget: controls(talk(ended("budget"))), raised: controls(talk({ ...ended("budget"), token_limit: 300000 })),
  tool: [ui.toolText("stage_start", "routing"), ui.toolText("la")],
  card,
  again: { B: again.answers.get("B|").source, R: again.answers.get("R|s1").source, H: again.answers.get("H|").value, note: again.notes.get("1.1"), status: again.status.get("1.2") },
}));
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static")
    script = tmp_path_factory.mktemp("ui") / "run.mjs"
    script.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        [NODE, str(script), str(STATIC)], capture_output=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_tool_calls_are_grouped_and_changes_sit_between_messages(out):
    engineer, tools, assistant = out["entries"]
    assert (engineer["role"], engineer["text"]) == ("engineer", "dời <b>ổ</b>")
    assert tools["title"] == "Đã làm 2 bước, 1 bước không được"
    assert [r["label"] for r in tools["rows"]] == ["Đọc bản nháp thiết bị", "Sửa thiết bị"]
    assert assistant["text"] == "xong"
    assert out["order"] == ["engineer", "tools", "set", "assistant"]
    assert out["tool"] == ["Chạy engine · Đi tuyến", "la"]


def test_token_counter_warns_at_80_percent(out):
    assert out["tokens"]["text"] == "38k / 200k" and not out["tokens"]["warn"]
    assert out["warn"] and out["none"] == ""


def test_buttons_follow_the_turn(out):
    assert not out["ready"]["sendDisabled"] and out["ready"]["canRestart"]
    assert out["busy"]["sendDisabled"] and not out["busy"]["canRestart"]
    assert out["blank"]["sendDisabled"]
    assert out["setup"]["inputDisabled"] and out["setup"]["sendDisabled"]
    assert out["resume"] == [True, True, True, False, False, False]
    assert out["dead"]
    assert out["budget"]["raiseTo"] == 300_000 and not out["budget"]["resume"]
    assert out["raised"]["raiseTo"] == 0 and out["raised"]["resume"]


def test_card_pages_skip_items_answered_per_room_and_find_the_next_gap(out):
    card = out["card"]
    assert card["titles"] == ["Thông tin chung", "1.1 Nguồn", "T1 · PK"]
    assert card["start"] == [1, 1, 1]  # gợi ý chưa xác nhận vẫn là chưa trả lời; R2 đang ẩn
    assert card["required"] == [0, 1, 0]
    assert card["after"] == [0, 0, 1] and card["next"] == 2  # trả lời R làm hiện R2
    assert card["done"] == -1


def test_reload_keeps_what_the_draft_does_not_store(out):
    assert out["again"] == {
        "B": "agent",
        "R": "user",
        "H": None,
        "note": "ghi chú",
        "status": "Chưa rõ",
    }


EVENTS_RUNNER = """
import { pathToFileURL } from "node:url";
const load = (name) => import(pathToFileURL(process.argv[2] + "/" + name).href);
const { recomputeText } = await load("ui.js");
const { createChat } = await load("chat.js");
const node = (tag = "", props = {}, ...kids) => ({ tag, className: "", value: "", ...props, kids,
  append(...more) { this.kids.push(...more); }, replaceChildren(...all) { this.kids = all; },
  addEventListener() {}, scrollIntoView() {}, focus() {}, getBoundingClientRect: () => ({ bottom: 0 }) });
const nodes = {};
const $ = (id) => (nodes[id] ||= node(id));
let stored = [{ at: "2026-12-27T09:00:00Z", role: "engineer", text: "đổi dây" }];
const api = async () => ({ configured: true, items: stored, conversation: { status: stored.length > 1 ? "idle" : "running", used_tokens: 1, token_limit: 9, last_outcome: null } });
const chat = createChat({ $, el: node, api, getState: () => ({ projectId: "p" }), changeEntries: () => [], onTurnEnd() {} });
const shown = () => $("chat-list").kids.map((li) => [li.className, li.kids.at(-1).textContent]);
const send = (type, payload) => chat.onEvent({ run_id: "r", type, payload });
await chat.load();
const new_errors = "chọn cáp, CB có 2 lỗi mới";
send("recomputed", { result: "updated", new_errors: new_errors + "<b>", reviewing: true });
const during = shown();
send("recomputed", { result: "current", new_errors: null, reviewing: false });
const quiet = shown().length;
stored = [...stored, { at: "2026-12-27T09:00:09Z", role: "assistant", text: "Có 2 lỗi." }];
send("turn_ended", {});
await new Promise((done) => setTimeout(done, 20));
console.log(JSON.stringify({ during, quiet, after: shown(), text: [
  { result: "updated", new_errors: null, reviewing: false }, { result: "updated", new_errors, reviewing: false },
  { result: "failed", new_errors: null, reviewing: true }, { result: "partial", new_errors: null, reviewing: false },
].map(recomputeText) }));
"""


def test_update_result_is_shown_while_the_turn_runs(tmp_path):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static")
    script = tmp_path / "events.mjs"
    script.write_text(EVENTS_RUNNER, encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        [NODE, str(script), str(STATIC)], capture_output=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    asked = ["chat-engineer", "đổi dây"]
    line = "Sau khi cập nhật: chọn cáp, CB có 2 lỗi mới<b>. Trợ lý đang xem lại."
    assert out["during"] == [asked, ["chat-event", line]]  # chữ thường, không thành thẻ HTML
    assert out["quiet"] == 2  # không có gì để cập nhật thì không thêm dòng
    assert out["after"] == [asked, ["chat-assistant", "Có 2 lỗi."]]  # dòng tạm hết theo lượt
    assert out["text"] == [
        "Đã cập nhật các giai đoạn sau.",
        "Đã cập nhật các giai đoạn sau.",  # câu báo lỗi nằm trong hội thoại
        "Chưa cập nhật được các giai đoạn sau. Trợ lý đang xem lại.",
        "Chưa cập nhật được các giai đoạn sau.",
    ]


def test_model_text_is_never_inserted_as_html():
    for name in ("chat.js", "survey.js", "questionnaire.js", "flow.js"):
        source = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"innerHTML|insertAdjacentHTML|outerHTML|document\.write", source), (
            name
        )


def test_review_card_puts_what_needs_the_engineer_first(out):
    card = out["review"]
    assert card["title"] == "Đã rà Đi tuyến v4: 2 mục, 1 mục cần bạn xem" and card["open"]
    assert [r["label"] for r in card["rows"]] == ["Cần bạn xem", "Đạt"]
    assert card["rows"][0]["note"] == "Trục chưa khóa; Tuyến C4 vòng"  # cả dạng cũ lẫn mới


# --- M58: token và đồng hồ của lượt -----------------------------------------------------------------

METER_RUNNER = """
import { pathToFileURL } from "node:url";
const load = (name) => import(pathToFileURL(process.argv[2] + "/" + name).href);
const ui = await load("ui.js");
const { createChat } = await load("chat.js");
let now = 1_000_000, timers = new Map(), ids = 0;
Date.now = () => now;
globalThis.setInterval = (fn) => (timers.set(++ids, fn), ids);
globalThis.clearInterval = (id) => timers.delete(id);
const pass = (seconds) => { for (let i = 0; i < seconds; i += 1) { now += 1000; [...timers.values()].forEach((fn) => fn()); } };
const writes = {};
const node = (tag = "", props = {}, ...kids) => ({ tag, className: "", value: "", ...props, kids,
  append(...more) { this.kids.push(...more); }, replaceChildren(...all) { this.kids = all; writes[tag] = (writes[tag] || 0) + 1; },
  addEventListener(kind, fn) { this[kind] = fn; }, scrollIntoView() {}, focus() {}, getBoundingClientRect: () => ({ bottom: 0 }) });
const nodes = {};
const $ = (id) => (nodes[id] ||= node(id));
const ended = { status: "done", turn_tokens: 38200, tokens_estimated: false, duration_s: 42.4 };
let server = { configured: true, items: [], turn_elapsed_s: 18, conversation: { status: "running", used_tokens: 1, token_limit: 9, last_outcome: null } };
let project = "p";
const chat = createChat({ $, el: node, api: async () => server, getState: () => ({ projectId: project }), changeEntries: () => [], onTurnEnd() {} });
const send = (type, payload = {}) => chat.onEvent({ run_id: "r", type, payload });
const line = () => [$("chat-doing").textContent, $("chat-meter").textContent];
const out = {};
await chat.load();
out.reloaded = line();                    // tải lại giữa lượt: chưa biết token
send("model_start", { input_tokens: 12000, turn_used: 0, estimated: false });
const shown = [];
const number = () => { const m = /~?([\\d.]+)(k?) token/.exec(line()[1]); shown.push(m ? Number(m[1]) * (m[2] ? 1000 : 1) : 0); };
number(); for (let i = 0; i < 14; i += 1) { pass(1); number(); }
out.asking = line();
const listDraws = writes["chat-list"];
send("text_delta", { text: "a".repeat(1000) }); pass(1); number();
out.answering = line();
send("call_delta", { chars: 2500 }); pass(8); number();
out.calling = line()[0];
out.clockOnly = writes["chat-list"] === listDraws;
send("usage", { used: 11000, limit: 200000, turn_used: 11000, estimated: false, warning: false }); number();
out.lower = line()[1];
out.between = line()[0];
send("tool_start", { call_id: "c", name: "stage_start", stage: "routing" });
const before = line()[1].split(" · ")[1]; pass(5);
out.tool = [line()[0], line()[1].split(" · ")[1] === before]; number();
send("tool_result", { call_id: "c", name: "stage_start", ok: true });
send("model_start", { input_tokens: 12500, turn_used: 11000, estimated: false }); pass(3); number();
out.rereading = line()[0];
send("retrying", { wait_s: 2 }); pass(2); number();
out.retrying = line()[0];
send("model_start", { input_tokens: 12500, turn_used: 11000, estimated: false }); pass(14); number();
send("usage", { used: 24000, limit: 200000, turn_used: 24000, estimated: false, warning: false }); number();
out.exact = line()[1].split(" · ")[1];
out.monotone = shown.every((n, i) => i === 0 || n >= shown[i - 1]);
server = { ...server, turn_elapsed_s: null, conversation: { ...server.conversation, status: "idle", last_outcome: ended } };
send("turn_ended", ended);
out.ended = [line(), $("chat-status").hidden, $("chat-dot").hidden, timers.size];
await new Promise((done) => setTimeout(done, 20));
out.after = line();
server = { ...server, turn_elapsed_s: 3, conversation: { ...server.conversation, status: "running" } };
await chat.load(); out.again = [line(), timers.size];
chat.reset(); out.reset = [timers.size, $("chat-status").hidden === false];
const talk = (status, last_outcome) => ui.lastTurnText({ status, last_outcome });
out.last = [talk("idle", ended), talk("idle", { ...ended, tokens_estimated: true }), talk("idle", { status: "done" }), talk("idle", null),
  talk("interrupted", ended), talk("interrupted", { ...ended, status: "interrupted" }), ui.lastTurnText(null)];
out.time = [0, 59.9, 60, 125].map(ui.durationText);
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def meter(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static")
    script = tmp_path_factory.mktemp("meter") / "run.mjs"
    script.write_text(METER_RUNNER, encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        [NODE, str(script), str(STATIC)], capture_output=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_running_line_counts_time_and_tokens(meter):
    assert meter["reloaded"] == [
        "Đang xử lý…",
        "18s",
    ]  # thời gian do server tính, chưa rõ đang làm gì
    assert meter["asking"] == ["Đang đọc ngữ cảnh…", "32s · ~12.0k token"]
    assert meter["answering"][0] == "Đang trả lời…"
    assert meter["calling"] == "Đang soạn lời gọi tool…"  # kể cả khi trước đó model đã viết chữ
    assert meter["between"] == "Đang xử lý…"  # gọi xong, tool chưa chạy
    assert meter["rereading"] == "Đang đọc ngữ cảnh…"
    assert meter["retrying"] == "Chờ gọi lại model…"
    assert meter["clockOnly"]  # đồng hồ không vẽ lại cả chat


def test_tokens_never_drop_and_stand_still_while_a_tool_runs(meter):
    assert meter["monotone"]
    assert meter["lower"].endswith("~13.4k token")  # số thật 11k thấp hơn: đứng yên chờ
    assert meter["tool"] == ["Chạy engine · Đi tuyến…", True]
    assert meter["exact"] == "24.0k token"  # đúng số của API thì hết dấu ~


def test_last_turn_keeps_its_total_and_the_clock_is_cleaned_up(meter):
    assert meter["ended"] == [["", "42s · 38.2k token"], False, True, 0]
    assert meter["after"] == ["", "42s · 38.2k token"]
    assert meter["again"][1] == 1 and meter["reset"][0] == 0
    # lượt lưu trước M58, hội thoại trống, hay server chết giữa lượt sau: không hiện số sai
    assert meter["last"] == [
        "42s · 38.2k token", "42s · ~38.2k token", "", "", "", "42s · 38.2k token", "",
    ]  # fmt: skip
    assert meter["time"] == ["0s", "59s", "1m 00s", "2m 05s"]


def test_the_clock_is_not_read_out_every_second():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert re.search(r'id="chat-doing" role="status"', page)
    assert re.search(r'id="chat-meter" aria-live="off"', page)
    styles = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion: reduce" in styles
