// Phiếu khảo sát Phase 0 (§9.4, §16.2): logic thuần (kiểm bằng node) + dựng form trên DOM.
// Câu trả lời điền sẵn từ IFC mang nguồn "ifc" (thấy trong mô hình) hoặc "inferred" (gợi ý, cần
// xác nhận). Mục phiếu có trạng thái "Đã chốt" / "Chưa rõ" / "Không áp dụng" như cột của phiếu.
// M04: nháp do host AI điền qua chat mang nguồn "agent" ("Từ AI"); kỹ sư sửa một giá trị đã điền
// sẵn hoặc do AI điền → nguồn "user" kèm nhãn "Kỹ sư sửa".

export const SOURCE_LABELS = { ifc: "Từ IFC", inferred: "Gợi ý", agent: "Từ AI", user: "Kỹ sư sửa" };
const OVERRIDABLE = new Set(["ifc", "inferred", "agent"]);
export const STATUS_DONE = "Đã chốt";
export const STATUS_UNKNOWN = "Chưa rõ";
export const STATUS_NA = "Không áp dụng";

export const keyOf = (questionId, scopeId) => questionId + "|" + (scopeId || "");

export function questionMap(template) {
  return new Map(template.questions.map((q) => [q.question_id, q]));
}

export function isFilled(question, value) {
  if (value === null || value === undefined || value === "") return false;
  if (question.answer_type === "multi_choice") return Array.isArray(value) && value.length > 0;
  if (question.answer_type === "count_by_option") return value && typeof value === "object" && Object.keys(value).length > 0;
  return true;
}

// Bản đã nộp để mở lại form, từ kết quả ``load-context``: ``survey`` không chứa hai câu nguồn cấp
// (lưu riêng ở ``supply``), nên ghép lại; thiếu chúng thì lần nộp sau mất hệ nối đất đã chọn.
/** V12, V4: thông báo sau khi nộp bảng hỏi (bản số mấy, nguồn cấp, số tải) và cảnh báo khi thiếu
 * dữ liệu nguồn cấp. ``result`` là kết quả ``POST /questionnaire/submit``. */
export function submitNotice(result) {
  const data = (result && result.data) || {};
  const missing = (result && result.missing_data) || [];
  const supply = data.supply_profile_id ? `nguồn cấp ${data.supply_profile_id}` : "CHƯA xác định được nguồn cấp";
  const lines = [`Đã nộp bảng hỏi bản ${data.revision} · ${supply} · ${data.requirement_count || 0} tải.`];
  for (const m of missing) lines.push(`Thiếu: ${m.field} (${m.reason})`);
  if (!data.supply_profile_id) {
    lines.push("Các bước tủ điện và chọn cáp cần nguồn cấp: trả lời số pha và hệ nối đất rồi nộp lại trước khi chạy tiếp.");
  }
  return { text: lines.join("\n"), warn: !data.supply_profile_id || missing.length > 0 };
}

export function submittedFromContext(context) {
  if (!context || !context.survey) return null;
  const survey = context.survey;
  const supply = context.supply || {};
  const answers = (survey.answers || []).filter((a) => !String(a.question_id).startsWith("supply."));
  if (supply.phases !== null && supply.phases !== undefined) {
    answers.push({ question_id: "supply.phases", scope_id: null, value: String(supply.phases) });
  }
  if (supply.earthing_system) {
    answers.push({ question_id: "supply.earthing_system", scope_id: null, value: supply.earthing_system });
  }
  return { ...survey, answers };
}

// Trạng thái làm việc của form: answers (key → entry), status (mục → trạng thái chọn tay), notes.
// Thứ tự nạp: điền sẵn từ IFC < bản đã nộp < nháp của AI (``draft``: answers của nháp còn hiện hành).
export function createState(template, submitted = null, draft = null) {
  const answers = new Map();
  for (const p of template.prefill || []) {
    answers.set(keyOf(p.question_id, p.scope_id), {
      value: structuredClone(p.value),
      source: p.source,
      optionSources: { ...(p.option_sources || {}) },
      evidence: p.evidence || [],
      notes: p.notes || [],
      confirmed: p.source === "ifc",
    });
  }
  const status = new Map();
  const notes = new Map();
  if (submitted && Array.isArray(submitted.answers)) {
    for (const a of submitted.answers) {
      const prev = answers.get(keyOf(a.question_id, a.scope_id));
      answers.set(keyOf(a.question_id, a.scope_id), {
        value: structuredClone(a.value),
        source: "submitted",
        optionSources: {},
        evidence: prev ? prev.evidence : [],
        notes: prev ? prev.notes : [],
        confirmed: true,
      });
    }
    for (const [item, value] of Object.entries(submitted.item_status || {})) status.set(item, value);
    for (const [item, value] of Object.entries(submitted.notes || {})) notes.set(item, value);
  }
  if (draft && Array.isArray(draft.answers)) {
    for (const a of draft.answers) {
      const prev = answers.get(keyOf(a.question_id, a.scope_id));
      answers.set(keyOf(a.question_id, a.scope_id), {
        value: structuredClone(a.value),
        source: "agent",
        optionSources: {},
        evidence: prev ? prev.evidence : [],
        notes: prev ? prev.notes : [],
        confirmed: true,
      });
    }
  }
  return { answers, status, notes };
}

export function getValue(state, questionId, scopeId) {
  const entry = state.answers.get(keyOf(questionId, scopeId));
  return entry ? entry.value : undefined;
}

// Người dùng sửa → nguồn "user" (đã xác nhận), xóa nhãn gợi ý. ``overrode``: giá trị bị thay vốn từ
// IFC hoặc từ AI → hiện nhãn "Kỹ sư sửa".
export function setAnswer(state, questionId, scopeId, value) {
  const key = keyOf(questionId, scopeId);
  const prev = state.answers.get(key);
  state.answers.set(key, {
    value,
    source: "user",
    optionSources: {},
    evidence: prev ? prev.evidence : [],
    notes: prev ? prev.notes : [],
    confirmed: true,
    overrode: Boolean(prev && (OVERRIDABLE.has(prev.source) || prev.overrode)),
  });
}

export function confirmAnswer(state, questionId, scopeId) {
  const entry = state.answers.get(keyOf(questionId, scopeId));
  if (entry) {
    entry.confirmed = true;
    for (const option of Object.keys(entry.optionSources)) entry.optionSources[option] = "ifc";
  }
}

// Lựa chọn có trong giá trị (multi_choice: danh sách; count_by_option: {lựa chọn: số > 0}).
function optionSelected(value, option) {
  if (Array.isArray(value)) return value.includes(option);
  return Boolean(value && typeof value === "object" && value[option] > 0);
}

// Nhãn nguồn còn hiển thị: "ifc" | "inferred" | "agent" | "user" (kỹ sư sửa giá trị từ IFC/AI) | null.
export function badgeOf(entry, option = null) {
  if (!entry || entry.source === "submitted") return null;
  if (entry.source === "user" || entry.source === "agent") {
    if (entry.source === "user" && !entry.overrode) return null;
    return option === null || optionSelected(entry.value, option) ? entry.source : null;
  }
  if (option !== null) {
    const source = entry.optionSources[option];
    if (!source) return null;
    return source === "inferred" && entry.confirmed ? null : source;
  }
  if (entry.source === "inferred" && entry.confirmed) return null;
  return entry.source;
}

export function isVisible(template, state, question, scopeId) {
  const cond = question.show_if;
  if (!cond) return true;
  let other = getValue(state, cond.question_id, scopeId);
  if (other === undefined && scopeId) other = getValue(state, cond.question_id, null);
  if (cond.greater_than !== null && cond.greater_than !== undefined) {
    return Number.isInteger(other) && other > cond.greater_than;
  }
  const values = Array.isArray(other) ? other : [other];
  return values.some((v) => (cond.any_of || []).includes(v));
}

function confirmedFilled(state, question, scopeId) {
  const entry = state.answers.get(keyOf(question.question_id, scopeId));
  if (!entry || !isFilled(question, entry.value)) return false;
  return !(entry.source === "inferred" && !entry.confirmed);
}

// Trạng thái suy ra khi người dùng chưa chọn tay:
// - mục có câu cấp công trình / cột bảng kê: "Đã chốt" khi mọi câu đang hiện đã trả lời (gợi ý phải xác nhận);
// - mục chỉ có lựa chọn trong cột "Thiết bị khác": "Đã chốt" khi có ít nhất một thiết bị được khai báo.
export function derivedStatus(template, state, item) {
  const questions = questionMap(template);
  let relevant = 0;
  for (const id of item.question_ids) {
    const q = questions.get(id);
    if (!q || !isVisible(template, state, q, null)) continue;
    relevant += 1;
    if (!confirmedFilled(state, q, null)) return STATUS_UNKNOWN;
  }
  for (const id of item.room_question_ids) {
    const q = questions.get(id);
    if (!q) continue;
    for (const room of template.rooms) {
      if (!isVisible(template, state, q, room.space_id)) continue;
      relevant += 1;
      if (!confirmedFilled(state, q, room.space_id)) return STATUS_UNKNOWN;
    }
  }
  if (relevant) return STATUS_DONE;
  for (const ref of item.room_options) {
    const [qid, option] = ref.split(":");
    for (const room of template.rooms) {
      const entry = state.answers.get(keyOf(qid, room.space_id));
      if (entry && entry.value && entry.value[option] > 0 && badgeOf(entry, option) !== "inferred") return STATUS_DONE;
    }
  }
  return STATUS_UNKNOWN;
}

export function itemStatus(template, state, item) {
  return state.status.get(item.item_no) || derivedStatus(template, state, item);
}

export function allItems(template) {
  return template.sections.flatMap((s) => s.items);
}

// Khối "Tổng hợp tiến độ khảo sát" cuối phiếu.
export function progress(template, state) {
  const values = allItems(template).map((item) => itemStatus(template, state, item));
  return {
    total: values.length,
    done: values.filter((v) => v === STATUS_DONE).length,
    unknown: values.filter((v) => v === STATUS_UNKNOWN).length,
    not_applicable: values.filter((v) => v === STATUS_NA).length,
  };
}

// Câu trả lời gửi POST /questionnaire/submit: câu đang hiện và có giá trị + trạng thái, ghi chú mỗi mục.
export function buildAnswers(template, state) {
  const questions = questionMap(template);
  const answers = [];
  for (const [key, entry] of state.answers) {
    const sep = key.indexOf("|");
    const questionId = key.slice(0, sep);
    const scopeId = key.slice(sep + 1) || null;
    const q = questions.get(questionId);
    if (!q || !isFilled(q, entry.value) || !isVisible(template, state, q, scopeId)) continue;
    let value = entry.value;
    if (q.answer_type === "count_by_option") {
      value = Object.fromEntries(Object.entries(value).filter(([, n]) => n > 0));
      if (!Object.keys(value).length) continue;
    }
    answers.push({ question_id: questionId, scope_id: scopeId, value });
  }
  for (const item of allItems(template)) {
    answers.push({ question_id: "status." + item.item_no, scope_id: null, value: itemStatus(template, state, item) });
    const note = (state.notes.get(item.item_no) || "").trim();
    if (note) answers.push({ question_id: "note." + item.item_no, scope_id: null, value: note });
  }
  return answers;
}

export function evidenceText(entry, rooms = new Map()) {
  if (!entry) return "";
  const lines = [...(entry.notes || [])];
  for (const e of entry.evidence || []) {
    const room = e.space_id && rooms.get(e.space_id);
    lines.push("• " + (e.name || e.element_id) + " (" + e.ifc_class + ")" + (room ? " — " + room : ""));
  }
  return lines.join("\n");
}

// Cột bảng kê theo phòng: gom câu cùng "column", giữ thứ tự câu.
export function roomColumns(template) {
  const questions = questionMap(template);
  const columns = [];
  for (const id of template.room_question_ids) {
    const q = questions.get(id);
    const label = q.column || q.text;
    let column = columns.find((c) => c.label === label);
    if (!column) columns.push((column = { label, questions: [] }));
    column.questions.push(q);
  }
  return columns;
}

// --- DOM ---------------------------------------------------------------------------------------

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "dataset") Object.assign(node.dataset, v);
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) node[k] = v;
  }
  for (const child of children.flat()) if (child !== null && child !== undefined && child !== false) node.append(child);
  return node;
}

export function renderSurvey(root, template, { submitted = null, draft = null, onSubmit } = {}) {
  const state = createState(template, submitted, draft);
  const questions = questionMap(template);
  const roomNames = new Map(template.rooms.map((r) => [r.space_id, [r.storey_name, r.long_name || r.name].filter(Boolean).join(" · ")]));
  const refreshers = [];
  const refresh = () => refreshers.forEach((fn) => fn());

  const badge = (question, scopeId, option = null) => {
    const entry = state.answers.get(keyOf(question.question_id, scopeId));
    const source = badgeOf(entry, option);
    if (!source) return null;
    const span = h("span", { class: "pf pf-" + source, textContent: SOURCE_LABELS[source], title: evidenceText(entry, roomNames) });
    if (source !== "inferred") return span;
    const ok = h("button", { type: "button", class: "pf-ok", textContent: "✓", title: "Xác nhận gợi ý", onclick: () => {
      confirmAnswer(state, question.question_id, scopeId);
      rerender();
    } });
    return h("span", { class: "pf-wrap" }, span, ok);
  };

  const commit = (question, scopeId, value, redraw = true) => {
    setAnswer(state, question.question_id, scopeId, value);
    if (redraw) rerender();
    else refresh();
  };

  const stepper = (question, scopeId, value, onChange, compact = false, focusKey = null) => {
    const min = question.min_value ?? 0;
    const max = question.max_value ?? 999;
    const input = h("input", { type: "number", min, max, step: 1, inputMode: "numeric", value: Number.isInteger(value) ? value : "", placeholder: "—", class: "num",
      dataset: { fk: focusKey || keyOf(question.question_id, scopeId) } });
    const clamp = (n) => Math.max(min, Math.min(max, n));
    input.addEventListener("change", () => {
      const raw = input.value.trim();
      if (raw === "") return onChange(null);
      const n = clamp(Math.round(Number(raw)));
      input.value = Number.isFinite(n) ? n : "";
      onChange(Number.isFinite(n) ? n : null);
    });
    const step = (d) => h("button", { type: "button", class: "step", textContent: d > 0 ? "+" : "−", tabIndex: -1, onclick: () => {
      const current = input.value === "" ? null : Number(input.value);
      const n = current === null || !Number.isFinite(current) ? (d > 0 ? clamp(Math.max(min, 1)) : min) : clamp(current + d);
      input.value = n;
      onChange(n);
    } });
    return h("span", { class: "stepper" + (compact ? " compact" : "") }, step(-1), input, step(1), question.unit && !compact ? h("span", { class: "unit", textContent: question.unit }) : null);
  };

  const countList = (question, scopeId, compact) => {
    const value = getValue(state, question.question_id, scopeId) || {};
    const wrap = h("div", { class: "counts" + (compact ? " compact" : "") });
    const shown = compact ? question.choices.filter((c) => value[c.value] > 0) : question.choices;
    for (const choice of shown) {
      wrap.append(h("div", { class: "count-row" },
        h("span", { class: "count-label", textContent: choice.label }),
        badge(question, scopeId, choice.value),
        stepper({ ...question, unit: null }, scopeId, value[choice.value] ?? (compact ? 0 : null), (n) => {
          const next = { ...(getValue(state, question.question_id, scopeId) || {}) };
          if (n) next[choice.value] = n;
          else delete next[choice.value];
          commit(question, scopeId, next);
        }, true, keyOf(question.question_id, scopeId) + "#" + choice.value)));
    }
    if (compact) {
      const rest = question.choices.filter((c) => !(value[c.value] > 0));
      if (rest.length) {
        const add = h("select", { class: "add", onchange: () => {
          if (!add.value) return;
          const next = { ...(getValue(state, question.question_id, scopeId) || {}), [add.value]: 1 };
          commit(question, scopeId, next);
        } }, h("option", { value: "", textContent: "+ Thêm thiết bị" }), rest.map((c) => h("option", { value: c.value, textContent: c.label })));
        wrap.append(add);
      }
    }
    return wrap;
  };

  const control = (question, scopeId, compact = false) => {
    const value = getValue(state, question.question_id, scopeId);
    const type = question.answer_type;
    if (type === "choice") {
      // L3: AI có thể lưu số (1) trong khi lựa chọn là chuỗi ("1") → so theo chuỗi
      const picked = value === null || value === undefined ? value : String(value);
      const is = (c) => picked === String(c.value);
      const short = !compact && question.choices.length <= 4 && question.choices.every((c) => c.label.length <= 34);
      if (short) {
        const name = "q-" + keyOf(question.question_id, scopeId);
        return h("div", { class: "seg" }, question.choices.map((c) => h("label", { class: "seg-opt" + (is(c) ? " on" : "") },
          h("input", { type: "radio", name, value: c.value, checked: is(c), onchange: () => commit(question, scopeId, c.value) }),
          c.label)), value !== undefined && value !== null ? h("button", { type: "button", class: "clear", title: "Bỏ chọn", textContent: "×", onclick: () => commit(question, scopeId, null) }) : null);
      }
      return h("select", { dataset: { fk: keyOf(question.question_id, scopeId) }, onchange: (e) => commit(question, scopeId, e.target.value || null) },
        h("option", { value: "", textContent: "—" }),
        question.choices.map((c) => h("option", { value: c.value, textContent: c.label, selected: is(c) })));
    }
    if (type === "multi_choice") {
      const current = Array.isArray(value) ? value : [];
      return h("div", { class: "chips" }, question.choices.map((c) => h("label", { class: "chip" + (current.includes(c.value) ? " on" : "") },
        h("input", { type: "checkbox", checked: current.includes(c.value), onchange: (e) => {
          const now = new Set(Array.isArray(getValue(state, question.question_id, scopeId)) ? getValue(state, question.question_id, scopeId) : []);
          if (e.target.checked) now.add(c.value);
          else now.delete(c.value);
          commit(question, scopeId, question.choices.map((x) => x.value).filter((v) => now.has(v)));
        } }), c.label, badge(question, scopeId, c.value))));
    }
    if (type === "integer") return stepper(question, scopeId, value, (n) => commit(question, scopeId, n), compact);
    if (type === "count_by_option") return countList(question, scopeId, compact);
    if (type === "space") {
      return h("select", { onchange: (e) => commit(question, scopeId, e.target.value || null) },
        h("option", { value: "", textContent: "—" }),
        template.rooms.map((r) => h("option", { value: r.space_id, textContent: roomNames.get(r.space_id), selected: value === r.space_id })));
    }
    const input = h("input", { type: type === "date" ? "date" : "text", value: value || "", maxLength: 500, class: compact ? "note" : "" });
    input.dataset.fk = keyOf(question.question_id, scopeId);
    input.addEventListener("change", () => commit(question, scopeId, input.value.trim() || null, false));
    return input;
  };

  const field = (question, scopeId = null) => {
    const wrap = h("div", { class: "q", dataset: { key: keyOf(question.question_id, scopeId) } },
      h("div", { class: "q-label" }, question.text, question.required ? h("span", { class: "req", textContent: " *" }) : null,
        question.answer_type === "multi_choice" || question.answer_type === "count_by_option" ? null : badge(question, scopeId)),
      control(question, scopeId));
    refreshers.push(() => { wrap.hidden = !isVisible(template, state, question, scopeId); });
    return wrap;
  };

  const statusSelect = (item) => {
    const select = h("select", { class: "status-select", onchange: () => {
      if (select.value) state.status.set(item.item_no, select.value);
      else state.status.delete(item.item_no);
      refresh();
    } }, h("option", { value: "", textContent: "Tự động" }), template.statuses.map((s) => h("option", { value: s, textContent: s })));
    select.value = state.status.get(item.item_no) || "";
    return select;
  };

  const statusClassOf = (s) => (s === STATUS_DONE ? "st-done" : s === STATUS_NA ? "st-na" : "st-unknown");

  const roomSummary = (item) => {
    const parts = [];
    for (const ref of item.room_options) {
      const [qid, option] = ref.split(":");
      const choice = questions.get(qid).choices.find((c) => c.value === option);
      const rooms = template.rooms.filter((r) => (getValue(state, qid, r.space_id) || {})[option] > 0);
      if (rooms.length) parts.push(choice.label + ": " + rooms.map((r) => roomNames.get(r.space_id) + " ×" + getValue(state, qid, r.space_id)[option]).join(", "));
    }
    return parts.join(" | ");
  };

  const itemCard = (item) => {
    const chip = h("span", { class: "st" });
    const summary = h("div", { class: "room-sum muted" });
    const cols = [...new Set(item.room_question_ids.map((id) => questions.get(id).column || questions.get(id).text))];
    const optionLabels = item.room_options.map((ref) => {
      const [qid, option] = ref.split(":");
      return questions.get(qid).choices.find((c) => c.value === option).label;
    });
    const note = h("input", { type: "text", class: "item-note", maxLength: 500, placeholder: "Ghi chú kỹ thuật (kỹ sư điền)", value: state.notes.get(item.item_no) || "" });
    note.addEventListener("change", () => state.notes.set(item.item_no, note.value));
    const card = h("article", { class: "item", id: "item-" + item.item_no },
      h("header", {}, h("span", { class: "item-no", textContent: item.item_no }), h("strong", { textContent: item.title }), chip, statusSelect(item)),
      h("p", { class: "item-q", textContent: item.question }),
      h("p", { class: "item-purpose muted", textContent: "Mục đích: " + item.purpose }),
      h("div", { class: "fields" }, item.question_ids.map((id) => field(questions.get(id)))),
      cols.length || optionLabels.length
        ? h("p", { class: "room-ref" }, "→ Điền theo từng phòng ở Bảng kê: ", h("em", { textContent: [...cols, ...optionLabels.map((l) => "“" + l + "”")].join(", ") }))
        : null,
      summary, note);
    refreshers.push(() => {
      const s = itemStatus(template, state, item);
      chip.textContent = s + (state.status.has(item.item_no) ? "" : " (tự động)");
      card.className = "item " + statusClassOf(s);
      summary.textContent = roomSummary(item);
    });
    return card;
  };

  const roomTable = () => {
    const columns = roomColumns(template);
    const fillButtons = columns.map((col) => {
      const q = col.questions.find((x) => x.answer_type === "integer" || (x.answer_type === "choice" && x.choices.some((c) => c.value === "khong")));
      if (!q || q.show_if) return null;
      const empty = q.answer_type === "integer" ? 0 : "khong";
      return h("button", { type: "button", class: "fill", title: "Điền " + (empty === 0 ? "0" : "“Không”") + " cho ô còn trống", textContent: empty === 0 ? "0 cho ô trống" : "“Không” cho ô trống", onclick: () => {
        for (const r of template.rooms) if (!isFilled(q, getValue(state, q.question_id, r.space_id))) setAnswer(state, q.question_id, r.space_id, empty);
        rerender();
      } });
    });
    const head = h("tr", {}, h("th", { textContent: "Tầng" }), h("th", { textContent: "Tên phòng / Khu vực" }), h("th", { textContent: "Diện tích (m²)" }),
      columns.map((c, i) => h("th", { class: c.questions.some((x) => x.answer_type === "count_by_option") ? "col-counts" : "" }, c.label, fillButtons[i] ? h("div", {}, fillButtons[i]) : null)));
    const body = h("tbody");
    let lastStorey = null;
    for (const room of template.rooms) {
      const storey = room.storey_name || "";
      const cells = columns.map((col) => h("td", {}, col.questions.map((q) => {
        const wrap = h("div", { class: "cell-q" }, col.questions.length > 1 ? h("span", { class: "cell-label", textContent: q.text }) : null,
          q.answer_type === "count_by_option" ? null : badge(q, room.space_id), control(q, room.space_id, true));
        refreshers.push(() => { wrap.hidden = !isVisible(template, state, q, room.space_id); });
        return wrap;
      })));
      body.append(h("tr", { class: storey !== lastStorey ? "storey-first" : "" },
        h("td", { textContent: storey !== lastStorey ? storey : "" }),
        h("td", { title: room.space_id }, room.long_name || room.name, room.long_name && room.long_name !== room.name ? h("span", { class: "room-no", textContent: "(" + room.name + ")" }) : null),
        h("td", { class: "num-cell", textContent: room.area_m2 !== null && room.area_m2 !== undefined ? room.area_m2.toFixed(1) : "" }),
        cells));
      lastStorey = storey;
    }
    const total = template.rooms.reduce((s, r) => s + (r.area_m2 || 0), 0);
    return h("div", { class: "table-wrap" }, h("table", { class: "room-table" }, h("thead", {}, head), body,
      h("tfoot", {}, h("tr", {}, h("td", { colSpan: 2, textContent: "TỔNG DIỆN TÍCH (m²)" }), h("td", { class: "num-cell", textContent: total.toFixed(1) }), h("td", { colSpan: columns.length })))));
  };

  // Dựng lại toàn bộ form (giữ vị trí cuộn, ô đang nhập và mục đang thu gọn).
  const rerender = () => {
    const scrollers = [];
    for (let n = root; n; n = n.parentElement) if (n.scrollTop) scrollers.push([n, n.scrollTop]);
    const focus = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.fk : null;
    const closed = new Set([...root.querySelectorAll("details.survey-section:not([open])")].map((d) => d.dataset.section));
    refreshers.length = 0;
    root.replaceChildren(build());
    for (const d of root.querySelectorAll("details.survey-section")) if (closed.has(d.dataset.section)) d.open = false;
    refresh();
    for (const [n, top] of scrollers) n.scrollTop = top;
    if (focus) {
      const target = [...root.querySelectorAll("[data-fk]")].find((n) => n.dataset.fk === focus);
      if (target) target.focus({ preventScroll: true });
    }
  };

  const build = () => {
    const progressBox = h("div", { class: "progress" });
    refreshers.push(() => {
      const p = progress(template, state);
      progressBox.replaceChildren(
        h("span", { textContent: "Tổng: " + p.total }),
        h("span", { class: "st-done", textContent: STATUS_DONE + ": " + p.done }),
        h("span", { class: "st-unknown", textContent: STATUS_UNKNOWN + ": " + p.unknown,
          title: "Mục chưa xác nhận. Không phải lỗi: vẫn nộp được. Nên xác nhận các mục ảnh hưởng thiết kế (số pha, hệ nối đất, tải lớn)." }),
        h("span", { class: "st-na", textContent: STATUS_NA + ": " + p.not_applicable }),
        // L5: "Chưa rõ: 17" dễ đọc thành 17 lỗi → nói rõ ngay dưới dòng tiến độ
        ...(p.unknown ? [h("span", { class: "muted", textContent: "(mục chưa xác nhận không chặn việc nộp)" })] : []));
    });
    const header = template.header_question_ids.map((id) => field(questions.get(id)));
    const submit = h("button", { type: "submit", class: "primary", textContent: "Nộp bảng hỏi" });
    return h("div", { class: "survey" },
      h("div", { class: "survey-legend muted" }, "Đã điền sẵn từ IFC kiến trúc: ", h("span", { class: "pf pf-ifc", textContent: SOURCE_LABELS.ifc }), " thấy trực tiếp trong mô hình; ",
        h("span", { class: "pf pf-inferred", textContent: SOURCE_LABELS.inferred }), " suy luận, bấm ✓ hoặc sửa để xác nhận. Di chuột lên nhãn để xem phần tử IFC. ",
        h("span", { class: "pf pf-agent", textContent: SOURCE_LABELS.agent }), " AI điền theo trả lời trong chat; ",
        h("span", { class: "pf pf-user", textContent: SOURCE_LABELS.user }), " bạn đã sửa giá trị từ IFC hoặc từ AI."),
      draft ? h("div", { class: "survey-draft muted", textContent: `Đã nạp nháp từ AI (version ${draft.version}, ${draft.answers.length} câu). Kiểm tra rồi bấm Nộp; AI không nộp được.` }) : null,
      h("fieldset", { class: "survey-head" }, h("legend", { textContent: "Thông tin chung" }), h("div", { class: "head-grid" }, header)),
      template.sections.map((section) => h("details", { class: "survey-section", open: true, dataset: { section: section.title } }, h("summary", { textContent: section.title }), section.items.map(itemCard))),
      h("details", { class: "survey-section", open: true, dataset: { section: "rooms" } }, h("summary", { textContent: "BẢNG KÊ CHI TIẾT THIẾT BỊ ĐIỆN & ĐẦU CHỜ THEO TỪNG PHÒNG" }), roomTable()),
      h("div", { class: "survey-actions" }, h("strong", { textContent: "Tổng hợp tiến độ khảo sát" }), progressBox, submit));
  };

  root.onsubmit = async (event) => {
    event.preventDefault();
    if (onSubmit) await onSubmit(buildAnswers(template, state));
  };
  root.replaceChildren(build());
  refresh();
  return state;
}
