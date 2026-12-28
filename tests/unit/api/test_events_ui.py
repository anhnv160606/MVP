"""M62 — kênh sự kiện tự nối lại và chat đọc lại lượt đã xong trong lúc đứt (chạy bằng node, không DOM)."""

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
const load = (name) => import(pathToFileURL(process.argv[2] + "/" + name).href);
const { createEventStream, RETRY_MS, PING_MS, SILENT_MS } = await load("events.js");
const { createChat } = await load("chat.js");
const wait = globalThis.setTimeout;
const settle = () => new Promise((done) => wait(done, 5));
let now = 0, ids = 0; const timers = new Map();
Date.now = () => now;
globalThis.setTimeout = (fn, ms) => (timers.set(++ids, { fn, at: now + ms }), ids);
globalThis.setInterval = (fn, ms) => (timers.set(++ids, { fn, at: now + ms, every: ms }), ids);
globalThis.clearTimeout = globalThis.clearInterval = (id) => timers.delete(id);
const pass = async (ms) => {
  for (const end = now + ms; now < end; ) {
    now += 500;
    for (const [id, t] of [...timers]) if (timers.has(id) && t.at <= now) { if (t.every) t.at += t.every; else timers.delete(id); t.fn(); }
  }
  await settle();
};
const out = {};

// --- kênh sự kiện
const sockets = [], got = [], status = []; let resumed = 0, broken = false;
const stream = createEventStream({
  connect: () => { const s = { readyState: 0, sent: [], closed: false, send(t) { this.sent.push(t); }, close() { this.closed = true; } }; sockets.push(s); return s; },
  onEvent: (e) => got.push(e.type), onStatus: (on) => status.push(on),
  onResume: async () => { resumed += 1; if (broken) throw new Error("x"); },
});
const last = () => sockets.at(-1);
const up = async () => { last().readyState = 1; last().onopen(); await settle(); };
stream.start(); await up();
out.first = [sockets.length, resumed];                      // lần mở đầu không phải nối lại
last().onmessage({ data: '{"type":"pong"}' }); last().onmessage({ data: '{"type":"agent"}' });
out.got = [...got];
last().onclose(); await pass(500); out.waits = sockets.length;
await pass(RETRY_MS[0]); await up();
out.back = [sockets.length, resumed, status.join()];
last().onclose(); stream.wake(); out.wake = sockets.length;  // có mạng lại: không chờ
broken = true; await up(); out.failed = [resumed, last().closed];
broken = false; await pass(RETRY_MS.at(-1)); await up(); out.fixed = [resumed, last().closed];
const quiet = last(); await pass(PING_MS); out.ping = quiet.sent.join();
await pass(SILENT_MS + PING_MS + RETRY_MS[0]); out.silent = [quiet.closed, last() !== quiet];
const old = last(); stream.start(); const count = sockets.length; old.onclose(); await pass(1000);
out.stale = sockets.length === count;                       // kết nối cũ đóng muộn không mở thêm kênh

// --- chat: sự kiện kết thúc bị mất
const node = (tag = "", props = {}, ...kids) => ({ tag, className: "", value: "", ...props, kids,
  append(...more) { this.kids.push(...more); }, replaceChildren(...all) { this.kids = all; },
  addEventListener() {}, scrollIntoView() {}, focus() {}, getBoundingClientRect: () => ({ bottom: 0 }) });
const nodes = {}; const $ = (id) => (nodes[id] ||= node(id));
let server, asked = 0, ends = 0;
const run = (state) => { server = { configured: true, items: [], turn_elapsed_s: 0, conversation: { status: state, used_tokens: 1, token_limit: 9, last_outcome: null } }; };
const chat = createChat({ $, el: node, api: async () => (asked += 1, server), getState: () => ({ projectId: "p" }), changeEntries: () => [], async onTurnEnd() { ends += 1; } });
run("running"); await chat.load(); asked = 0;
await pass(15000); chat.onEvent({ run_id: "r", type: "tool_progress", payload: {} }); await pass(15000);
out.busy = asked;                                           // còn sự kiện thì không hỏi
await pass(10000); out.still = [asked, $("chat-dot").hidden, ends];
run("idle"); await pass(25000); out.ended = [$("chat-dot").hidden, ends];
run("running"); await chat.load();
chat.onEvent({ run_id: "r", type: "tool_start", payload: { call_id: "c", name: "stage_start" } });
await chat.resync(); out.kept = $("chat-doing").textContent; // tool có thể đã xong lúc đứt
run("idle"); await chat.resync(); out.resync = [$("chat-dot").hidden, ends];
run("running"); await chat.load();
chat.onEvent({ run_id: "r", type: "text_delta", payload: { text: "bịa" } });
const before = $("chat-live").kids.length;
chat.onEvent({ run_id: "r", type: "text_dropped", payload: {} });
out.dropped = [before, $("chat-live").kids.length];
console.log(JSON.stringify(out)); process.exit(0);
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static")
    script = tmp_path_factory.mktemp("events") / "run.mjs"
    script.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        [NODE, str(script), str(STATIC)], capture_output=True, encoding="utf-8", timeout=60
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_stream_reconnects_and_reads_the_state_again(out):
    assert out["first"] == [1, 0] and out["got"] == ["agent"]
    assert out["waits"] == 1 and out["back"] == [2, 1, "true,false,true"]
    assert out["wake"] == 3


def test_failed_reload_and_dead_link_reconnect_again(out):
    assert out["failed"] == [2, True] and out["fixed"] == [3, False]
    assert out["ping"] == "ping" and out["silent"] == [True, True]
    assert out["stale"]


def test_chat_notices_a_turn_that_ended_unheard(out):
    assert out["busy"] == 0
    assert out["still"] == [1, False, 0]  # vẫn chạy thì chỉ hỏi, không vẽ lại
    assert out["ended"] == [True, 1]
    assert out["kept"] == "Đang xử lý…" and out["resync"] == [True, 2]
    assert out["dropped"] == [1, 0]


def test_page_uses_the_reconnecting_stream():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "createEventStream({" in app and len(re.findall(r"new WebSocket\(", app)) == 1
    resume = app.split("onResume:")[1].split("onEvent:")[0]
    assert "chat.resync()" in resume and "refresh()" in resume
