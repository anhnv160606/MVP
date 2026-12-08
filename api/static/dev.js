// Trang dev kiểm soát Agent (F037, docs/architecture.md §7.5): trace token/tool/suy luận + chính sách tool.
// Phần logic thuần (export) chạy được bằng node để unit test; phần DOM chỉ chạy trong trình duyệt.

/** Ước lượng token từ số ký tự (≈ 4 ký tự/token); chỉ để so sánh tương đối, không thay usage thật. */
export function estTokens(chars) {
  return Math.round((Number(chars) || 0) / 4);
}

export function fmt(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return value.toLocaleString("vi-VN");
  return String(value);
}

/** Chi phí cố định của một lượt: prompt hệ thống, lịch sử, tin nhắn, schema từng tool (giảm dần). */
export function staticBreakdown(run) {
  const chars = run?.static_chars || {};
  const rows = [
    { label: "Prompt hệ thống", chars: chars.system_prompt || 0, kind: "prompt" },
    { label: "Lịch sử hội thoại", chars: chars.history || 0, kind: "history" },
    { label: "Tin nhắn", chars: chars.message || 0, kind: "message" },
  ];
  for (const [name, size] of Object.entries(chars.tools || {})) {
    rows.push({ label: `tool: ${name}`, chars: size, kind: "tool" });
  }
  rows.sort((a, b) => b.chars - a.chars || a.label.localeCompare(b.label));
  const total = rows.reduce((sum, row) => sum + row.chars, 0);
  return rows.map((row) => ({
    ...row,
    est_tokens: estTokens(row.chars),
    share_pct: total ? Math.round((row.chars / total) * 1000) / 10 : 0,
  }));
}

/** Gom bước theo vòng: usage của vòng LLM + các tool call của vòng đó. */
export function roundRows(steps) {
  const rounds = new Map();
  for (const step of steps || []) {
    if (!rounds.has(step.round)) {
      rounds.set(step.round, { round: step.round, llm: null, tools: [] });
    }
    const entry = rounds.get(step.round);
    if (step.kind === "llm") entry.llm = step;
    else entry.tools.push(step);
  }
  return [...rounds.values()]
    .sort((a, b) => a.round - b.round)
    .map((entry) => ({
      round: entry.round,
      prompt_tokens: entry.llm?.prompt_tokens ?? null,
      completion_tokens: entry.llm?.completion_tokens ?? null,
      cached_tokens: entry.llm?.cached_tokens ?? null,
      reasoning_tokens: entry.llm?.reasoning_tokens ?? null,
      llm_ms: entry.llm?.duration_ms ?? null,
      text: entry.llm?.content?.text || "",
      reasoning: entry.llm?.content?.reasoning || "",
      tool_calls: entry.llm?.content?.tool_calls || [],
      tools: entry.tools,
      result_chars: entry.tools.reduce((sum, t) => sum + (t.result_chars || 0), 0),
      sent_chars: entry.tools.reduce((sum, t) => sum + (t.sent_chars ?? t.result_chars ?? 0), 0),
    }));
}

/** Thống kê theo tool: số lần gọi, lỗi, ký tự kết quả và ký tự thực gửi LLM, thời gian. */
export function toolTotals(steps) {
  const totals = new Map();
  for (const step of steps || []) {
    if (step.kind !== "tool") continue;
    const row = totals.get(step.name) || {
      name: step.name, calls: 0, errors: 0, result_chars: 0, sent_chars: 0, duration_ms: 0, codes: new Set(),
    };
    row.calls += 1;
    if (step.status === "error") row.errors += 1;
    row.result_chars += step.result_chars || 0;
    row.sent_chars += step.sent_chars ?? step.result_chars ?? 0;
    row.duration_ms += step.duration_ms || 0;
    for (const code of step.error_codes || []) row.codes.add(code);
    totals.set(step.name, row);
  }
  return [...totals.values()]
    .map((row) => ({ ...row, codes: [...row.codes].sort(), est_tokens: estTokens(row.sent_chars) }))
    .sort((a, b) => b.sent_chars - a.sent_chars || a.name.localeCompare(b.name));
}

/** Thân PUT /dev/agent/policies/{stage}: chỉ gửi tool khác mặc định (tắt hoặc có max_calls). */
export function policyPayload(rows, budget) {
  const toInt = (value) => {
    const n = Number.parseInt(value, 10);
    return Number.isFinite(n) && n > 0 ? n : null;
  };
  const tools = rows
    .map((row) => ({ tool_name: row.tool_name, enabled: Boolean(row.enabled), max_calls: toInt(row.max_calls) }))
    .filter((row) => !row.enabled || row.max_calls !== null)
    .sort((a, b) => a.tool_name.localeCompare(b.tool_name));
  return {
    tools,
    budget: { max_rounds: toInt(budget?.max_rounds), max_total_tokens: toInt(budget?.max_total_tokens) },
  };
}

/** Hàng bảng chính sách: mọi tool được phép của stage + giá trị đã lưu. */
export function policyRows(item) {
  const saved = new Map((item?.policy?.tools || []).map((t) => [t.tool_name, t]));
  return (item?.available_tools || []).map((name) => ({
    tool_name: name,
    enabled: saved.get(name)?.enabled ?? true,
    max_calls: saved.get(name)?.max_calls ?? null,
  }));
}

// --- DOM -------------------------------------------------------------------------------------

const $ = (id) => document.getElementById(id);

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function details(summary, body, open = false) {
  return el("details", { open: open || null }, el("summary", { text: summary }), el("pre", { text: body }));
}

const json = (value) => JSON.stringify(value, null, 2);

async function api(path, options = {}) {
  const headers = {};
  const token = localStorage.getItem("api_token") || "";
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.json !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method: options.method || "GET",
    headers,
    body: options.json !== undefined ? JSON.stringify(options.json) : undefined,
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = body?.error || {};
    throw new Error(`${response.status} ${error.code || ""}: ${error.message || response.statusText}`);
  }
  return body;
}

function setError(message) {
  $("error").hidden = !message;
  $("error").textContent = message || "";
}

function tile(label, value, hint) {
  return el("div", { class: "tile" }, el("div", { class: "muted", text: label }), el("strong", { text: fmt(value) }), hint ? el("div", { class: "muted small", text: hint }) : null);
}

async function loadRuns() {
  setError("");
  const params = new URLSearchParams({ limit: "100" });
  if ($("f-project").value.trim()) params.set("project_id", $("f-project").value.trim());
  if ($("f-stage").value) params.set("stage", $("f-stage").value);
  try {
    const { items } = await api(`/dev/agent/runs?${params}`);
    const list = $("run-list");
    list.replaceChildren(
      ...items.map((run) =>
        el(
          "li",
          { onclick: () => loadRun(run.id), "data-id": run.id, title: run.id },
          el("div", {}, el("strong", { text: run.stage }), " · ", el("span", { class: `pill st-${run.status}`, text: run.status })),
          el("div", { class: "muted small", text: `${(run.started_at || "").replace("T", " ").slice(0, 19)} · ${run.model || "?"}` }),
          el("div", { class: "small", text: `${run.rounds} vòng · ${run.tool_calls} tool · in ${fmt(run.prompt_tokens)} / out ${fmt(run.completion_tokens)}` }),
        ),
      ),
    );
    if (!items.length) list.replaceChildren(el("li", { class: "muted", text: "Chưa có lượt Agent nào." }));
  } catch (error) {
    setError(error.message);
  }
}

function roundChart(rows) {
  // Một chuỗi (prompt token mỗi vòng): thanh ngang, một màu, giá trị nằm ngoài thanh, tooltip theo vòng.
  const max = Math.max(1, ...rows.map((r) => r.prompt_tokens || 0));
  return el(
    "div",
    { class: "bars", role: "img", "aria-label": "Prompt token theo vòng" },
    rows.map((r) =>
      el(
        "div",
        { class: "bar-row", title: `Vòng ${r.round}: prompt ${fmt(r.prompt_tokens)}, completion ${fmt(r.completion_tokens)}, cached ${fmt(r.cached_tokens)}, kết quả tool gửi LLM ≈${fmt(estTokens(r.sent_chars))} token` },
        el("span", { class: "muted small", text: `#${r.round}` }),
        el("div", { class: "bar-track" }, el("div", { class: "bar", style: `width:${((r.prompt_tokens || 0) / max) * 100}%` })),
        el("span", { class: "small", text: fmt(r.prompt_tokens) }),
      ),
    ),
  );
}

async function loadRun(id) {
  setError("");
  document.querySelectorAll("#run-list li").forEach((li) => li.classList.toggle("on", li.dataset.id === id));
  try {
    const run = await api(`/dev/agent/runs/${id}`);
    const s = run.summary;
    const rows = roundRows(run.steps);
    const totalChars = staticBreakdown(run).reduce((sum, r) => sum + r.chars, 0);
    $("detail").replaceChildren(
      el("h2", { text: `Lượt ${s.stage} · ${s.status}${s.error_code ? ` (${s.error_code})` : ""}` }),
      el("div", { class: "muted small", text: `agent_run_id ${s.id} · run_id ${s.run_id || "—"} · project ${s.project_id} · ${s.provider || "?"} / ${s.model || "?"}` }),
      el(
        "div",
        { class: "tiles" },
        tile("Vòng", s.rounds),
        tile("Tool call", s.tool_calls, `${s.tool_errors} lỗi`),
        tile("Prompt token", s.prompt_tokens, s.cached_tokens ? `cached ${fmt(s.cached_tokens)}` : "provider báo"),
        tile("Completion token", s.completion_tokens, s.reasoning_tokens ? `reasoning ${fmt(s.reasoning_tokens)}` : null),
        tile("Chi phí (USD)", s.cost_usd),
        tile("Thời gian (ms)", s.duration_ms),
        tile("Phần cố định/vòng", `≈${fmt(estTokens(totalChars))}`, "token ước lượng"),
      ),
      el("h3", { text: "Prompt token theo vòng" }),
      rows.length ? roundChart(rows) : el("p", { class: "muted", text: "Không có vòng nào." }),
      el("h3", { text: "Chi phí cố định mỗi vòng (gửi lại mọi lần gọi LLM)" }),
      el(
        "table",
        { class: "grid-table" },
        el("thead", {}, el("tr", {}, ["Phần", "Ký tự", "≈ token", "%"].map((h) => el("th", { text: h })))),
        el("tbody", {}, staticBreakdown(run).map((r) => el("tr", {}, el("td", { text: r.label }), el("td", { text: fmt(r.chars) }), el("td", { text: fmt(r.est_tokens) }), el("td", { text: r.share_pct })))),
      ),
      el("h3", { text: "Theo tool" }),
      el(
        "table",
        { class: "grid-table" },
        el("thead", {}, el("tr", {}, ["Tool", "Gọi", "Lỗi", "Mã lỗi", "Ký tự kết quả", "Ký tự gửi LLM", "≈ token", "ms"].map((h) => el("th", { text: h })))),
        el("tbody", {}, toolTotals(run.steps).map((t) => el("tr", {}, el("td", { text: t.name }), el("td", { text: t.calls }), el("td", { text: t.errors }), el("td", { text: t.codes.join(", ") }), el("td", { text: fmt(t.result_chars) }), el("td", { text: fmt(t.sent_chars) }), el("td", { text: fmt(t.est_tokens) }), el("td", { text: fmt(t.duration_ms) })))),
      ),
      el("h3", { text: "Đầu vào của lượt" }),
      details("Prompt hệ thống", run.system_prompt || ""),
      details("Tin nhắn", run.user_message || ""),
      details(`Lịch sử (${(run.history || []).length} lượt)`, json(run.history || [])),
      details(`Schema tool (${(run.tools || []).length})`, json(run.tools || [])),
      details("Chính sách áp dụng", json(run.policy || {})),
      el("h3", { text: "Luồng suy luận theo vòng" }),
      rows.map((r) =>
        el(
          "section",
          { class: "round" },
          el("div", { class: "round-head" }, el("strong", { text: `Vòng ${r.round}` }), el("span", { class: "muted small", text: ` in ${fmt(r.prompt_tokens)} · out ${fmt(r.completion_tokens)} · cached ${fmt(r.cached_tokens)} · ${fmt(r.llm_ms)} ms` })),
          r.reasoning ? details("Suy luận của model", r.reasoning, true) : null,
          r.text ? details("Trả lời", r.text, true) : null,
          r.tools.map((t) =>
            el(
              "div",
              { class: `tool ${t.status === "error" ? "err" : ""}` },
              el("div", {}, el("strong", { text: t.name }), el("span", { class: "muted small", text: ` · ${t.status} · ${fmt(t.result_chars)} ký tự (gửi ${fmt(t.sent_chars)}) · ${fmt(t.duration_ms)} ms ${(t.error_codes || []).join(", ")}` })),
              details("Tham số", json(t.content?.arguments ?? {})),
              details("Kết quả", json(t.content?.result ?? {})),
            ),
          ),
        ),
      ),
    );
  } catch (error) {
    setError(error.message);
  }
}

let policies = [];

function renderPolicy() {
  const item = policies.find((p) => p.stage === $("p-stage").value);
  if (!item) return;
  $("p-max-rounds").value = item.policy.budget.max_rounds ?? "";
  $("p-max-tokens").value = item.policy.budget.max_total_tokens ?? "";
  $("p-tools").replaceChildren(
    ...policyRows(item).map((row) =>
      el(
        "tr",
        { "data-tool": row.tool_name },
        el("td", {}, el("input", { type: "checkbox", checked: row.enabled || null, "aria-label": `Bật ${row.tool_name}` })),
        el("td", { text: row.tool_name }),
        el("td", {}, el("input", { type: "number", min: "1", value: row.max_calls ?? "", placeholder: "không giới hạn", "aria-label": `Số lần gọi tối đa ${row.tool_name}` })),
      ),
    ),
  );
}

async function loadPolicies() {
  try {
    policies = (await api("/dev/agent/policies")).items;
    renderPolicy();
  } catch (error) {
    setError(error.message);
  }
}

async function savePolicy() {
  setError("");
  const rows = [...$("p-tools").querySelectorAll("tr")].map((tr) => ({
    tool_name: tr.dataset.tool,
    enabled: tr.querySelector("input[type=checkbox]").checked,
    max_calls: tr.querySelector("input[type=number]").value,
  }));
  const body = policyPayload(rows, { max_rounds: $("p-max-rounds").value, max_total_tokens: $("p-max-tokens").value });
  try {
    await api(`/dev/agent/policies/${$("p-stage").value}`, { method: "PUT", json: body });
    $("p-saved").textContent = "Đã lưu — áp dụng từ lượt chạy kế tiếp.";
    await loadPolicies();
  } catch (error) {
    setError(error.message);
  }
}

if (typeof document !== "undefined") {
  document.addEventListener("DOMContentLoaded", () => {
    $("btn-load").addEventListener("click", loadRuns);
    $("p-stage").addEventListener("change", renderPolicy);
    $("btn-save-policy").addEventListener("click", savePolicy);
    for (const tab of document.querySelectorAll(".view-tabs button")) {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".view-tabs button").forEach((b) => b.classList.toggle("on", b === tab));
        document.querySelectorAll(".dev-view").forEach((v) => (v.hidden = v.id !== tab.dataset.view));
      });
    }
    const project = new URLSearchParams(location.search).get("project_id");
    if (project) $("f-project").value = project;
    loadRuns();
    loadPolicies();
  });
}
