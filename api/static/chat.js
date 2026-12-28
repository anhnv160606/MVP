// Chat với trợ lý thiết kế (M46, docs/agent-flow.md §8). Logic thuần nằm ở ui.js; chữ của model và chữ
// trong bản vẽ chỉ đưa vào bằng textContent.
import {
  chatControls, chatEntries, lastTurnText, mergeTimeline, meterEvent, meterText, meterTick, newMeter, openQuestion, recomputeText, tokenText, toolText, withTurnFacts,
} from "./ui.js";

// Việc của lần gọi model đang chạy, suy từ sự kiện. Không rõ (vừa gửi, vừa tải lại trang, giữa hai lần gọi)
// thì nói chung chung, không đoán.
const STEP_TEXT = {
  "": "Đang xử lý…",
  reading: "Đang đọc ngữ cảnh…",
  answering: "Đang trả lời…",
  calling: "Đang soạn lời gọi tool…",
  waiting: "Chờ gọi lại model…",
};
const STEP_AFTER = { model_start: "reading", text_delta: "answering", call_delta: "calling", retrying: "waiting", usage: "" };

// Lượt đang chạy mà im lâu hơn chừng này thì hỏi lại server: sự kiện kết thúc có thể đã mất.
// Tool chạy lâu vẫn báo tiến độ mỗi 15 giây nên bình thường không phải hỏi.
const QUIET_MS = 20000;

/** `changeEntries()`: các đợt thay đổi dạng {at, node}. `onTurnEnd()`: tải lại bản nháp sau lượt. */
export function createChat({ $, el, api, getState, changeEntries, onTurnEnd }) {
  let data = null; // kết quả GET /agent
  let live = fresh(); // phần của lượt đang chạy chưa nằm trong data
  let sending = false;
  let loads = 0;
  let retry = 0;
  let clock = null; // {timer, startedAt, meter} khi lượt đang chạy
  let heard = Date.now(); // lần gần nhất biết chắc lượt còn chạy
  let answers = ""; // câu hỏi đang vẽ nút
  let waiting = null; // sự kiện nút bấm, gửi khi các giai đoạn chạy xong

  function fresh() {
    return { runId: null, step: "", text: "", items: [], tools: new Map() };
  }

  const base = () => `/projects/${getState().projectId}/agent`;
  const running = () => sending || Boolean(data && data.conversation && data.conversation.status === "running");

  function say(text) {
    $("chat-notice").textContent = text;
    $("chat-notice").hidden = !text;
  }

  async function load() {
    const { projectId } = getState();
    const turn = (loads += 1);
    const before = live.items.length;
    const found = await api(`/projects/${projectId}/agent`);
    if (getState().projectId !== projectId || turn !== loads) return;
    data = found;
    live.items = live.items.slice(before); // phần trước đó đã nằm trong data
    if (!running()) live = fresh();
    else if (!clock) startClock(found.turn_elapsed_s || 0);
    render();
    scrollDown();
  }

  /** Vừa nối lại: sự kiện lúc đứt đã mất nên bỏ phần tạm, đọc lại từ server. */
  async function resync() {
    const before = running();
    live = { ...fresh(), runId: live.runId };
    await load();
    if (before && !running()) await onTurnEnd();
  }

  /** Lượt có thể đã xong hoặc bị ngắt mà trang không hay. */
  async function check() {
    const { projectId } = getState();
    const found = await api(base());
    if (getState().projectId !== projectId || !running() || sending) return;
    if (found.conversation && found.conversation.status === "running") return;
    await load();
    await onTurnEnd();
  }

  function reset() {
    data = null;
    live = fresh();
    waiting = null;
    clearTimeout(retry);
    sending = false;
    stopClock();
    say("");
    render();
  }

  // --- Đồng hồ và token của lượt (M58) ------------------------------------------------------------

  function startClock(elapsed = 0) {
    heard = Date.now();
    clock = { startedAt: Date.now() - elapsed * 1000, meter: newMeter(), timer: setInterval(tick, 1000) };
  }
  function stopClock() {
    if (clock) clearInterval(clock.timer);
    clock = null;
  }
  function tick() {
    clock.meter = meterTick(clock.meter);
    renderStatus();
    if (sending || Date.now() - heard < QUIET_MS) return;
    heard = Date.now();
    check().catch(() => {}); // chưa có mạng: lần sau hỏi lại
  }

  /** Chỉ sửa đúng dòng này, và chỉ khi chữ đổi. */
  function renderStatus() {
    const on = running();
    if (on && !clock) startClock();
    if (!on) stopClock();
    const tool = [...live.tools.values()].at(-1);
    const doing = !on ? "" : tool ? `${tool.label}…` : STEP_TEXT[live.step];
    const spent = on ? meterText(clock.meter, (Date.now() - clock.startedAt) / 1000) : lastTurnText(data && data.conversation);
    if ($("chat-doing").textContent !== doing) $("chat-doing").textContent = doing;
    if ($("chat-meter").textContent !== spent) $("chat-meter").textContent = spent;
    $("chat-status").hidden = !on && !spent;
    $("chat-status").className = on ? "sub chat-status on" : "sub chat-status";
    $("chat-dot").hidden = !on;
  }

  // --- Vẽ --------------------------------------------------------------------------------------

  const atBottom = () => $("chat-status").getBoundingClientRect().bottom < $("chat-scroll").getBoundingClientRect().bottom + 80;
  function scrollDown() {
    $("chat-status").scrollIntoView({ block: "end" });
  }

  function bubble(entry) {
    if (entry.node) return entry.node;
    if (entry.role === "tools") {
      const rows = entry.rows.map((row) =>
        el("li", { className: row.ok === false ? "warn-text" : "", textContent: `${row.label}${row.text ? ` · ${row.text}` : ""}` }),
      );
      return el("li", { className: "chat-tools" }, el("details", {}, el("summary", { textContent: entry.title }), el("ul", {}, ...rows)));
    }
    if (entry.role === "review") {
      const rows = entry.rows.map((row) =>
        el(
          "li",
          {},
          el("span", { className: row.result === "needs_engineer" ? "warn-text" : "muted", textContent: `${row.label} · ` }),
          el("span", { textContent: row.title }),
          ...(row.note ? [el("span", { className: "sub", textContent: row.note })] : []),
        ),
      );
      return el("li", { className: "chat-tools chat-review" }, el("details", { open: entry.open }, el("summary", { textContent: entry.title }), el("ul", {}, ...rows)));
    }
    const who = { engineer: "Bạn", assistant: "Trợ lý", event: "" }[entry.role];
    const item = el("li", { className: `chat-${entry.role}` });
    if (who) item.append(el("span", { className: "muted chat-who", textContent: who }));
    item.append(el("p", { textContent: entry.text }));
    return item;
  }

  function render() {
    const { projectId } = getState();
    const items = [...((data && data.items) || []), ...live.items];
    const nodes = mergeTimeline(chatEntries(withTurnFacts(items, running())), changeEntries()).map(bubble);
    $("chat-list").replaceChildren(...nodes);
    const setup = Boolean(data && !data.configured);
    $("chat-setup").hidden = !setup;
    $("chat-empty").hidden = nodes.length > 0 || setup || !projectId;
    const conversation = data && data.conversation;
    const tokens = tokenText(conversation);
    $("chat-tokens").textContent = tokens.text;
    $("chat-tokens").className = tokens.warn ? "warn-text" : "muted";
    $("chat-tokens").title = tokens.title;
    const state = chatControls({ projectId, data, running: running(), text: $("chat-input").value });
    $("chat-input").disabled = state.inputDisabled;
    $("btn-send").disabled = state.sendDisabled;
    $("btn-send").hidden = running();
    $("btn-stop").hidden = !running();
    $("btn-resume").hidden = !state.resume;
    $("btn-raise").hidden = !state.raiseTo;
    $("btn-raise").textContent = state.raiseTo ? `Nâng trần lên ${tokenText({ used_tokens: 0, token_limit: state.raiseTo }).limit}` : "";
    $("btn-new-chat").disabled = !state.canRestart;
    renderAnswers();
    renderLive();
  }

  /** Nút trả lời câu trợ lý vừa hỏi (M63). Chỉ dựng lại khi đổi câu hỏi, để không mất focus. */
  function renderAnswers() {
    const asked = openQuestion({ data, running: running() });
    const box = $("chat-answers");
    box.hidden = !asked;
    const key = asked ? asked.key : "";
    if (key === answers) return;
    answers = key;
    box.ariaLabel = asked ? asked.question : "";
    const { conversation_id, seq, options = [] } = asked || {};
    box.replaceChildren(
      ...options.map((label, option) => {
        const button = el("button", { type: "button", className: option ? "" : "primary", textContent: label });
        button.addEventListener("click", () => post("answers", { conversation_id, seq, option }));
        return button;
      }),
    );
  }

  function renderLive() {
    const follow = atBottom();
    const box = $("chat-live");
    box.replaceChildren();
    if (live.text) box.append(el("div", { className: "chat-assistant" }, el("p", { textContent: live.text })));
    renderStatus();
    if (follow) scrollDown();
  }

  // --- Sự kiện từ server -------------------------------------------------------------------------

  function onEvent({ run_id: runId, type, payload }) {
    if (!data) return;
    heard = Date.now();
    if (runId !== live.runId) {
      live = { ...fresh(), runId };
      if (!running()) load().catch((error) => say(error.message)); // lượt mở từ tab khác
    }
    const now = new Date().toISOString();
    if (clock) clock.meter = meterEvent(clock.meter, type, payload);
    live.step = STEP_AFTER[type] ?? live.step;
    if (type === "model_start" || type === "call_delta") return renderStatus();
    if (type === "text_delta") live.text += payload.text;
    else if (type === "message") {
      live.items.push({ at: now, role: "assistant", text: payload.text });
      live.text = "";
      return render();
    } else if (type === "text_dropped") {
      live.text = ""; // model viết ra kết quả tool không có thật; lõi bắt trả lời lại
    } else if (type === "retrying") {
      live.text = ""; // lần gọi hỏng, model sẽ trả lời lại từ đầu
      say(`Chưa gọi được model, thử lại sau ${payload.wait_s} giây.`);
    } else if (type === "tool_start") live.tools.set(payload.call_id, { label: toolText(payload.name, payload.stage) });
    else if (type === "tool_result") {
      live.tools.delete(payload.call_id);
      live.items.push({ at: now, role: "tool", name: payload.name, ok: payload.ok, text: payload.summary || "" });
      return render();
    } else if (type === "recomputed") {
      const text = recomputeText(payload);
      if (text) live.items.push({ at: now, role: "event", text });
      return render();
    } else if (type === "usage") {
      if (data.conversation) data.conversation = { ...data.conversation, used_tokens: payload.used, token_limit: payload.limit };
      if (payload.warning) say("Hội thoại đã dùng hơn 80% trần token.");
      return render();
    } else if (type === "turn_ended") {
      live = fresh();
      say("");
      if (data.conversation) data.conversation = { ...data.conversation, status: "idle", last_outcome: payload };
      renderStatus();
      load()
        .catch((error) => say(error.message))
        .then(onTurnEnd);
      return undefined;
    }
    return renderLive();
  }

  // --- Việc của kỹ sư ----------------------------------------------------------------------------

  async function post(path, json) {
    if (sending) return false;
    sending = true;
    say("");
    render();
    try {
      const conversation = await api(`${base()}/${path}`, { method: "POST", json });
      if (data) data = { ...data, conversation };
      return true;
    } catch (error) {
      say(error.code === "AGENT_BUSY" ? "Trợ lý đang làm lượt khác. Chờ xong hoặc bấm Dừng." : error.message);
      return false;
    } finally {
      sending = false;
      await load().catch((error) => say(error.message));
    }
  }

  async function send(fromStart = false) {
    const input = $("chat-input");
    const text = input.value.trim();
    if (!text || running()) return;
    if (await post("messages", { text, new_conversation: fromStart || restart })) {
      input.value = "";
      restart = false;
    }
    render();
    input.focus();
  }

  let restart = false;
  $("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    send();
  });
  $("chat-input").addEventListener("input", render);
  $("chat-input").addEventListener("keydown", (event) => {
    // isComposing: bộ gõ tiếng Việt đang ghép chữ, Enter lúc đó không phải gửi
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    send();
  });
  $("btn-stop").addEventListener("click", async () => {
    try {
      const { stopping } = await api(`${base()}/stop`, { method: "POST" });
      say(stopping ? "Đang dừng… việc đang ghi dở được làm cho xong." : "");
    } catch (error) {
      say(error.message);
    }
  });
  $("btn-resume").addEventListener("click", () => post("resume"));
  $("btn-raise").addEventListener("click", async () => {
    const { raiseTo } = chatControls({ projectId: getState().projectId, data, running: running(), text: "" });
    if (raiseTo && (await post("limit", { token_limit: raiseTo }))) say("Đã nâng trần. Nhắn tiếp để làm nốt.");
  });
  $("btn-new-chat").addEventListener("click", () => {
    restart = true;
    data = { ...data, conversation: null, question: null, items: [] };
    say("Hội thoại mới: tin nhắn tới không kèm lịch sử cũ. Bản nháp giữ nguyên.");
    render();
    $("chat-input").focus();
  });

  /** Kỹ sư vừa bấm nút mà trợ lý cần làm tiếp; đợi các giai đoạn chạy xong rồi mới gửi. */
  function announce(kind) {
    if (!data || !data.configured) return;
    waiting = kind;
    onView();
  }
  function onView() {
    const { view } = getState();
    if (!waiting || running() || !view || view.stages.some((s) => s.status === "running")) return;
    clearTimeout(retry);
    retry = setTimeout(tell, 0);
  }

  async function tell() {
    if (!waiting || running()) return;
    const { projectId } = getState();
    const kind = waiting;
    waiting = null;
    try {
      const { started } = await api(`${base()}/events`, { method: "POST", json: { kind } });
      if (getState().projectId !== projectId) return;
      if (started) return void (await load());
      waiting = kind; // engine của lần đi tiếp còn chạy nền
      retry = setTimeout(tell, 2000);
    } catch (error) {
      say(error.message);
    }
  }

  return { load, resync, render, reset, onEvent, announce, onView };
}
