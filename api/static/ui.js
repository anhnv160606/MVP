// Logic thuần của frontend (§16.2), không chạm DOM: dùng trong app.js và kiểm thử bằng node.

export const STAGES = ["questionnaire", "devices", "panels", "routing", "sizing", "export"];

export const STAGE_LABELS = {
  questionnaire: "Bảng hỏi",
  devices: "Thiết bị",
  panels: "Tủ & mạch",
  routing: "Đi tuyến",
  sizing: "Tiết diện",
  export: "Xuất",
};

// Nhãn theo docs/agent-flow.md §2.1; màu theo docs/architecture.md §16.2.
export const STATUS_LABELS = {
  not_started: "Chưa làm",
  running: "Đang chạy",
  in_review: "Có bản nháp",
  applying: "Đang ghi IFC",
  approved: "Đã duyệt cuối",
  stale: "Cần cập nhật",
  failed: "Lỗi khi chạy",
};

/** Bảng hỏi và hồ sơ xuất không nằm trong bộ duyệt cuối nên có chữ riêng khi xong. */
export function statusLabel(stage, status) {
  if (status === "approved" && stage === "questionnaire") return "Đã nộp";
  if (status === "approved" && stage === "export") return "Đã xuất";
  return STATUS_LABELS[status] || status;
}

export function statusClass(status) {
  if (status === "applying") return "status-running";
  return STATUS_LABELS[status] ? `status-${status.replace("_", "-")}` : "status-not-started";
}

const BLOCKER_TEXT = {
  no_draft: () => "chưa có bản nháp",
  busy: () => "đang chạy",
  needs_update: () => "cần cập nhật",
  validation_invalid: (s) => `còn ${s.errors} lỗi`,
};

/** Nút Duyệt cuối (docs/agent-flow.md §3.4): bật khi cả bốn bản nháp khớp nhau và không còn lỗi.
 * `resume`: lượt duyệt trước đứt giữa lúc ghi IFC, bấm để chạy tiếp. */
export function finalizeState(view) {
  const bundle = (view && view.bundle) || { stages: [], blockers: [] };
  const approval = view && view.approval;
  if (approval && approval.status === "applying") {
    return { disabled: false, resume: true, reason: "Lượt duyệt trước chưa ghi xong IFC. Bấm để chạy tiếp." };
  }
  if (!bundle.stages.length) return { disabled: true, resume: false, reason: "Chưa có bản nháp" };
  if (bundle.blockers.length) {
    const byStage = Object.fromEntries(bundle.stages.map((s) => [s.stage, s]));
    const parts = bundle.blockers.map((b) => `${STAGE_LABELS[b.stage]} ${BLOCKER_TEXT[b.reason](byStage[b.stage])}`);
    return { disabled: true, resume: false, reason: `Chưa duyệt được: ${parts.join("; ")}` };
  }
  const approved = approval && approval.status === "applied" ? approval.bundle : null;
  if (approved && bundle.stages.every((s) => approved[s.stage] && approved[s.stage].version === s.version)) {
    return { disabled: true, resume: false, reason: "Bản hiện tại đã duyệt cuối" };
  }
  return { disabled: false, resume: false, reason: "" };
}

/** Thân `POST /finalize`: đúng bốn version đang hiện trên màn hình. */
export function finalizeBody(view, requestId, acknowledged) {
  const bundle = Object.fromEntries(
    view.bundle.stages.map(({ stage, plan_id, version, payload_hash }) => [stage, { plan_id, version, payload_hash }]),
  );
  return { request_id: requestId, bundle, acknowledged };
}

export const CONFIRM_LABELS = {
  RISER_UNCONFIRMED: "Trục đứng do engine chọn, kỹ sư chưa xác nhận",
  PLAYBOOK_UNVERIFIED: "Có số liệu playbook chưa được phê duyệt",
};

/** Mã cảnh báo kỹ sư phải tick xác nhận trước khi duyệt cuối. */
export function confirmCodes(view) {
  return [...new Set(((view && view.bundle && view.bundle.stages) || []).flatMap((s) => s.confirm || []))];
}

export const DESIGN_STAGES = ["devices", "panels", "routing", "sizing"];

/** Nút "Cập nhật" (docs/agent-flow.md §4.3). `devices`: đầu vào của thiết bị đã đổi nên phải chạy lại
 * thiết bị trước, các giai đoạn sau cập nhật ở lần bấm kế tiếp. */
export function updateState(view) {
  const stages = ((view && view.bundle && view.bundle.stages) || []).filter((s) => s.needs_update);
  if (!stages.length) return { hidden: true, disabled: true, target: null, text: "", title: "" };
  const statusOf = Object.fromEntries(((view && view.stages) || []).map((s) => [s.stage, s.status]));
  const busy = DESIGN_STAGES.filter((s) => ["running", "applying"].includes(statusOf[s]));
  const devices = stages.some((s) => s.stage === "devices");
  const names = (devices ? ["devices"] : stages.map((s) => s.stage)).map((s) => STAGE_LABELS[s]).join(", ");
  return {
    hidden: false,
    disabled: busy.length > 0,
    target: devices ? "devices" : "all",
    text: devices ? "⟳ Cập nhật Thiết bị" : `⟳ Cập nhật ${stages.length} giai đoạn`,
    title: busy.length
      ? `${busy.map((s) => STAGE_LABELS[s]).join(", ")} đang chạy`
      : `Tính lại phần bị ảnh hưởng ở: ${names}. Chỗ đã khóa được giữ nguyên.`,
  };
}

/** Các dòng của hộp thoại duyệt cuối. */
export function finalizeRows(view) {
  return ((view && view.bundle && view.bundle.stages) || []).map((s) => ({
    label: STAGE_LABELS[s.stage],
    version: s.version ? `v${s.version}` : "—",
    errors: s.errors,
    warnings: s.warnings || 0,
  }));
}

const CHANGE_FIELDS = {
  name: "tên", position_m: "vị trí", mounting_height_m: "cao độ", cable: "cáp", protection: "thiết bị bảo vệ",
  main_protection: "CB tổng", cabinet_catalog_id: "vỏ tủ", length_total_m: "chiều dài", ib_a: "dòng tính toán",
  p_demand_w: "công suất tính toán", p_w: "công suất", power_factor: "cosφ", location: "vị trí tủ", phases: "pha",
  device_ids: "thiết bị của mạch", panel_id: "tủ cấp nguồn", rcd_group_id: "nhóm RCD", stops: "thứ tự thiết bị",
  via_points: "điểm bắt buộc đi qua", path: "đường đi", riser_id: "trục đứng", axis_point_m: "vị trí trục",
  size_label: "cỡ ống/máng", kind: "loại", locked_fields: "khóa", demand_factor: "hệ số nhu cầu", role: "vai trò",
  simultaneity_factor: "hệ số đồng thời", orientation: "hướng", host_id: "tường gắn", space_id: "phòng", storey_id: "tầng",
};
const UNITS = [["_mm2", "mm²"], ["_mm", "mm"], ["_ma", "mA"], ["_va", "VA"], ["_pct", "%"], ["_m", "m"], ["_a", "A"], ["_w", "W"], ["_v", "V"]];

const viNumber = (value) => String(Number(value.toFixed(3))).replace(".", ",");
const isPoint = (v) => v && typeof v === "object" && typeof v.x === "number" && typeof v.y === "number";

function changeValue(path, value) {
  if (value === null || value === undefined || value === "") return "trống";
  if (typeof value === "number") {
    const unit = UNITS.find(([suffix]) => path.endsWith(suffix));
    return unit ? `${viNumber(value)} ${unit[1]}` : viNumber(value);
  }
  if (typeof value === "boolean") return value ? "có" : "không";
  return typeof value === "string" ? value : null;
}

/** Một trường đổi thành chữ; id và danh sách chỉ nêu tên trường vì kỹ sư không đọc được giá trị. */
export function changeText({ path, before, after }) {
  const label = CHANGE_FIELDS[path] || path;
  if (isPoint(before) && isPoint(after)) {
    const moved = Math.hypot(after.x - before.x, after.y - before.y, (after.z || 0) - (before.z || 0));
    return `${label}: dời ${viNumber(moved)} m`;
  }
  const values = [before, after].map((v) => changeValue(path, v));
  if (/_ids?$/.test(path) || values.includes(null)) return `đổi ${label}`;
  return `${label}: ${values[0]} → ${values[1]}`;
}

const CHANGE_KINDS = { added: "thêm mới", removed: "đã xóa", kept_locked: "giữ nguyên vì đã khóa" };
const ACTORS = { engineer: "Bạn", agent: "AI", system: "Hệ thống" };

/** Một đợt trong danh sách thay đổi (§5.2). `undo`: có nút Hoàn tác. */
export function changeSetView(set) {
  const stages = DESIGN_STAGES.filter((s) => set.versions[s]).map((s) => STAGE_LABELS[s]).join(", ");
  const first = Object.values(set.versions).some((v) => v.before === null || v.before === undefined);
  let title = `${ACTORS[set.actor] || set.actor} sửa ${stages}`;
  if (set.basis === "recompute") title = `Tính lại ${stages}`;
  if (set.actor === "agent" && set.basis === "engineer_request") title += " theo yêu cầu";
  if (set.basis === "proposal") title = `Áp dụng đề xuất · ${stages}`;
  if (set.undo_of) title = `Hoàn tác · ${stages}`;
  const lines = set.changes.map((c) => ({
    label: c.label,
    text: [CHANGE_KINDS[c.kind], ...c.fields.map(changeText)].filter(Boolean).join("; "),
    reason: c.reason || "",
    kept: c.kind === "kept_locked",
  }));
  return {
    id: set.change_set_id,
    title,
    time: clock(set.created_at),
    lines,
    quote: set.request_quote ? `“${set.request_quote}”` : "",
    empty: lines.length ? "" : "Kết quả thiết kế không đổi",
    undone: Boolean(set.undone),
    undo: !set.undone && set.basis !== "recompute" && !first,
  };
}

// --- M46: chat (§8) -------------------------------------------------------------------------------

const TOOL_LABELS = {
  pipeline_get_status: "Xem tình trạng",
  draft_get_form: "Xem các trường sửa được",
  design_changes: "Xem các thay đổi gần đây",
  design_recompute: "Cập nhật các giai đoạn cũ",
  design_review: "Rà bản nháp",
  issue_guide: "Tra cách xử lý lỗi",
  room_view: "Nhìn mặt bằng phòng",
  stage_start: "Chạy engine",
  stage_submit: "Nộp bản nháp",
  stage_cancel: "Hủy phiên",
  stage_continue: "Đi tiếp",
  stage_tools_open: "Mở công cụ",
  ask_engineer: "Hỏi kỹ sư",
  answer_directly: "Trả lời thẳng",
  proposal_find: "Tìm đề xuất",
  proposal_present: "Đưa thẻ đề xuất",
  questionnaire_get_template: "Đọc bảng hỏi",
  questionnaire_save_draft: "Lưu nháp bảng hỏi",
  ifc_get_building_summary: "Đọc công trình",
  ifc_get_spaces: "Đọc danh sách phòng",
  ifc_get_placement_context: "Đọc bố trí phòng",
  placement_get_draft: "Đọc bản nháp thiết bị",
  placement_modify_draft: "Sửa thiết bị",
  panel_get_draft: "Đọc bản nháp tủ điện",
  panel_modify_draft: "Sửa tủ điện, mạch",
  panel_place_main: "Đặt tủ tổng",
  routing_get_draft: "Đọc bản nháp tuyến",
  routing_modify_draft: "Sửa tuyến",
  routing_place_riser: "Đặt trục đứng",
  sizing_get_draft: "Đọc bản nháp tiết diện",
  sizing_explain_entity: "Xem cách tính",
  sizing_modify_draft: "Sửa tiết diện, CB",
};

export function toolText(name, stage = null) {
  const label = TOOL_LABELS[name] || name;
  return stage ? `${label} · ${STAGE_LABELS[stage] || stage}` : label;
}

/** Dòng tạm sau khi server cập nhật các giai đoạn cũ (M53); rỗng khi không có gì để nói. */
export function recomputeText({ result, new_errors: found, reviewing }) {
  const next = reviewing ? " Trợ lý đang xem lại." : "";
  if (found && reviewing) return `Sau khi cập nhật: ${found}.${next}`; // không sửa tiếp nữa thì server ghi câu báo vào hội thoại
  if (result === "updated") return "Đã cập nhật các giai đoạn sau.";
  return result === "current" ? "" : `Chưa cập nhật được các giai đoạn sau.${next}`;
}

const REVIEW_RESULTS = { passed: "Đạt", adjusted: "Đã chỉnh", proposed: "Có đề xuất", needs_engineer: "Cần bạn xem" };

/** Danh sách tự rà (M47): mục cần kỹ sư đứng trước, mục đạt gộp phía sau. */
export function reviewCard(review) {
  const order = ["needs_engineer", "proposed", "adjusted", "passed"];
  const rows = [...review.items]
    .sort((a, b) => order.indexOf(a.result) - order.indexOf(b.result))
    .map((item) => ({
      result: item.result,
      label: REVIEW_RESULTS[item.result] || item.result,
      title: item.title,
      note: [item.note, item.result === "passed" ? "" : (item.issues || []).map((i) => i.message ?? i).join("; ")].filter(Boolean).join(" · "),
    }));
  const open = rows.filter((r) => r.result === "needs_engineer" || r.result === "proposed").length;
  const stage = STAGE_LABELS[review.stage] || review.stage;
  return { title: `Đã rà ${stage} v${review.version}: ${rows.length} mục, ${open ? `${open} mục cần bạn xem` : "đạt hết"}`, open: open > 0, rows };
}

/** Việc thật của một lượt, đếm từ kết quả tool server đã lưu chứ không từ lời trợ lý. */
export function turnFacts(rows) {
  const count = (effect) => rows.filter((r) => r.effect === effect).length;
  const reviews = rows.filter((r) => r.role === "review").length;
  const [rooms, reads, cards, edits, runs, failed] = ["room", "read", "card", "edit", "run", "failed"].map(count);
  const parts = [];
  if (rooms) parts.push(`xem ảnh phòng ${rooms} lần`);
  if (reads) parts.push(`đọc dữ liệu ${reads} lần`);
  if (reviews) parts.push(`rà bản nháp ${reviews} lần`);
  if (runs) parts.push(`chạy engine ${runs} lần`);
  if (edits) parts.push(`sửa bản nháp ${edits} lần`);
  if (cards) parts.push(`đưa ${cards} thẻ chờ bạn duyệt`);
  if (failed) parts.push(`${failed} bước không được`);
  if (!parts.length) return "Thực tế lượt này: không đọc dữ liệu thiết kế, không sửa gì";
  if (!edits && !runs) parts.push("không sửa bản nháp");
  return `Thực tế lượt này: ${parts.join(" · ")}`;
}

/** Thêm dòng tổng kết vào cuối mỗi lượt đã xong; lượt đang chạy thì chưa. */
export function withTurnFacts(items, running) {
  const found = [];
  let turn = null;
  const close = () => {
    if (turn && turn.some((r) => r.role === "assistant")) found.push({ at: turn.at(-1).at, role: "facts", text: turnFacts(turn) });
    turn = null;
  };
  for (const item of items) {
    if (item.role === "engineer" || item.role === "event") {
      close();
      turn = [];
    } else if (turn) turn.push(item);
    found.push(item);
  }
  if (!running) close();
  return found;
}

/** Tin nhắn → dòng trong chat; các lời gọi công cụ liền nhau gộp thành một dòng mở ra được. */
export function chatEntries(items) {
  const entries = [];
  for (const item of items) {
    if (item.role === "review") {
      entries.push({ at: item.at, role: "review", ...reviewCard(item.review) });
      continue;
    }
    if (item.role !== "tool") {
      entries.push({ at: item.at, role: item.role, text: item.text });
      continue;
    }
    const last = entries[entries.length - 1];
    const group = last && last.role === "tools" ? last : { at: item.at, role: "tools", rows: [] };
    if (group !== last) entries.push(group);
    group.rows.push({ label: toolText(item.name), ok: item.ok, text: item.text });
    const failed = group.rows.filter((r) => r.ok === false).length;
    group.title = `Đã làm ${group.rows.length} bước${failed ? `, ${failed} bước không được` : ""}`;
  }
  return entries;
}

/** Xen các đợt thay đổi vào giữa tin nhắn theo thời gian. */
export function mergeTimeline(entries, changes) {
  const at = (entry) => Date.parse(entry.at) || 0;
  return [...entries, ...changes]
    .map((entry, order) => ({ entry, order, time: at(entry) }))
    .sort((a, b) => a.time - b.time || a.order - b.order)
    .map(({ entry }) => entry);
}

const kilo = (n) => (n >= 1000 ? `${viNumber(Number((n / 1000).toFixed(n < 10000 ? 1 : 0)))}k` : String(n));

export function tokenText(conversation) {
  if (!conversation) return { text: "", limit: "", title: "", warn: false };
  const { used_tokens: used, token_limit: limit } = conversation;
  return {
    text: `${kilo(used)} / ${kilo(limit)}`,
    limit: kilo(limit),
    title: `Hội thoại này đã dùng ${used} trên trần ${limit} token`,
    warn: used >= limit * 0.8,
  };
}

// --- M58: token và đồng hồ của một lượt (§6.10) ---------------------------------------------------

const CHARS_PER_TOKEN = 2.5; // chỉ để số chạy theo chữ nhận được; xong mỗi lần gọi thì chỉnh về số của lõi

/** `shown` không bao giờ giảm trong lượt; `settled` là phần lõi đã đếm xong. */
export const newMeter = () => ({ shown: 0, settled: 0, input: 0, chars: 0, estimated: false });

const meterTarget = (m) => m.settled + m.input + Math.round(m.chars / CHARS_PER_TOKEN);

export function meterEvent(meter, type, payload) {
  if (type === "model_start") {
    return { ...meter, settled: payload.turn_used || 0, input: payload.input_tokens || 0, chars: 0, estimated: Boolean(payload.estimated) };
  }
  if (type === "text_delta") return { ...meter, chars: meter.chars + payload.text.length };
  if (type === "call_delta") return { ...meter, chars: meter.chars + payload.chars };
  if (type === "retrying") return { ...meter, input: 0, chars: 0 };
  if (type === "usage") {
    // về số thật ngay, để lúc chạy tool số đứng yên; số thật thấp hơn thì giữ số đang hiện
    const settled = payload.turn_used || 0;
    return { ...meter, settled, input: 0, chars: 0, estimated: Boolean(payload.estimated), shown: Math.max(meter.shown, settled) };
  }
  return meter;
}

/** Mỗi giây tiến một nửa quãng còn lại, để đầu vào vừa cộng không nhảy một phát. */
export function meterTick(meter) {
  const gap = meterTarget(meter) - meter.shown;
  return gap <= 0 ? meter : { ...meter, shown: meter.shown + (gap < 50 ? gap : Math.ceil(gap / 2)) };
}

const tokenCount = (n) => (n < 1000 ? String(n) : `${(n / 1000).toFixed(1)}k`);

export function durationText(seconds) {
  const whole = Math.max(0, Math.floor(seconds));
  return whole < 60 ? `${whole}s` : `${Math.floor(whole / 60)}m ${String(whole % 60).padStart(2, "0")}s`;
}

const spentText = (seconds, tokens, rough) => `${durationText(seconds)}${tokens > 0 ? ` · ${rough ? "~" : ""}${tokenCount(tokens)} token` : ""}`;

/** "18s · ~12.4k token"; chưa biết số token (vừa tải lại trang) thì chỉ có thời gian. */
export const meterText = (meter, seconds) => spentText(seconds, meter.shown, meter.estimated || meter.shown !== meter.settled);

/** Dòng còn lại sau lượt gần nhất; rỗng khi lượt đó lưu trước M58 hoặc server chết nên không có tổng. */
export function lastTurnText(conversation) {
  const last = conversation && conversation.last_outcome;
  if (!last || typeof last.duration_s !== "number") return "";
  if (conversation.status !== "idle" && last.status !== conversation.status) return "";
  return spentText(last.duration_s, last.turn_tokens || 0, last.tokens_estimated);
}

const RESUMABLE = new Set(["interrupted", "error", "limit"]);
const RAISE_BY = 100000;

/** Nút nào dùng được. `raiseTo`: trần mới khi hội thoại đã chạm trần. */
export function chatControls({ projectId, data, running, text }) {
  const ready = Boolean(projectId && data && data.configured);
  const conversation = data && data.conversation;
  const last = conversation && conversation.last_outcome;
  const stopped = Boolean(ready && conversation && !running);
  const outOfBudget = Boolean(stopped && last && last.status === "budget");
  const raised = outOfBudget && conversation.token_limit > last.token_limit;
  return {
    inputDisabled: !ready,
    sendDisabled: !ready || running || !text.trim(),
    resume: Boolean(stopped && (conversation.status === "interrupted" || (last && RESUMABLE.has(last.status)) || (outOfBudget && raised))),
    raiseTo: outOfBudget && !raised ? conversation.token_limit + RAISE_BY : 0,
    canRestart: Boolean(stopped),
  };
}

/** Câu hỏi đang chờ kỹ sư (M63), do model đưa ra và server giữ; null khi không có nút nào bấm được. */
export function openQuestion({ data, running }) {
  const found = data && data.configured && !running && data.question;
  return found ? { ...found, key: `${found.conversation_id}:${found.seq}` } : null;
}

// --- M43: thẻ đề xuất (§5.4) ----------------------------------------------------------------------

const METRICS = {
  cable_length_m: ["Chiều dài dây", "m", 1],
  voltage_drop_pct: ["Sụt áp", "%", 2],
  error_count: ["Số lỗi", "", 0],
  warning_count: ["Số cảnh báo", "", 0],
};

const metricValue = (value, [, unit, digits]) =>
  value === null || value === undefined ? "chưa có" : `${viNumber(Number(value.toFixed(digits)))}${unit ? ` ${unit}` : ""}`;

/** Một dòng trước → sau; null khi hiện ra không khác nhau. Mọi số ở đây càng nhỏ càng tốt. */
function metricRow(metric) {
  const kind = METRICS[metric.key];
  if (!kind) return null;
  const before = metricValue(metric.before, kind);
  const after = metricValue(metric.after, kind);
  if (before === after) return null;
  const known = typeof metric.before === "number" && typeof metric.after === "number";
  return {
    label: `${kind[0]} · ${metric.entity_id ? metric.label : metric.key === "voltage_drop_pct" ? "lớn nhất" : "cả hệ thống"}`,
    before,
    after,
    trend: !known ? "" : metric.after < metric.before ? "better" : "worse",
  };
}

/** Thẻ đề xuất: chỉ số của engine; `explanation` là chữ của AI, luôn hiện như chữ thường. */
export function proposalView(proposal, index) {
  const result = proposal.dry_run;
  const others = result.changes.filter((c) => c.cause !== "direct");
  const move = proposal.markers.length > 0;
  // Chọn điểm khác chỉ có nghĩa khi thẻ dời đúng một phần tử bằng x_m, y_m (server cũng kiểm).
  const ops = (proposal.operations || []).flatMap((item) => item.operations);
  const value = ops.length === 1 ? ops[0].value : null;
  const pick = move && (!ops.length || Boolean(value && typeof value === "object" && "x_m" in value && "y_m" in value));
  return {
    id: proposal.proposal_id,
    number: index + 1,
    severity: proposal.problem.severity,
    problem: proposal.problem.message,
    summary: proposal.summary,
    explanation: proposal.explanation || "",
    metrics: result.metrics.map(metricRow).filter(Boolean),
    resolved: result.resolved_issues.length,
    warnings: result.new_issues.map((i) => i.message),
    others: others.length ? `Tính lại theo: ${others.length} phần tử khác` : "",
    move,
    pick,
  };
}

/** Câu báo sau khi quyết định; `tone`: ok | warn. `asked`: accept | keep | alternative. */
export function decisionNotice(asked, decision) {
  const reasons = (decision.reasons || []).map((i) => i.message).join("; ");
  if (decision.result === "applied") return { tone: "ok", text: "Đã áp dụng và tính lại. Hoàn tác được ở mục Thay đổi." };
  if (decision.result === "kept") return { tone: "ok", text: "Đã giữ nguyên. Không hỏi lại tới khi tình hình đổi." };
  if (decision.result === "outdated") {
    return { tone: "warn", text: `Đề xuất không còn áp dụng được${reasons ? `: ${reasons}` : ""}. Chưa đổi gì.` };
  }
  if (decision.result === "not_possible") return { tone: "warn", text: reasons || "Không đặt được ở điểm này." };
  return asked === "alternative"
    ? { tone: "ok", text: "Đã tính cho vị trí bạn chọn. Xem số mới rồi bấm Đồng ý." }
    : { tone: "warn", text: "Bản nháp đã đổi nên kết quả khác trước. Chưa áp dụng: xem số mới rồi quyết định lại." };
}

/** Tìm và đồng ý đều cần bộ bản nháp khớp nhau, không stage nào đang chạy. */
export function proposalGate(view) {
  const stages = (view && view.stages) || [];
  const of = (name) => stages.find((s) => s.stage === name) || {};
  if (!of("panels").draft_version) return "Cần có phương án tủ và mạch trước.";
  if (stages.some((s) => DESIGN_STAGES.includes(s.stage) && ["running", "applying"].includes(s.status))) {
    return "Có giai đoạn đang chạy.";
  }
  return updateState(view).hidden ? "" : "Bấm Cập nhật trước.";
}

/** Thông báo stale của một stage (stale_reason từ stage_states), null nếu không stale. */
export function staleNotice(stage) {
  if (!stage || stage.status !== "stale") return null;
  const reason = stage.stale_reason || {};
  const names = { ...STAGE_LABELS, model: "Mô hình IFC", playbook: "Playbook" };
  const source = reason.changed_stage ? ` vì ${names[reason.changed_stage] || reason.changed_stage} đã đổi` : "";
  if (stage.stage === "export") return `Hồ sơ xuất cũ hơn bộ đã duyệt${source}. Bấm Xuất để tạo lại.`;
  return `${STAGE_LABELS[stage.stage] || stage.stage}: cần cập nhật${source}.`;
}

const SECTION_ENTITY = {
  devices: ["device", "device_id"],
  panels: ["panel", "panel_id"],
  circuits: ["circuit", "circuit_id"],
  rcd_groups: ["rcd_group", "rcd_group_id"],
  feeders: ["feeder", "feeder_id"],
  routes: ["route", "route_id"],
  lines: ["line", "owner_id"],
  panel_selections: ["panel", "panel_id"],
  containment_sizings: ["containment", "containment_id"],
};

/** (entity_type, entity_id) của một dòng trong section draft. */
export function entityOf(section, item) {
  const [type, key] = SECTION_ENTITY[section] || [String(section || "").replace(/s$/, ""), null];
  let id = key && item ? item[key] : undefined;
  if (id === undefined && item) {
    const idKey = Object.keys(item).find((k) => k.endsWith("_id"));
    id = idKey ? item[idKey] : undefined;
  }
  return { entity_type: type, entity_id: id === undefined ? "" : String(id) };
}

/** Trạng thái thay đổi theo thực thể: diff (new/affected/removed) + issue LOCK_CONFLICT (ưu tiên). */
export function changeStatusMap(draft) {
  const map = new Map();
  const mapping = { added: "new", modified: "affected", removed: "removed" };
  for (const change of (draft && draft.diff && draft.diff.changes) || []) {
    map.set(`${change.entity_type}:${change.entity_id}`, mapping[change.change] || change.change);
  }
  for (const issue of (draft && draft.validation && draft.validation.issues) || []) {
    if (issue.code === "LOCK_CONFLICT" && issue.entity_id) {
      map.set(`${issue.entity_type || ""}:${issue.entity_id}`, "lock_conflict");
      map.set(`*:${issue.entity_id}`, "lock_conflict");
    }
  }
  return map;
}

/** Một dòng bảng review: id, trạng thái thay đổi, khóa. */
export function rowView(section, item, changes) {
  const { entity_type, entity_id } = entityOf(section, item);
  const status =
    changes.get(`*:${entity_id}`) || changes.get(`${entity_type}:${entity_id}`) || "";
  const lockedFields = (item && item.meta && item.meta.locked_fields) || [];
  return { entity_type, entity_id, status, locked: lockedFields.length > 0, lockedFields };
}

export function parseValue(text) {
  const trimmed = String(text).trim();
  if (trimmed === "") return "";
  try {
    return JSON.parse(trimmed);
  } catch {
    return trimmed;
  }
}

/** Bảng của bản nháp có form sửa (§8.3.1, M11); `remove`: xóa được. Thiết bị có luồng riêng trên mặt bằng. */
export const FORM_SECTIONS = {
  panels: { panels: { remove: true }, circuits: { remove: true }, rcd_groups: {} },
  routing: { routes: {}, containments: {} },
  sizing: { lines: {}, panel_selections: {}, containment_sizings: {} },
};

/** Thao tác cho một dòng: {edit, remove}; tủ tổng không xóa được. */
export function sectionActions(stage, section, item) {
  const found = (FORM_SECTIONS[stage] || {})[section];
  if (!found) return { edit: false, remove: false };
  return { edit: true, remove: Boolean(found.remove) && !(section === "panels" && item && item.role === "main") };
}

/** Câu cảnh báo trước khi xóa tủ hoặc mạch: nói rõ mạch, thiết bị đi đâu. */
export function removalNote(entityType, item, data) {
  if (entityType === "panel") {
    const feeders = data.feeders || [];
    const own = feeders.find((f) => f.downstream_panel_id === item.panel_id);
    const source = (data.panels || []).find((p) => p.panel_id === (own && own.upstream_panel_id)) || mainPanelOf(data.panels);
    const circuits = (data.circuits || []).filter((c) => c.panel_id === item.panel_id).length;
    const children = feeders.filter((f) => f.upstream_panel_id === item.panel_id).length;
    const moved = [`${circuits} mạch`, children ? `${children} tủ con` : ""].filter(Boolean).join(" và ");
    return `${moved} chuyển về ${source ? source.name : "tủ cấp nguồn"}. Chạy lại giai đoạn có thể dựng lại tủ này tùy kiểu tủ.`;
  }
  const devices = (item.device_ids || []).length;
  if (!devices) return "Mạch này không có thiết bị.";
  return `${devices} thiết bị trở thành chưa gán mạch: phải gán lại hoặc chạy lại giai đoạn trước khi duyệt.`;
}

export function groupIssues(issues) {
  const groups = { error: [], warning: [], info: [] };
  for (const issue of issues || []) (groups[issue.severity] || groups.info).push(issue);
  return groups;
}

/** Một dòng nhật ký từ PipelineEvent. */
export function describeEvent(event) {
  const p = event.payload || {};
  switch (event.type) {
    case "message":
      return `Hệ thống: ${p.text || ""}`;
    case "tool_start":
      return `→ gọi tool ${p.name}`;
    case "tool_result":
      return `← ${p.name}: ${(p.result && p.result.status) || "?"} (${(p.result && p.result.issues) || 0} issue)`;
    case "stage_status":
      return `Stage ${p.stage || ""} → ${STATUS_LABELS[p.status] || p.status}`;
    case "error":
      return `Lỗi: ${p.code || "?"}${p.message ? ` — ${p.message}` : ""}`;
    case "state_changed":
      return "Có thay đổi mới: đã tải lại";
    case "done":
      return `Hoàn tất (${STATUS_LABELS[p.status] || p.status || ""})`;
    default:
      return `${event.type}: ${JSON.stringify(p)}`;
  }
}

/** Subprotocol mang token cho WebSocket (trình duyệt không đặt được header). */
export function tokenProtocol(token) {
  const bytes = new TextEncoder().encode(token);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return `volt-token.${btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")}`;
}

// Trường hiển thị trước trong cột "Nội dung" (nếu có); các trường còn lại theo thứ tự gốc.
const PRIORITY_FIELDS = ["ifc_class", "name", "kind", "device_type", "load_class", "p_w", "space_id", "host_id"];

/** Danh sách [trường, giá trị dạng chuỗi] cho cột "Nội dung": bỏ meta và id thực thể, trường quan trọng lên đầu. */
export function contentFields(section, item) {
  if (!item) return [];
  const { entity_id } = entityOf(section, item);
  const keys = Object.keys(item).filter(
    (k) => k !== "meta" && !(k.endsWith("_id") && String(item[k]) === entity_id),
  );
  const rank = (k) => {
    const i = PRIORITY_FIELDS.indexOf(k);
    return i === -1 ? PRIORITY_FIELDS.length : i;
  };
  keys.sort((a, b) => rank(a) - rank(b));
  return keys.map((k) => {
    const v = item[k];
    return [k, typeof v === "string" ? v : JSON.stringify(v)];
  });
}


// --- Mặt bằng 2D theo tầng (logic thuần, dùng trong plan.js) ----------------------------------

/** Nhãn ký hiệu thiết bị trên mặt bằng. */
export const SYMBOL_LABELS = {
  outlet: "Ổ cắm",
  light: "Đèn",
  switch: "Công tắc",
  junction_box: "Hộp nối",
  appliance: "Thiết bị tiêu thụ",
  isolator: "Cầu dao cách ly",
  panel: "Tủ điện",
  cable: "Cáp / máng",
  earth: "Nối đất",
  lightning: "Chống sét",
  other: "Thiết bị điện",
};

const IFC_SYMBOL = [
  ["IfcOutlet", "outlet"],
  ["IfcLightFixture", "light"],
  ["IfcLamp", "light"],
  ["IfcSwitchingDevice", "switch"],
  ["IfcElectricDistributionBoard", "panel"],
  ["IfcJunctionBox", "junction_box"],
  ["IfcElectricAppliance", "appliance"],
  ["IfcProtectiveDevice", "isolator"],
  ["IfcCableSegment", "cable"],
  ["IfcCableFitting", "cable"],
  ["IfcCableCarrierSegment", "cable"],
  ["IfcCableCarrierFitting", "cable"],
];

/** Loại ký hiệu: ưu tiên device_type của draft, sau đó lớp IFC (cả lớp con như IfcLightFixtureType…). */
export function symbolKind(source) {
  if (source && source.layer === "grounding") return "earth";
  if (source && source.layer === "lightning") return "lightning";
  const deviceType = source && source.device_type;
  if (deviceType && SYMBOL_LABELS[deviceType]) return deviceType;
  const ifcClass = String((source && (source.ifc_class || source.type || source.category)) || "");
  const hit = IFC_SYMBOL.find(([cls]) => ifcClass === cls || ifcClass.startsWith(cls));
  return hit ? hit[1] : "other";
}

/** Tên thiết bị (F042, backend gán khi lưu draft); draft cũ chưa có tên thì dùng nhãn loại. */
export function deviceName(item) {
  return (item && item.name) || SYMBOL_LABELS[symbolKind(item)];
}

/**
 * Lớp mặt bằng (thứ tự hiển thị chip). `off`: tắt sẵn; `role`: lớp riêng của tầng 1 (`ground`) /
 * tầng mái (`roof`), luôn hiện chip ở tầng đó kể cả khi IFC không có dữ liệu; `always`: luôn hiện.
 * Khóa lớp của phần tử IFC đến từ backend (`layer`, `ifc_engine/floor_plan.py::layer_of()`).
 */
export const PLAN_LAYERS = [
  { key: "slab", label: "Sàn / mái" },
  { key: "covering", label: "Trần / ốp", off: true },
  { key: "space", label: "Phòng" },
  { key: "wall", label: "Tường / cột" },
  { key: "window", label: "Cửa sổ" },
  { key: "door", label: "Cửa đi" },
  { key: "stair", label: "Cầu thang" },
  { key: "rail", label: "Lan can" },
  { key: "structure", label: "Dầm / kết cấu" },
  { key: "furniture", label: "Đồ rời" },
  { key: "sanitary", label: "Thiết bị vệ sinh" },
  { key: "kitchen", label: "Bếp" },
  { key: "plant", label: "Cây / trang trí" },
  { key: "equipment", label: "Thiết bị (TV, tủ lạnh…)" },
  { key: "other", label: "Khác" },
  { key: "label", label: "Nhãn phòng", always: true },
  { key: "lighting", label: "Chiếu sáng", always: true },
  { key: "ifcelec", label: "Thiết bị điện IFC" },
  { key: "devices", label: "Thiết bị điện (draft)", always: true },
  { key: "panels", label: "Tủ điện", always: true },
  { key: "routes", label: "Tuyến cáp", always: true },
  { key: "circuits", label: "Phân mạch", always: true },
  { key: "containments", label: "Ống / máng", always: true },
  { key: "grounding", label: "Nối đất", role: "ground" },
  { key: "lightning", label: "Chống sét", role: "roof" },
];
const LAYER_KEYS = new Set(PLAN_LAYERS.map((l) => l.key));

/** Lớp IFC kiến trúc theo lớp IFC (cache mặt bằng cũ chưa có trường `layer`). */
const LEGACY_LAYER = {
  IfcSpace: "space", IfcWall: "wall", IfcCurtainWall: "wall", IfcColumn: "wall", IfcWindow: "window",
  IfcDoor: "door", IfcStair: "stair", IfcStairFlight: "stair", IfcRailing: "rail",
};

/** Lớp của một phần tử IFC trên mặt bằng; lớp lạ → "other". */
export function elementLayer(rec) {
  const layer = rec && rec.layer;
  if (layer && LAYER_KEYS.has(layer)) return layer;
  if (rec && rec.electrical) return symbolKind(rec) === "light" ? "lighting" : "ifcelec";
  return LEGACY_LAYER[rec && rec.category] || "other";
}

/** Lớp của thiết bị draft: đèn → "lighting", còn lại → "devices". */
export function deviceLayer(item) {
  return symbolKind(item) === "light" ? "lighting" : "devices";
}

/**
 * Chip lớp của một tầng: [{key, label, count, empty}] theo thứ tự PLAN_LAYERS.
 * Hiện lớp có phần tử, lớp `always`, và lớp `role` khớp vai trò tầng (empty=true khi 0 phần tử).
 * `overlay` = kết quả planOverlay() của tầng (đếm thiết bị/tủ/tuyến draft).
 */
export function storeyLayers(storey, overlay) {
  const counts = new Map();
  const add = (key, n = 1) => counts.set(key, (counts.get(key) || 0) + n);
  const ov = overlay || {};
  const hidden = ov.hiddenIfcGuids || new Set();
  for (const rec of (storey && storey.elements) || []) {
    if (rec.electrical && hidden.has(rec.guid)) continue;
    add(elementLayer(rec));
  }
  for (const d of ov.devices || []) add(deviceLayer(d.item || d));
  add("panels", (ov.panels || []).length);
  add("routes", (ov.routes || []).length + (ov.risers || []).length);
  add("containments", (ov.containments || []).length);
  add("circuits", (ov.circuits || []).length); // M21: sơ đồ phân mạch của tầng (circuitSchematic)
  add("label", 0);
  const role = storey && storey.role;
  return PLAN_LAYERS.filter((l) => counts.get(l.key) || l.always || (l.role && l.role === role)).map((l) => ({
    key: l.key,
    label: l.label,
    count: counts.get(l.key) || 0,
    empty: Boolean(l.role) && !counts.get(l.key),
  }));
}

/** Lớp tắt sẵn khi mở mặt bằng. */
export function defaultHiddenLayers() {
  return new Set(PLAN_LAYERS.filter((l) => l.off).map((l) => l.key));
}

// --- Nội thất và chế độ hiển thị (M17) ----------------------------------------------------------

/** Lớp nội thất, thiết bị có nét chi tiết (`ifc_engine/floor_plan.py::LINE_LAYERS`). */
export const FURNISHING_LAYERS = ["furniture", "sanitary", "kitchen", "plant", "equipment"];
/** Lớp hệ điện: thiết bị, tủ, tuyến, nối đất, chống sét. */
export const ELECTRIC_LAYERS = [
  "lighting", "ifcelec", "devices", "panels", "routes", "circuits", "containments", "grounding", "lightning",
];
export const DEFAULT_PLAN_MODE = "design";
/** `design` là mặc định (nội thất xám nhạt); nút "Kiến trúc" bật/tắt `architecture` (nội thất đủ nét, ẩn hệ điện). */
export const PLAN_MODES = [
  { key: "architecture", hide: ELECTRIC_LAYERS },
  { key: "design", hide: [] },
];

/** Chế độ hợp lệ; giá trị lạ (localStorage cũ) → mặc định. */
export function planMode(key) {
  return PLAN_MODES.some((m) => m.key === key) ? key : DEFAULT_PLAN_MODE;
}

/** Lớp bị ẩn khi vừa chọn chế độ; sau đó người dùng bật tắt từng chip. */
export function modeHiddenLayers(key) {
  const mode = PLAN_MODES.find((m) => m.key === planMode(key));
  return new Set([...defaultHiddenLayers(), ...mode.hide]);
}

/** Thứ tự vẽ trong một tầng: món thấp trước để món cao che món thấp (mặt bàn che mặt ghế). */
export function drawSequence(elements) {
  const top = (rec) => (FURNISHING_LAYERS.includes(elementLayer(rec)) ? (rec.z_level ?? -Infinity) : -Infinity);
  return [...(elements || [])].sort((a, b) => {
    const [x, y] = [top(a), top(b)];
    return x === y ? 0 : x - y;
  });
}

/** Cỡ tối thiểu trên màn hình (px) để hiện nét chi tiết; món nhiều nét cần phóng to hơn. */
export function detailMinPx(lines) {
  const points = (lines || []).reduce((n, line) => n + line.length, 0);
  return Math.min(40, Math.max(24, Math.sqrt(points)));
}

/** Thu nhỏ thì ẩn nét chi tiết, còn đường bao. `sizeM`: cạnh dài của món đồ; `pxPerM`: tỉ lệ đang xem. */
export function showsDetail(sizeM, minPx, pxPerM) {
  return sizeM * pxPerM >= minPx;
}

// --- Bố cục: kéo đổi độ rộng / thu gọn hai cột bên ---------------------------------------------

export const SIDEBAR_LIMITS = { min: 180, max: 640, collapse: 120, share: 0.45 };
/** Cột phải là chat (M61): rộng tới 70% cửa sổ, phần chừa cho mặt bằng do `fitLayout` lo. */
export const CHAT_LIMITS = { min: 180, max: Infinity, collapse: 120, share: 0.7 };
export const PLAN_MIN = 320; // px luôn chừa cho mặt bằng
const INFO_MAX = 380; // chat thu gọn mà đang xem phần tử: cột phải chỉ có khung thông tin
const GUTTERS = 40; // hai thanh chia và lề của .layout

/**
 * Độ rộng mới khi kéo thanh chia: cột trái tăng theo dx, cột phải giảm theo dx.
 * Kéo hẹp hơn `collapse` px → `{collapsed: true}`; không vượt quá tỉ lệ `share` của cửa sổ.
 */
export function dragSidebarWidth(side, startWidth, dx, viewportWidth, limits = side === "left" ? SIDEBAR_LIMITS : CHAT_LIMITS) {
  const raw = side === "left" ? startWidth + dx : startWidth - dx;
  if (raw < limits.collapse) return { width: startWidth, collapsed: true };
  const max = Math.max(limits.min, Math.min(limits.max, Math.floor((viewportWidth || Infinity) * limits.share)));
  return { width: Math.round(Math.min(max, Math.max(limits.min, raw))), collapsed: false };
}

/**
 * Độ rộng hiển thị của hai cột trong cửa sổ hiện tại; không sửa độ rộng đã lưu, nên mở rộng cửa sổ là trở lại
 * như cũ. `info`: đang có thông tin phần tử hoặc form, phải hiện cả khi chat thu gọn.
 */
export function fitLayout(state, viewportWidth, info = false) {
  const room = viewportWidth - GUTTERS - PLAN_MIN;
  const clamp = (want, limits, space) =>
    Math.max(limits.min, Math.min(want, limits.max, Math.floor(viewportWidth * limits.share), space));
  const infoOnly = state.rightCollapsed && info;
  const showRight = !state.rightCollapsed || info;
  const leftCap = viewportWidth <= 1000 ? 230 : Infinity; // khớp styles.css
  const left = state.leftCollapsed ? 0 : clamp(Math.min(state.left, leftCap), SIDEBAR_LIMITS, room - (showRight ? CHAT_LIMITS.min : 0));
  const right = showRight ? clamp(infoOnly ? Math.min(state.right, INFO_MAX) : state.right, CHAT_LIMITS, room - left) : 0;
  return { left, right, infoOnly };
}

/** Đọc trạng thái bố cục đã lưu (JSON hỏng/thiếu → mặc định). */
export function parseLayoutState(text) {
  const fallback = { left: 270, right: 340, leftCollapsed: false, rightCollapsed: false };
  try {
    const s = JSON.parse(text || "null");
    if (!s || typeof s !== "object") return fallback;
    const num = (v, d, limits) => (Number.isFinite(v) ? Math.min(limits.max, Math.max(limits.min, v)) : d);
    return {
      left: num(s.left, fallback.left, SIDEBAR_LIMITS),
      right: num(s.right, fallback.right, CHAT_LIMITS),
      leftCollapsed: Boolean(s.leftCollapsed),
      rightCollapsed: Boolean(s.rightCollapsed),
    };
  } catch {
    return fallback;
  }
}

/** Tool lưu/sửa draft của các stage có thể hiện trên mặt bằng. */
export const OVERLAY_TOOLS = new Set([
  "placement_save_draft",
  "placement_modify_draft",
  "panel_save_draft",
  "panel_modify_draft",
  "routing_save_draft",
  "routing_modify_draft",
]);

/** Sự kiện WebSocket làm mặt bằng tải lại overlay (host/engine vừa lưu draft, stage đổi trạng thái…). */
export function isOverlayEvent(event) {
  if (!event || event.replayed) return false;
  if (event.type === "tool_result") return OVERLAY_TOOLS.has((event.payload || {}).name);
  return ["done", "stage_status", "state_changed"].includes(event.type);
}

const EPS = 1e-6;
const changeOf = (changes, type, id) =>
  (changes && (changes.get(`*:${id}`) || changes.get(`${type}:${id}`))) || "";
const lockedOf = (item) => ((item && item.meta && item.meta.locked_fields) || []).length > 0;

/**
 * Overlay của một tầng từ draft mới nhất: thiết bị (devices), tủ (panels), tuyến cáp (routing).
 * `data` = {devices, panels, routes, containments, risers, changes: {devices, panels, routing}}.
 * `hiddenIfcGuids`: GlobalId thiết bị draft (đã ghi vào IFC sau khi duyệt) → không vẽ trùng từ IFC.
 */
export function planOverlay(storeyId, data) {
  const d = data || {};
  const changes = d.changes || {};
  const devices = (d.devices || [])
    .filter((item) => item.storey_id === storeyId && item.position_m)
    .map((item) => ({
      id: item.device_id,
      kind: symbolKind(item),
      x: item.position_m.x,
      y: item.position_m.y,
      z: item.position_m.z,
      status: changeOf(changes.devices, "device", item.device_id),
      locked: lockedOf(item),
      item,
    }));
  const panels = (d.panels || [])
    .filter((item) => item.storey_id === storeyId && item.location && item.location.position_m)
    .map((item) => ({
      id: item.panel_id,
      kind: "panel",
      x: item.location.position_m.x,
      y: item.location.position_m.y,
      z: item.location.position_m.z,
      yaw: (item.location.orientation && item.location.orientation.yaw_deg) || 0,
      status: changeOf(changes.panels, "panel", item.panel_id),
      locked: lockedOf(item),
      item,
    }));
  const routes = [];
  for (const route of d.routes || []) {
    const lines = [];
    const verticals = [];
    for (const seg of route.segments || []) {
      if (seg.storey_id !== storeyId) continue;
      const { start: a, end: b } = seg;
      if (Math.abs(a.x - b.x) < EPS && Math.abs(a.y - b.y) < EPS) verticals.push({ x: a.x, y: a.y, segment: seg });
      else lines.push({ x1: a.x, y1: a.y, x2: b.x, y2: b.y, segment: seg });
    }
    if (lines.length || verticals.length) {
      routes.push({
        id: route.route_id,
        owner_type: route.owner_type,
        lines,
        verticals,
        status: changeOf(changes.routing, "route", route.route_id),
        locked: lockedOf(route),
        item: route,
      });
    }
  }
  const containments = (d.containments || [])
    .filter((c) => c.storey_id === storeyId && (c.path || []).length > 1)
    .map((c) => ({ id: c.containment_id, points: c.path.map((p) => [p.x, p.y]), item: c }));
  const risers = (d.risers || [])
    .filter((r) => (r.storey_ids || []).includes(storeyId) && r.axis_point_m)
    .map((r) => ({ id: r.riser_id, x: r.axis_point_m.x, y: r.axis_point_m.y, locked: riserLocked(d.routes, r.riser_id), item: r }));
  // M23: ứng viên trục engine gợi ý (chưa được chọn) — kỹ sư bấm để chọn và khóa
  const chosen = new Set(risers.map((r) => r.id));
  const riserCandidates = (d.riser_candidates || [])
    .map((r, rank) => ({ r, rank }))
    .filter(({ r }) => (r.storey_ids || []).includes(storeyId) && r.axis_point_m && !chosen.has(r.riser_id))
    .map(({ r, rank }) => ({ id: r.riser_id, x: r.axis_point_m.x, y: r.axis_point_m.y, rank: rank + 1, item: r }));
  const hiddenIfcGuids = new Set((d.devices || []).map((item) => item.ifc_global_id).filter(Boolean));
  const circuits = circuitSchematic(storeyId, d); // M21: sơ đồ phân mạch (chỉ để xem)
  return { devices, panels, routes, containments, risers, riserCandidates, circuits, hiddenIfcGuids };
}

/** Mọi tuyến (feeder, mạch nhánh qua tầng) đi qua trục `riserId` đã được kỹ sư khóa `riser_id` (M23); khóa của AI chưa tính là xác nhận (M25). */
export function riserLocked(routes, riserId) {
  const through = (routes || []).filter((r) => r.riser_id === riserId);
  return through.length > 0 && through.every((r) => {
    const meta = r.meta || {};
    return (meta.locked_fields || []).includes("riser_id") && !(meta.agent_locked_fields || []).includes("riser_id");
  });
}

/**
 * Thao tác chọn và khóa trục `riserId` (M23): đặt `riser_id` cho mọi route feeder nối hai tủ khác tầng và
 * mọi mạch nhánh qua tầng (mạch đang có `riser_id`).
 * Sửa bởi kỹ sư → backend tự khóa trường `riser_id`, lần chạy lại engine giữ nguyên trục này.
 */
export function riserLockOps(routes, panels, riserId) {
  const storeyOf = new Map((panels || []).map((p) => [p.panel_id, p.storey_id]));
  return (routes || [])
    .filter((r) => {
      if (r.owner_type !== "feeder") return Boolean(r.riser_id);
      const up = storeyOf.get(r.from_panel_id);
      const down = storeyOf.get((r.stops || [])[0]);
      return up !== undefined && down !== undefined && up !== down;
    })
    .map((r) => ({
      op: "set", entity_type: "route", entity_id: r.route_id, path: "riser_id", value: riserId,
      reason: "Kỹ sư chọn và khóa trục đứng trên mặt bằng",
    }));
}

/** Trục kỹ sư tự đặt trong bản nháp (M24), nhiều nhất một. */
export function placedRiserOf(risers) {
  return (risers || []).find((r) => r.kind === "engineer") || null;
}

/** Thân yêu cầu `POST stages/routing/riser` từ điểm kỹ sư bấm (tọa độ thế giới, mét). */
export function riserRequest(point, draftVersion, dryRun) {
  return { x_m: round4(point.x), y_m: round4(point.y), expected_version: draftVersion, dry_run: Boolean(dryRun) };
}

const oneDecimal = (v) => v.toFixed(1).replace(".", ",");

/** Kết quả kiểm tra điểm đặt trục: đạt (kèm chiều dài cáp mới so với hiện tại, cảnh báo) hoặc lý do không đạt. */
export function riserVerdict(check) {
  if (!check.fits) {
    const message = (check.problem && check.problem.message) || "vị trí không đạt";
    return { ok: false, text: `Không đặt được: ${message}.`, warnings: [] };
  }
  const now = check.current_feeder_length_m;
  const next = check.feeder_length_m;
  let text = `Đặt được. Cáp trục dài ${oneDecimal(next)} m`;
  if (typeof now === "number") {
    const diff = next - now;
    text += Math.abs(diff) < 0.05
      ? ", bằng hiện tại."
      : `, ${diff < 0 ? "ngắn" : "dài"} hơn hiện tại ${oneDecimal(Math.abs(diff))} m (đang là ${oneDecimal(now)} m).`;
  } else text += "; hiện chưa có tuyến cáp trục.";
  if (check.moved_m >= 0.01) text += ` Trục đã dời ${Math.round(check.moved_m * 100)} cm khỏi điểm bấm để tránh tường, dầm hoặc cột.`;
  return { ok: true, text, warnings: (check.warnings || []).map((w) => `Lưu ý: ${w}.`) };
}

/**
 * Từng cáp qua `riserId`: feeder kèm khoảng cách thẳng giữa hai tủ, mạch nhánh qua tầng chỉ có chiều dài
 * (chỉ để kỹ sư so, không có ngưỡng). `nameOf(route)` trả tên mạch.
 */
export function riserCables(routes, panels, riserId, nameOf = (r) => r.owner_id) {
  const byId = new Map((panels || []).filter((p) => p.location && p.location.position_m).map((p) => [p.panel_id, p]));
  return (routes || [])
    .filter((r) => r.riser_id === riserId)
    .map((r) => {
      if (r.owner_type === "circuit") return { label: `Mạch ${nameOf(r)}`, text: `${oneDecimal(r.length_total_m)} m` };
      const up = byId.get(r.from_panel_id);
      const down = byId.get((r.stops || [])[0]);
      if (!up || !down) return null;
      const [a, b] = [up.location.position_m, down.location.position_m];
      return {
        label: `Cáp ${up.name} → ${down.name}`,
        text: `${oneDecimal(r.length_total_m)} m (hai tủ cách nhau ${oneDecimal(Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z))} m đường thẳng)`,
      };
    })
    .filter(Boolean);
}

const round4 = (v) => Math.round(v * 10000) / 10000;

/** Stage chứa thực thể kéo thả được trên mặt bằng. */
export const DRAG_STAGE = { device: "devices", panel: "panels", route: "routing" };

/**
 * Thao tác `draft/operations` khi kỹ sư kéo thả: thiết bị → `position_m`, tủ → `location.position_m`
 * (giữ cao độ z), tuyến mạch nhánh → thêm một điểm `via_points` (backend đi lại tuyến).
 */
export function dragOperation(kind, item, point, reason) {
  const text = String(reason || "").trim() || "Kéo thả trên mặt bằng";
  if (kind === "device") {
    const z = item.position_m.z;
    return { op: "set", entity_type: "device", entity_id: item.device_id, path: "position_m",
      value: { x: round4(point.x), y: round4(point.y), z }, reason: text };
  }
  if (kind === "panel") {
    const z = item.location.position_m.z;
    return { op: "set", entity_type: "panel", entity_id: item.panel_id, path: "location.position_m",
      value: { x: round4(point.x), y: round4(point.y), z }, reason: text };
  }
  if (kind === "route") {
    if (item.owner_type !== "circuit") throw new Error("Chỉ tuyến mạch nhánh nhận điểm đi qua (via_points)");
    const via = [...(item.via_points || []), { x: round4(point.x), y: round4(point.y), z: round4(point.z) }];
    return { op: "set", entity_type: "route", entity_id: item.route_id, path: "via_points", value: via, reason: text };
  }
  throw new Error(`Không kéo thả được ${kind}`);
}

/** Điểm (x, y) nằm trong vòng đa giác [[x, y], ...] (ray casting). */
function inRing(ring, x, y) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Phòng (IfcSpace của bản ghi floor-plan) chứa điểm (x, y) trên một tầng; null nếu không có (F046). */
export function spaceAt(storey, x, y) {
  for (const rec of (storey && storey.elements) || []) {
    if (rec.type !== "IfcSpace" && rec.layer !== "space") continue;
    for (const poly of rec.geometry || []) {
      if (inRing(poly.exterior, x, y) && !(poly.holes || []).some((h) => inRing(h, x, y))) return rec;
    }
  }
  return null;
}

// --- Form thêm/sửa phần tử, Undo/Redo (§8.3.1, §8.3.2, F047) ------------------------------------

const sameValue = (a, b) => {
  const norm = (v) => (v === undefined || v === "" ? null : v);
  return JSON.stringify(norm(a)) === JSON.stringify(norm(b));
};

/** Giá trị một ô nhập (chuỗi) → kiểu của trường; số nhận cả dấu phẩy thập phân. Sai → Error. */
export function parseFieldValue(field, raw) {
  if (field.kind === "bool") return Boolean(raw);
  if (["multiselect", "order", "points"].includes(field.kind)) return [...raw];
  if (field.kind === "select") {
    if (raw === "" || raw === null || raw === undefined) return null;
    const option = field.options[Number(raw)];
    return option ? option.value : null;
  }
  const text = String(raw ?? "").trim();
  if (text === "") return null;
  if (field.kind !== "number") return text;
  const number = Number(text.replace(",", "."));
  if (!Number.isFinite(number)) throw new Error(`${field.label}: "${text}" không phải là số`);
  return number;
}

/** Lỗi nhập thấy được ngay ở form (backend vẫn kiểm tra lại): [{key, message}]. */
export function fieldErrors(fields, values) {
  const errors = [];
  for (const field of fields) {
    const value = values[field.key];
    const empty = value === null || value === undefined || value === "";
    const unit = field.unit ? ` ${field.unit}` : "";
    if (empty) {
      if (field.required) errors.push({ key: field.key, message: `${field.label}: không được để trống` });
    } else if (field.kind === "points") {
      value.forEach((p, i) => {
        if (![p.x, p.y].every(Number.isFinite)) errors.push({ key: field.key, message: `${field.label} ${i + 1}: cần X và Y là số` });
      });
    } else if (field.kind === "number") {
      if (field.minimum !== null && field.minimum !== undefined && value < field.minimum)
        errors.push({ key: field.key, message: `${field.label}: tối thiểu ${field.minimum}${unit}` });
      if (field.maximum !== null && field.maximum !== undefined && value > field.maximum)
        errors.push({ key: field.key, message: `${field.label}: tối đa ${field.maximum}${unit}` });
    }
  }
  return errors;
}

// Backend tự suy khi bắt vào tường: chỉ gửi khi kỹ sư tự nhập, nếu không sẽ ghim nhầm tường/góc cũ.
// Số thứ tự mạch đổi theo tủ cũng do backend đề xuất.
const DERIVED_KEYS = new Set(["host_id", "yaw_deg", "number"]);

/**
 * Giá trị gửi đi của form. Sửa (`original` có): chỉ trường khác giá trị gốc. Thêm (`original` = null):
 * loại, phòng, x, y và các trường kỹ sư đã chạm vào; trường còn lại để backend lấy từ playbook.
 */
export function formChanges(fields, original, values, touched) {
  const out = {};
  for (const { key, readonly } of fields) {
    if (readonly) continue;
    const always = !original && ["device_type", "space_id", "x_m", "y_m"].includes(key);
    const changed = original && !DERIVED_KEYS.has(key) ? !sameValue(values[key], original[key]) : touched.has(key);
    if (always || changed) out[key] = values[key] ?? null;
  }
  return out;
}

/** Thao tác `draft/operations` của form: thêm (`entityId` null) hoặc sửa phần tử. */
export function formOperation(entityType, entityId, values, reason) {
  const text = String(reason || "").trim();
  if (entityId) {
    return { op: "set", entity_type: entityType, entity_id: entityId, path: "form", value: values,
      reason: text || "Kỹ sư sửa thông tin" };
  }
  if (entityType === "device" && !values.space_id) throw new Error("Bấm vào bên trong một phòng để đặt thiết bị");
  return { op: "add", entity_type: entityType, value: values, reason: text || "Kỹ sư thêm mới" };
}

/** Đổi chỗ phần tử `index` của danh sách `list` sang trái (-1) hoặc phải (+1); ngoài biên thì giữ nguyên. */
export function moveItem(list, index, step) {
  const to = index + step;
  if (to < 0 || to >= list.length) return list;
  const out = [...list];
  [out[index], out[to]] = [out[to], out[index]];
  return out;
}

export function removeOperation(entityType, entityId, reason) {
  return { op: "remove", entity_type: entityType, entity_id: entityId,
    reason: String(reason || "").trim() || "Kỹ sư xóa" };
}

/** Trạng thái nút Undo/Redo theo draft (`history` của GET draft) và trạng thái stage. */
export function historyState(draft, stageStatus) {
  const history = (draft && draft.history) || {};
  const open = isEditable(stageStatus);
  return {
    undo: { disabled: !open || !history.undo_version, count: history.undo_count || 0 },
    redo: { disabled: !open || !history.redo_version, count: history.redo_count || 0 },
  };
}

/** Phím tắt: "undo" (Ctrl+Z), "redo" (Ctrl+Y, Ctrl+Shift+Z) hoặc null; bỏ qua khi đang gõ chữ. */
export function historyKey(event) {
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return null;
  const target = event.target || {};
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName || "") || target.isContentEditable) return null;
  const key = String(event.key || "").toLowerCase();
  if (key === "z") return event.shiftKey ? "redo" : "undo";
  return key === "y" && !event.shiftKey ? "redo" : null;
}

/** Stage có bản nháp và không bận thì sửa được, kể cả khi cần cập nhật hoặc đã duyệt cuối. */
export const isEditable = (stageStatus) => ["in_review", "stale", "approved", "failed"].includes(stageStatus);

/** Vì sao chưa sửa được draft của stage, null nếu sửa được. */
export function editBlock(stageStatus) {
  if (isEditable(stageStatus)) return null;
  if (stageStatus === "running") return { text: "Giai đoạn đang chạy, chờ chạy xong rồi sửa." };
  if (stageStatus === "applying") return { text: "Đang ghi IFC của bộ đã duyệt, chờ xong rồi sửa." };
  return { text: "Chưa có bản nháp để sửa." };
}

/** Mạch chứa một thiết bị (từ draft panels), null nếu chưa phân mạch. */
export function circuitOfDevice(circuits, deviceId) {
  return (circuits || []).find((c) => (c.device_ids || []).includes(deviceId)) || null;
}

export const fmtPoint = (p) =>
  p ? [p.x, p.y, p.z].map((v) => (typeof v === "number" ? v.toFixed(3) : "?")).join(", ") + " m" : "—";

// --- M20: tủ tổng do kỹ sư đặt, kiểu tủ chọn trước khi chạy ------------------------------------

export const PANEL_TREE_MODES = [
  { value: "auto", label: "Tự động", title: "Engine chọn một tủ hay mỗi tầng một tủ theo ngưỡng trong playbook" },
  { value: "single", label: "Một tủ", title: "Mọi mạch về tủ tổng" },
  { value: "per_storey", label: "Mỗi tầng một tủ", title: "Mỗi tầng có tải có tủ riêng" },
];

export const MOUNTING_LABELS = { recessed: "Lắp âm", surface: "Lắp nổi" };

/** Tủ tổng đã đặt trong draft panels, null nếu chưa có. */
export function mainPanelOf(panels) {
  return (panels || []).find((p) => p.role === "main" && p.location) || null;
}

/** Nút Chạy: stage panels cần tủ tổng trước (engine không tự chọn chỗ tủ tổng). */
export function runGate(stage, mainPanel) {
  if (stage === "panels" && !mainPanel) {
    return { disabled: true, reason: "Hãy đặt tủ tổng trước: bấm “Đặt tủ tổng” trên mặt bằng rồi bấm sát mặt tường." };
  }
  return { disabled: false, reason: "" };
}

/** Thân yêu cầu `run`; chỉ stage panels mang kiểu tủ (giá trị lạ → "auto"). */
export function runBody(stage, treeMode) {
  const body = { message: `Chạy stage ${stage}` };
  if (stage === "panels") {
    body.panel_tree_mode = PANEL_TREE_MODES.some((m) => m.value === treeMode) ? treeMode : "auto";
  }
  return body;
}

/** Thân yêu cầu `POST stages/panels/main-panel` từ điểm kỹ sư bấm (tọa độ thế giới, mét). */
export function mainPanelRequest(storeyId, point, mounting, draftVersion, dryRun) {
  return {
    storey_id: storeyId,
    x_m: round4(point.x),
    y_m: round4(point.y),
    mounting: mounting === "surface" ? "surface" : "recessed",
    expected_version: draftVersion || null,
    dry_run: Boolean(dryRun),
  };
}

const metres = (v) => v.toFixed(2).replace(".", ",");

/** Kết quả kiểm tra một điểm: vừa (xanh) hoặc không vừa kèm lý do và số cm thiếu (đỏ, vẫn lưu được). */
export function mainPanelVerdict(check) {
  const size = check.envelope_m ? ` cỡ ${metres(check.envelope_m.width_m)} × ${metres(check.envelope_m.height_m)} m` : "";
  const mounting = (MOUNTING_LABELS[check.location && check.location.mounting] || "").toLowerCase();
  if (check.fits) return { ok: true, text: `Vừa chỗ: tủ ${mounting}${size}.` };
  const problem = check.problem || {};
  return {
    ok: false,
    text: `Không vừa: ${problem.message || "vị trí không đạt"}. Vẫn lưu được; engine giữ nguyên chỗ này và báo trong bản nháp.`,
  };
}

/** Tủ tổng đã dời sau lượt chạy gần nhất (issue `main_panel_moved` của validator). */
export function mainPanelMoved(draft) {
  const issues = (draft && draft.validation && draft.validation.issues) || [];
  return issues.some((i) => i.data && i.data.check === "main_panel_moved");
}

/** Nhãn kiểu tủ của lượt chạy (`payload.basis.tree_mode`). */
export function treeModeLabel(value) {
  const mode = PANEL_TREE_MODES.find((m) => m.value === value);
  return mode ? mode.label : value || "";
}

// --- M21: lớp phân mạch trên mặt bằng, tab SLD ---------------------------------------------------

/** Màu hiển thị của mạch (chỉ để phân biệt trên màn hình, không phải giá trị kỹ thuật). */
export const CIRCUIT_COLORS = [
  "#ef5350", "#42a5f5", "#66bb6a", "#ffa726", "#ab47bc", "#26c6da", "#d4e157", "#ec407a",
  "#8d6e63", "#5c6bc0", "#9ccc65", "#ffca28", "#26a69a", "#7e57c2", "#ff7043", "#78909c",
];
const ARC_BULGE = 0.25; // độ cong của cung nối: lệch vuông góc 25 % độ dài đoạn

const byText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

/** Thứ tự mạch dùng chung cho màu và danh sách: theo tên tủ, số mạch, id. */
export function sortedCircuits(circuits, panels) {
  const name = new Map((panels || []).map((p) => [p.panel_id, p.name || p.panel_id]));
  return [...(circuits || [])].sort(
    (a, b) =>
      byText(name.get(a.panel_id) || a.panel_id, name.get(b.panel_id) || b.panel_id) ||
      (a.number || 0) - (b.number || 0) ||
      byText(a.circuit_id, b.circuit_id),
  );
}

/** Nhãn ngắn của mạch trên mặt bằng: "TĐ-T1/C3". */
export function circuitLabel(circuit, panels) {
  const panel = (panels || []).find((p) => p.panel_id === circuit.panel_id);
  return `${panel ? panel.name : circuit.panel_id}/C${circuit.number}`;
}

function arc(a, b) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy);
  const mx = (a.x + b.x) / 2;
  const my = (a.y + b.y) / 2;
  if (len < 1e-9) return { x1: a.x, y1: a.y, x2: b.x, y2: b.y, cx: mx, cy: my };
  // pháp tuyến bên trái hướng a→b; quy về một phía cố định để các cung cùng cong một kiểu
  let nx = -dy / len;
  let ny = dx / len;
  if (ny < 0 || (ny === 0 && nx < 0)) {
    nx = -nx;
    ny = -ny;
  }
  return { x1: a.x, y1: a.y, x2: b.x, y2: b.y, cx: mx + nx * len * ARC_BULGE, cy: my + ny * len * ARC_BULGE };
}

/** Chuỗi láng giềng gần nhất từ `start` (điểm tham chiếu); hòa khoảng cách → theo id. Tất định. */
function chainOrder(points, start) {
  const left = [...points].sort((a, b) => byText(a.id, b.id));
  if (!left.length) return [];
  const out = [];
  let cur = start;
  if (!cur) cur = left[0];
  while (left.length) {
    let best = 0;
    let bestD = Infinity;
    left.forEach((p, i) => {
      const d = Math.hypot(p.x - cur.x, p.y - cur.y);
      if (d < bestD - 1e-9) {
        best = i;
        bestD = d;
      }
    });
    cur = left.splice(best, 1)[0];
    out.push(cur);
  }
  return out;
}

/**
 * Sơ đồ phân mạch của một tầng (chỉ để xem, không phải tuyến cáp): mỗi mạch có thiết bị ở tầng này →
 * {circuit_id, item, color, label, device_ids, segments[{x1,y1,x2,y2,cx,cy}], homeRun, offStorey, anchor}.
 * Thiết bị nối theo chuỗi gần nhất bắt đầu từ thiết bị gần tủ nhất; `homeRun` = cung từ thiết bị đầu
 * mạch về tủ khi tủ cùng tầng, ngược lại `offStorey` = tên tủ ở tầng khác.
 */
export function circuitSchematic(storeyId, data) {
  const d = data || {};
  const panels = d.panels || [];
  const pos = new Map();
  for (const dev of d.devices || []) {
    if (dev.storey_id === storeyId && dev.position_m) pos.set(dev.device_id, dev.position_m);
  }
  const out = [];
  sortedCircuits(d.circuits, panels).forEach((c, index) => {
    const points = (c.device_ids || []).filter((id) => pos.has(id)).map((id) => ({ id, x: pos.get(id).x, y: pos.get(id).y }));
    if (!points.length) return;
    const panel = panels.find((p) => p.panel_id === c.panel_id);
    const ploc = panel && panel.location && panel.location.position_m;
    const pp = ploc ? { x: ploc.x, y: ploc.y } : null;
    const order = chainOrder(points, pp);
    const segments = [];
    for (let i = 1; i < order.length; i++) segments.push(arc(order[i - 1], order[i]));
    const sameStorey = Boolean(pp && panel.storey_id === storeyId);
    out.push({
      circuit_id: c.circuit_id,
      item: c,
      color: CIRCUIT_COLORS[index % CIRCUIT_COLORS.length],
      label: circuitLabel(c, panels),
      device_ids: order.map((p) => p.id),
      points: order.map((p) => ({ id: p.id, x: p.x, y: p.y })),
      segments,
      homeRun: sameStorey ? arc(order[0], pp) : null,
      offStorey: sameStorey ? null : panel ? panel.name : c.panel_id,
      anchor: { x: order[0].x, y: order[0].y },
    });
  });
  return out;
}

const dash = (v) => (v === null || v === undefined || v === "" ? "—" : v);
const num = (v, digits) => (typeof v === "number" && Number.isFinite(v) ? v.toFixed(digits) : "—");

/** Dòng bảng thông tin mạch (chỉ đọc) theo nhóm: [[tiêu đề nhóm, [[nhãn, giá trị]…]]…]. */
export function circuitInfoSections(circuit, data) {
  const d = data || {};
  const panel = (d.panels || []).find((p) => p.panel_id === circuit.panel_id);
  const rcd = circuit.rcd_group_id ? (d.rcd_groups || []).find((g) => g.rcd_group_id === circuit.rcd_group_id) : null;
  const kw = (w) => (typeof w === "number" && Number.isFinite(w) ? `${(w / 1000).toFixed(2)} kW` : "—");
  const rcdText = !circuit.rcd_group_id
    ? "không"
    : rcd
      ? `${rcd.name}${rcd.required_idn_ma ? ` · IΔn ${rcd.required_idn_ma} mA` : ""}${rcd.required_type ? ` · loại ${rcd.required_type}` : ""}`
      : circuit.rcd_group_id;
  return [
    ["Mạch", [
      ["Tủ", panel ? panel.name : circuit.panel_id],
      ["Tên mạch", circuit.name],
      ["Nhóm mạch", dash(circuit.circuit_group)],
      ["Kiểu", dash(circuit.kind)],
      ["Mạch riêng", circuit.dedicated ? "có" : "không"],
      ["Pha", (circuit.phases || []).join(", ") || "—"],
      ["Số thiết bị", (circuit.device_ids || []).length],
    ]],
    ["Tải", [
      ["Công suất đặt", kw(circuit.p_installed_w)],
      ["Hệ số nhu cầu", num(circuit.demand_factor, 2)],
      ["Công suất tính toán", kw(circuit.p_demand_w)],
      ["Hệ số công suất", num(circuit.power_factor, 2)],
      ["Dòng Ib", typeof circuit.ib_a === "number" ? `${circuit.ib_a.toFixed(1)} A` : "—"],
    ]],
    ["Bảo vệ & cáp", [
      ["Chống dòng rò (RCD)", rcdText],
      ["CB", "— (chờ stage Tiết diện)"],
      ["Cáp", "— (chờ stage Tiết diện)"],
    ]],
  ];
}

// Link sâu của review_url (M02, M07): "?project=<uuid>&stage=<stage>&version=<n>" → mở đúng
// project, stage và cho biết bản nháp của link. Giá trị lạ bị bỏ qua; link không mang token.
export function deepLink(search) {
  const params = new URLSearchParams(search || "");
  const project = params.get("project");
  if (!project || !/^[0-9a-fA-F-]{36}$/.test(project)) return null;
  const stage = params.get("stage");
  const raw = params.get("version");
  const version = raw && /^[1-9][0-9]{0,8}$/.test(raw) ? Number(raw) : null;
  return { project, stage: STAGES.includes(stage) ? stage : null, version };
}

/**
 * Dải thông báo của link review (M07). `info` = dòng stage trong `GET /projects/{id}`.
 * Bản nháp hiện tại khác version của link (có sửa sau khi nộp) thì nói rõ.
 */
export function linkNotice(link, info) {
  if (!link || !link.stage || !link.version) return null;
  const label = STAGE_LABELS[link.stage];
  const current = info && info.draft_version;
  if (!current || current === link.version) return `Mở từ chat: ${label} · bản nháp v${link.version}.`;
  return `Link từ chat trỏ tới ${label} v${link.version}; bản nháp hiện tại là v${current} (đã sửa sau khi nộp).`;
}

/** Giờ:phút địa phương của thời điểm ISO (rỗng nếu không đọc được). */
function clock(iso) {
  const date = new Date(iso || "");
  if (Number.isNaN(date.getTime())) return "";
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

/**
 * Phiên host đang mở (M02, M07): mỗi phiên một dòng chữ + stage để nút "Hủy phiên" gọi
 * `POST /projects/{id}/stages/{stage}/cancel` (đường hủy phiên của M02).
 */
export function sessionNotices(view) {
  return ((view && view.sessions) || []).map((session) => {
    const since = clock(session.opened_at);
    return {
      stage: session.stage,
      text:
        `Phiên ${STAGE_LABELS[session.stage] || session.stage} đang mở trong chat${since ? ` (từ ${since})` : ""}. ` +
        "Chat đã bỏ dở thì bấm Hủy phiên: stage về trạng thái trước, bản nháp đã lưu vẫn giữ.",
    };
  });
}

// --- M60: tab Dev, đọc prompt và tool (§6.10) ------------------------------------------------

const plain = (text) => text.normalize("NFC").toLowerCase();
const sizeText = (part) => `${part.chars.toLocaleString("en-US")} ký tự · ~${part.tokens.toLocaleString("en-US")} token`;

/** Các nhóm của tab Dev: {title, note, items: [{title, size, text, params}]}. `query` rỗng là hiện hết. */
export function devGroups(view, query = "") {
  const wanted = plain(query.trim());
  const part = (p) => ({ title: p.title, size: sizeText(p), text: p.text, params: "" });
  const groups = [
    ["System prompt", "gửi ở mọi lần gọi", view.system.map(part)],
    ["Tool", "gửi ở mọi lần gọi", view.tools.map((t) => ({
      title: t.name, size: sizeText(t), text: t.description, params: JSON.stringify(t.parameters, null, 2),
    }))],
    ["Lời nhắc giữa lượt", "chỉ gửi khi cần", view.reminders.map(part)],
    ["Hướng dẫn theo mã lỗi", "chỉ gửi mã vừa phát sinh", view.guides.map(part)],
  ];
  const sources = [view.system, view.tools, view.reminders, view.guides];
  return groups.map(([title, note, items], n) => {
    const tokens = sources[n].reduce((sum, p) => sum + p.tokens, 0);
    const shown = items.filter((i) => !wanted || plain([i.title, i.text, i.params].join("\n")).includes(wanted));
    const count = wanted ? `${shown.length}/${items.length}` : String(items.length);
    return { title, note: `${count} mục · ~${tokens.toLocaleString("en-US")} token · ${note}`, items: shown };
  });
}
