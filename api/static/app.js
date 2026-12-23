// Frontend tối giản (§16.2): một trang, gọi API §16.1, nhận sự kiện qua WebSocket.
import {
  STAGES,
  STAGE_LABELS,
  PANEL_TREE_MODES,
  STATUS_LABELS,
  approveConfirmText,
  approveState,
  attentionGroups,
  changeStatusMap,
  deepLink,
  contentFields,
  describeEvent,
  groupIssues,
  historyKey,
  historyState,
  isOverlayEvent,
  linkNotice,
  mainPanelMoved,
  parseValue,
  rowView,
  runBody,
  runGate,
  sectionActions,
  sessionNotices,
  staleNotice,
  statusClass,
  tokenProtocol,
  treeModeLabel,
} from "./ui.js";
import { initLayout } from "./layout.js";
import { renderSurvey, submitNotice, submittedFromContext } from "./questionnaire.js";
import { createPlan } from "./plan.js";
import { createViewer3d } from "./viewer3d.js";
import { createSldView } from "./sld.js";

const PAGE = 50;
const HIDDEN_SECTIONS = new Set(["removed_ids", "rationale", "engine_notes"]);
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...children) => {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of children) node.append(child);
  return node;
};

const state = {
  projectId: null,
  view: null,
  stage: "devices",
  draft: null,
  section: null,
  offset: 0,
  items: [],
  socket: null,
  lastSeq: {},
  link: null, // review_url đã mở trang (M07): {project, stage, version}
  formDirty: false, // kỹ sư đang sửa form bảng hỏi: thay đổi từ chat không ghi đè
};

// --- HTTP ------------------------------------------------------------------------------------

function token() {
  return $("token").value.trim();
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (token()) headers.Authorization = `Bearer ${token()}`;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.json);
  }
  const response = await fetch(path, { ...options, headers });
  if (options.raw) return response;
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const error = (body && body.error) || { code: `HTTP_${response.status}`, message: "" };
    const err = new Error(`${error.code}: ${error.message}`);
    err.status = response.status;
    err.code = error.code;
    throw err;
  }
  return body;
}

function report(error) {
  log({ type: "error", payload: { code: error.message } });
}

// --- 5. Mặt bằng 2D + tab giữa ---------------------------------------------------------------

initLayout();
// Sửa trên mặt bằng → chọn luôn giai đoạn vừa sửa để nút Hoàn tác/Làm lại, Duyệt áp dụng cho nó.
const plan = createPlan({
  api,
  report,
  onEdited: (stage) => {
    selectStage(stage);
    return refresh();
  },
  onReopen: (stage) => {
    selectStage(stage);
    reopenStage().catch(report);
  },
  onOverlay: () => {
    renderRunGate();
    sld.invalidate(state.projectId).catch(report);
    return viewer.updateOverlay().catch(report);
  },
});
const viewer = createViewer3d({ api, report, getScene: plan.getScene });
// M21: tab SLD — bấm phần tử → thông tin ở cột phải, nút "Xem trên mặt bằng" chuyển tab và tô sáng.
const sld = createSldView({
  api,
  report,
  getData: () => ({ ...plan.getScene(), draft: plan.panelsDraft() }),
  onSelect: (kind, ref) =>
    plan.showEntity(kind, ref, () => {
      showView("plan-view");
      plan.focus(kind, ref);
    }),
});

function selectStage(stage) {
  if (state.stage === stage) return;
  state.stage = stage;
  state.section = null;
  state.offset = 0;
}

function showView(id) {
  for (const button of document.querySelectorAll(".view-tabs [data-view]")) {
    const on = button.dataset.view === id;
    button.classList.toggle("on", on);
    $(button.dataset.view).hidden = !on;
  }
  if (id === "plan-view") plan.fit();
  viewer.show(id === "view-3d").catch(report);
  if (id === "sld-view") sld.show().catch(report);
  else sld.hide();
}
for (const button of document.querySelectorAll(".view-tabs [data-view]")) {
  button.addEventListener("click", () => showView(button.dataset.view));
}

// --- 1. Project ------------------------------------------------------------------------------

async function loadProjects() {
  const list = $("project-list");
  list.replaceChildren();
  const { items } = await api("/projects");
  for (const project of items) {
    const li = el("li", { textContent: `${project.name} · ${project.phase || ""}` });
    if (project.project_id === state.projectId) li.classList.add("active");
    li.addEventListener("click", () => selectProject(project.project_id).catch(report));
    list.append(li);
  }
}

for (const kind of ["input", "change"]) {
  $("questionnaire-form").addEventListener(kind, () => { state.formDirty = true; });
}

$("create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button[type=submit]");
  if (button.disabled) return; // đang tải lên: bấm thêm không tạo project trùng
  const form = new FormData(event.target);
  button.disabled = true;
  button.textContent = "Đang tải IFC lên và đọc file… (file lớn mất vài phút)";
  try {
    const created = await api("/projects", { method: "POST", body: form });
    event.target.reset();
    await loadProjects();
    await selectProject(created.project_id);
  } catch (error) {
    report(error);
  } finally {
    button.disabled = false;
    button.textContent = "Tạo project";
  }
});

async function selectProject(projectId) {
  if (state.link && state.link.project !== projectId) state.link = null;
  state.projectId = projectId;
  state.lastSeq = {};
  state.formDirty = false;
  $("event-log").replaceChildren();
  $("submit-banner").hidden = true;
  connectEvents();
  plan.load(projectId).catch(report);
  await refresh();
  await loadProjects();
}

// --- 2. Tiến trình ---------------------------------------------------------------------------

function stageInfo(stage) {
  return state.view && state.view.stages.find((s) => s.stage === stage);
}

async function refresh(options = {}) {
  if (!state.projectId) return;
  state.view = await api(`/projects/${state.projectId}`);
  viewer.load(state.projectId, state.view.model_revision);
  $("project-title").textContent = `${state.view.name} · ${state.view.phase}`;
  renderStageBar();
  await renderQuestionnaire(options);
  await loadDraft();
  await loadProposals();
  await loadArtifacts();
  plan.scheduleReload();
}

function renderStageBar() {
  // M07: kỹ sư sửa bằng lời trong chat, sửa chính xác trên mặt bằng (bỏ ô gửi lời của vòng lặp cũ).
  $("tree-mode-box").hidden = state.stage !== "panels";
  plan.setStage(state.stage);
  renderRunGate();
  const bar = $("stage-bar");
  bar.replaceChildren();
  const notices = [];
  for (const stage of STAGES) {
    const info = stageInfo(stage) || { status: "not_started" };
    const version = info.approved_version ? ` · v${info.approved_version}` : "";
    const li = el("li", {
      className: `${statusClass(info.status)}${stage === state.stage ? " selected" : ""}`,
      textContent: `${STAGE_LABELS[stage]} — ${STATUS_LABELS[info.status] || info.status}${version}`,
      tabIndex: 0,
    });
    li.dataset.stage = stage;
    li.dataset.status = info.status;
    li.addEventListener("click", () => {
      if (stage === "questionnaire") showView("review-view");
      selectStage(stage);
      refresh().catch(report);
    });
    bar.append(li);
    const notice = staleNotice({ ...info, stage });
    if (notice) notices.push(notice);
  }
  $("stale-banner").hidden = notices.length === 0;
  $("stale-banner").textContent = notices.join(" ");
  renderSessions();
  const link = state.link && linkNotice(state.link, stageInfo(state.link.stage));
  $("link-banner").hidden = !link;
  $("link-banner").textContent = link || "";
  const lastError = state.view.last_error;
  // V13: đóng phiên không có bản nháp mới (AI chỉ đọc) không phải lỗi → thông báo nhạt, không ô đỏ
  const quiet = lastError && lastError.code === "NO_DRAFT_SAVED";
  $("last-error").hidden = !lastError;
  $("last-error").className = `banner ${quiet ? "info" : "error"}`;
  $("last-error").textContent = !lastError
    ? ""
    : quiet
      ? `Phiên ${STAGE_LABELS[lastError.stage] || lastError.stage || ""} đã đóng, không có bản nháp mới (không phải lỗi).`
      : `Lỗi gần nhất: ${lastError.code} (${lastError.stage || ""})${lastError.message ? ` — ${lastError.message}` : ""}`;
}

// M07: phiên host đang mở + nút Hủy phiên (đi qua POST .../cancel → cancel_session của M02).
function renderSessions() {
  const box = $("session-banner");
  box.replaceChildren();
  const sessions = sessionNotices(state.view);
  box.hidden = sessions.length === 0;
  for (const session of sessions) {
    const cancel = el("button", { type: "button", textContent: "Hủy phiên" });
    cancel.addEventListener("click", async () => {
      if (!confirm(`Hủy phiên ${STAGE_LABELS[session.stage]} đang mở trong chat?`)) return;
      try {
        await api(`/projects/${state.projectId}/stages/${session.stage}/cancel`, { method: "POST" });
        await refresh();
      } catch (error) {
        report(error);
      }
    });
    box.append(el("div", { className: "banner info session" }, el("span", { textContent: session.text }), cancel));
  }
}

async function stageAction(action, body = {}) {
  if (!state.projectId) return;
  const result = await api(`/projects/${state.projectId}/stages/${state.stage}/${action}`, {
    method: "POST",
    json: body,
  });
  if (result && result.run_id) log({ type: "message", payload: { text: `Bắt đầu lượt chạy ${result.run_id}` } });
  await refresh();
}

// M20: kiểu tủ chọn trước khi chạy; stage panels cần tủ tổng do kỹ sư đặt.
for (const mode of PANEL_TREE_MODES) {
  $("panel-tree-mode").append(el("option", { value: mode.value, textContent: mode.label, title: mode.title }));
}
function renderRunGate() {
  const { disabled, reason } = runGate(state.stage, plan.mainPanel());
  $("btn-run").disabled = disabled;
  $("btn-run").title = reason;
  $("run-hint").hidden = !disabled;
  $("run-hint").textContent = reason;
}
$("btn-run").addEventListener("click", () =>
  stageAction("run", runBody(state.stage, $("panel-tree-mode").value)).catch(report),
);
async function reopenStage() {
  const reason = prompt(
    `Mở lại ${STAGE_LABELS[state.stage]} để sửa? Các giai đoạn phía sau sẽ cần đối soát lại.\nLý do mở lại:`,
    "Kỹ sư chỉnh sửa",
  );
  if (reason === null) return; // bấm Hủy
  await stageAction("reopen", { reason });
}
$("btn-reopen").addEventListener("click", () => reopenStage().catch(report));

// --- Hoàn tác / Làm lại (§8.3.2) --------------------------------------------------------------

let restoring = false;

function renderHistory() {
  const { undo, redo } = historyState(state.draft, (stageInfo(state.stage) || {}).status);
  for (const [id, item, label, keys] of [
    ["btn-undo", undo, "Hoàn tác", "Ctrl+Z"],
    ["btn-redo", redo, "Làm lại", "Ctrl+Y"],
  ]) {
    $(id).disabled = restoring || item.disabled;
    $(id).title = `${label} thao tác sửa ở ${STAGE_LABELS[state.stage]} (${keys}) · còn ${item.count}`;
  }
}

async function restoreDraft(direction) {
  const button = $(direction === "undo" ? "btn-undo" : "btn-redo");
  if (button.disabled || restoring || plan.isEditing()) return;
  restoring = true;
  renderHistory();
  try {
    await api(`/projects/${state.projectId}/stages/${state.stage}/draft/${direction}`, {
      method: "POST",
      json: { expected_version: state.draft.version },
    });
    await refresh();
  } finally {
    restoring = false;
    renderHistory();
  }
}
$("btn-undo").addEventListener("click", () => restoreDraft("undo").catch(report));
$("btn-redo").addEventListener("click", () => restoreDraft("redo").catch(report));
window.addEventListener("keydown", (event) => {
  const direction = historyKey(event);
  if (!direction) return;
  event.preventDefault();
  restoreDraft(direction).catch(report);
});
$("btn-reconcile").addEventListener("click", () => stageAction("reconcile", { mode: "partial" }).catch(report));
$("btn-cancel").addEventListener("click", () => stageAction("cancel").catch(report));
$("btn-export").addEventListener("click", async () => {
  try {
    await api(`/projects/${state.projectId}/export`, { method: "POST" });
    state.stage = "export";
    await refresh();
  } catch (error) {
    report(error);
  }
});

// --- Bảng hỏi --------------------------------------------------------------------------------

async function renderQuestionnaire({ remote = false } = {}) {
  const panel = $("questionnaire");
  panel.hidden = state.stage !== "questionnaire";
  if (panel.hidden) return;
  const form = $("questionnaire-form");
  if (remote && state.formDirty) {
    // AI vừa lưu nháp trong khi kỹ sư đang sửa form: không ghi đè phần đang gõ.
    const banner = $("submit-banner");
    banner.className = "banner info";
    banner.textContent = "AI vừa lưu thêm câu trả lời vào nháp bảng hỏi. Bạn đang sửa form nên trang chưa tải lại; nộp hoặc nhấn F5 để xem bản mới.";
    banner.hidden = false;
    return;
  }
  // V16: lần đầu đọc mẫu bảng hỏi từ IFC lớn mất lâu → nói rõ đang tải, không để trống
  form.replaceChildren(el("p", { className: "muted", textContent: "Đang tải bảng hỏi từ file IFC… File lớn có thể mất 1–2 phút ở lần mở đầu." }));
  const { data: template } = await api(`/projects/${state.projectId}/questionnaire/template`);
  form.replaceChildren();
  if (template.mode === "survey") {
    // Phiếu khảo sát (§9.4): điền sẵn từ IFC; lần nộp lại mở bản đã nộp gần nhất.
    let submitted = null;
    if (template.current_revision) {
      try {
        const context = await api(`/projects/${state.projectId}/questionnaire/load-context`);
        submitted = submittedFromContext(context.data);
      } catch (error) {
        console.warn("Không tải được bảng hỏi đã nộp", error);
      }
    }
    // M04: nháp host AI điền qua chat (chỉ khi lưu sau lần nộp mới nhất, trên đúng IFC hiện tại).
    let draft = null;
    try {
      const found = await api(`/projects/${state.projectId}/questionnaire/draft?model_revision=${encodeURIComponent(template.model_revision)}`);
      if (found.current) draft = found.data;
    } catch (error) {
      console.warn("Không tải được nháp bảng hỏi", error);
    }
    state.formDirty = false;
    renderSurvey(form, template, {
      submitted,
      draft,
      onSubmit: async (answers) => {
        try {
          const result = await api(`/projects/${state.projectId}/questionnaire/submit`, {
            method: "POST",
            json: {
              model_revision: template.model_revision,
              expected_revision: template.current_revision || null,
              answers,
            },
          });
          const notice = submitNotice(result);
          const banner = $("submit-banner");
          banner.className = `banner ${notice.warn ? "warn" : "info"}`;
          banner.style.whiteSpace = "pre-line";
          banner.textContent = notice.text;
          banner.hidden = false;
          await refresh();
        } catch (error) {
          // L2: lỗi nộp hiện ngay trên đầu trang (trước đây chỉ ở Nhật ký cuối trang)
          const banner = $("submit-banner");
          banner.className = "banner error";
          banner.style.whiteSpace = "pre-line";
          banner.textContent = `Chưa nộp được bảng hỏi: ${error.message}`;
          banner.hidden = false;
          banner.scrollIntoView({ block: "nearest" });
          report(error);
        }
      },
    });
    return;
  }
  const rooms = new Map();
  try {
    for (const room of await api(`/projects/${state.projectId}/rooms`)) rooms.set(room.space_id, room);
  } catch (error) {
    console.warn("Không tải được tên phòng", error);
  }
  const groupOf = new Map(template.room_groups.flatMap((g) => g.space_ids.map((id) => [id, g.space_type])));
  const scopeLabel = (scopeId) => {
    const room = rooms.get(scopeId);
    if (!room) return scopeId;
    const name = room.long_name && room.long_name !== room.name ? `${room.name} – ${room.long_name}` : room.name;
    const type = groupOf.get(scopeId);
    return [room.storey_name, name, type && `(${type})`].filter(Boolean).join(" · ");
  };
  const scopes = {
    building: [null],
    room_group: template.room_groups.map((g) => g.group_id),
    room: template.room_groups.flatMap((g) => g.space_ids),
  };
  for (const question of template.questions) {
    for (const scopeId of scopes[question.scope] || [null]) {
      const name = JSON.stringify([question.question_id, scopeId]);
      let input;
      if (question.options.length) {
        input = el("select", { name }, el("option", { value: "", textContent: "—" }));
        for (const option of question.options) input.append(el("option", { value: option, textContent: option }));
      } else {
        input = el("input", {
          name,
          placeholder: question.question_id.startsWith("load.") ? '{"count": 1, "p_w": 100}' : question.answer_type,
        });
      }
      const label = `${question.text}${scopeId ? ` — ${scopeLabel(scopeId)}` : ""}${question.required ? " *" : ""}`;
      form.append(el("label", {}, label, input));
    }
  }
  form.append(el("button", { type: "submit", textContent: "Nộp bảng hỏi" }));
  form.onsubmit = async (event) => {
    event.preventDefault();
    const answers = [];
    for (const [key, raw] of new FormData(form).entries()) {
      if (String(raw).trim() === "") continue;
      const [questionId, scopeId] = JSON.parse(key);
      answers.push({ question_id: questionId, scope_id: scopeId, value: parseValue(raw) });
    }
    try {
      await api(`/projects/${state.projectId}/questionnaire/submit`, {
        method: "POST",
        json: {
          model_revision: template.model_revision,
          expected_revision: template.current_revision || null,
          answers,
        },
      });
      await refresh();
    } catch (error) {
      report(error);
    }
  };
}

// --- 4. Review -------------------------------------------------------------------------------

async function loadDraft() {
  $("review-stage").textContent = STAGE_LABELS[state.stage];
  $("review-stage-tab").textContent = `· ${STAGE_LABELS[state.stage]}`;
  state.draft = null;
  try {
    state.draft = await api(`/projects/${state.projectId}/stages/${state.stage}/draft`);
  } catch (error) {
    if (error.status !== 404) throw error;
  }
  const draft = state.draft;
  $("draft-meta").textContent = draft
    ? `plan ${draft.plan_id} · v${draft.version} · ${draft.review_status} · ${draft.created_by}`
    : "Chưa có bản nháp";
  const tabs = $("section-tabs");
  tabs.replaceChildren();
  // rationale/engine_notes (M20) hiện ở khung lý do chia tủ và danh sách lỗi, không thành tab.
  const sections = draft ? Object.keys(draft.sections).filter((s) => !HIDDEN_SECTIONS.has(s)) : [];
  if (!state.section || !sections.includes(state.section)) {
    state.section = sections[0] || null;
    state.offset = 0;
  }
  for (const section of sections) {
    const button = el("button", { textContent: `${section} (${draft.sections[section]})` });
    if (section === state.section) button.classList.add("active");
    button.addEventListener("click", () => {
      state.section = section;
      state.offset = 0;
      loadDraft().catch(report);
    });
    tabs.append(button);
  }
  await loadSection();
  await renderRemoved();
  await renderPanelNote();
  renderIssues();
  renderApprove();
  renderHistory();
}

/** M20: lý do chia tủ của lượt chạy gần nhất, và báo bản nháp cũ khi tủ tổng bị dời sau đó. */
async function renderPanelNote() {
  const box = $("panel-run-note");
  const draft = state.draft;
  box.replaceChildren();
  box.hidden = state.stage !== "panels" || !draft;
  if (box.hidden) return;
  const basis = draft.payload && draft.payload.basis;
  if (!basis) {
    box.append(el("p", { className: "sub", textContent: "Đã đặt tủ tổng. Chọn kiểu tủ rồi bấm Chạy." }));
    return;
  }
  if (mainPanelMoved(draft)) {
    box.append(el("div", { className: "banner warn", textContent: "Bản nháp đã cũ: tủ tổng đã dời sau lượt chạy gần nhất. Bấm Chạy lại." }));
  }
  box.append(el("strong", { textContent: `Lượt chạy gần nhất · kiểu tủ: ${treeModeLabel(basis.tree_mode)}` }));
  if (draft.sections.rationale) {
    const base = `/projects/${state.projectId}/stages/panels/draft`;
    const { items } = await api(`${base}?section=rationale&limit=100`);
    box.append(el("ul", {}, ...items.map((text) => el("li", { textContent: text }))));
  }
  if (draft.sections.engine_notes) {
    box.append(el("p", { className: "sub", textContent: `Engine có ${draft.sections.engine_notes} ghi chú: xem lỗi và cảnh báo ở tab Review.` }));
  }
}

/** Thiết bị kỹ sư đã xóa: hệ thống không đặt lại cho tới khi khôi phục (§8.3.1). */
async function renderRemoved() {
  const draft = state.draft;
  const total = (draft && draft.sections.removed_ids) || 0;
  const list = $("removed-list");
  $("removed-box").hidden = !total;
  list.replaceChildren();
  if (!total) return;
  const open = (stageInfo(state.stage) || {}).status === "in_review";
  const base = `/projects/${state.projectId}/stages/${state.stage}/draft`;
  const { items } = await api(`${base}?section=removed_ids&limit=1000`);
  list.replaceChildren();
  for (const id of items) {
    const restore = el("button", { textContent: "Cho phép đặt lại", disabled: !open });
    restore.title = "Điểm chờ được sinh lại ngay; thiết bị khác được đặt lại ở lần chạy sau";
    restore.addEventListener("click", async () => {
      restore.disabled = true;
      try {
        await api(`${base}/operations`, {
          method: "POST",
          json: {
            expected_version: draft.version,
            operations: [
              { op: "add", entity_type: "device", value: { restore: id }, reason: "Kỹ sư cho phép đặt lại" },
            ],
          },
        });
        await refresh();
      } catch (error) {
        report(error);
        restore.disabled = false;
      }
    });
    list.append(el("li", {}, el("code", { textContent: id }), " ", restore));
  }
}

const PLAN_NOT_LOADED = "Mặt bằng chưa tải xong, thử lại sau giây lát";

/** Mở form tủ/mạch/tuyến/tiết diện ở cột phải; tủ và tuyến cần bấm vị trí nên chuyển sang tab Mặt bằng. */
function openEntity(type, id, action) {
  if (["panel", "route"].includes(type) && action !== "remove" && state.stage !== "sizing") showView("plan-view");
  if (!plan.openEntity(state.stage, type, id, action)) report(new Error(PLAN_NOT_LOADED));
}

/** Nút Thêm tủ, Thêm mạch trên bảng Review (M11). */
function renderAdd() {
  const box = $("draft-add");
  box.replaceChildren();
  if (!state.draft || state.stage !== "panels" || (stageInfo(state.stage) || {}).status !== "in_review") return;
  for (const [type, text] of [["panel", "Thêm tủ"], ["circuit", "Thêm mạch"]]) {
    const button = el("button", { type: "button", textContent: text });
    button.addEventListener("click", () => openEntity(type, null, "add"));
    box.append(button);
  }
}

/** Nút Sửa/Xóa trên từng dòng của mọi giai đoạn. */
function rowActions(row, item) {
  if ((stageInfo(state.stage) || {}).status !== "in_review") return "";
  if (row.entity_type !== "device") {
    const can = sectionActions(state.stage, state.section, item);
    const buttons = [];
    for (const [action, text] of [["edit", "Sửa"], ["remove", "Xóa"]]) {
      if (!can[action]) continue;
      const button = el("button", { type: "button", className: action === "remove" ? "danger" : "", textContent: text });
      button.addEventListener("click", () => openEntity(row.entity_type, row.entity_id, action));
      buttons.push(button);
    }
    return buttons.length ? el("div", { className: "row-actions" }, ...buttons) : "";
  }
  const open = (action) => () => {
    showView("plan-view");
    if (!plan.openDevice(row.entity_id, action)) report(new Error(PLAN_NOT_LOADED));
  };
  const edit = el("button", { type: "button", textContent: "Sửa" });
  edit.addEventListener("click", open("edit"));
  const remove = el("button", { type: "button", className: "danger", textContent: "Xóa" });
  remove.addEventListener("click", open("remove"));
  return el("div", { className: "row-actions" }, edit, remove);
}

/** Cột "Nội dung": từng trường một dòng (ifc_class lên đầu) + JSON đầy đủ có thể mở. */
function contentCell(section, item) {
  const list = el("dl", { className: "fields" });
  for (const [key, value] of contentFields(section, item)) {
    list.append(el("dt", { textContent: key }), el("dd", {}, el("code", { textContent: value })));
  }
  const raw = el(
    "details",
    {},
    el("summary", { textContent: "JSON" }),
    el("pre", { textContent: JSON.stringify(item, null, 2) }),
  );
  return el("div", {}, list, raw);
}

async function loadSection() {
  const body = $("draft-table").querySelector("tbody");
  body.replaceChildren();
  state.items = [];
  renderAdd();
  if (!state.draft || !state.section) return;
  const page = await api(
    `/projects/${state.projectId}/stages/${state.stage}/draft?section=${encodeURIComponent(state.section)}&offset=${state.offset}&limit=${PAGE}`,
  );
  state.items = page.items;
  const changes = changeStatusMap(state.draft);
  for (const item of page.items) {
    const row = rowView(state.section, item, changes);
    const tr = el(
      "tr",
      { className: row.status ? `row-${row.status}` : "" },
      el("td", {}, item.name ? el("strong", { textContent: item.name }) : "", el("code", { textContent: row.entity_id }), rowActions(row, item)),
      el("td", {}, row.status ? el("span", { className: `change change-${row.status}`, textContent: row.status }) : ""),
      el("td", { title: row.lockedFields.join(", "), textContent: row.locked ? "🔒" : "" }),
      el("td", {}, contentCell(state.section, item)),
    );
    tr.dataset.status = row.status;
    body.append(tr);
  }
  $("page-info").textContent = `${page.total ? state.offset + 1 : 0}–${Math.min(state.offset + PAGE, page.total)} / ${page.total}`;
  $("page-prev").disabled = state.offset === 0;
  $("page-next").disabled = state.offset + PAGE >= page.total;
}

$("page-prev").addEventListener("click", () => {
  state.offset = Math.max(0, state.offset - PAGE);
  loadSection().catch(report);
});
$("page-next").addEventListener("click", () => {
  state.offset += PAGE;
  loadSection().catch(report);
});

function renderAttention() {
  const box = $("attention-box");
  const groups = attentionGroups(state.draft);
  box.hidden = !groups.length;
  box.replaceChildren(
    ...groups.map((g) =>
      el(
        "div",
        {},
        el("strong", { textContent: `${g.label} (${g.items.length})` }),
        el("ul", {}, ...g.items.map((i) => el("li", { textContent: i.message }))),
      ),
    ),
  );
}

function renderIssues() {
  renderAttention();
  const list = $("issue-list");
  list.replaceChildren();
  const groups = groupIssues(state.draft && state.draft.validation ? state.draft.validation.issues : []);
  for (const severity of ["error", "warning", "info"]) {
    for (const issue of groups[severity]) {
      const target = issue.entity_id ? ` [${issue.entity_type || ""} ${issue.entity_id}]` : "";
      list.append(el("li", { className: `sev-${severity}`, textContent: `${severity.toUpperCase()} ${issue.code}${target}: ${issue.message}` }));
    }
  }
}

function renderApprove() {
  const { disabled, reason } = approveState(state.draft, (stageInfo(state.stage) || {}).status);
  $("btn-approve").disabled = disabled;
  $("approve-reason").textContent = reason;
}

$("btn-approve").addEventListener("click", async () => {
  const draft = state.draft;
  if (!draft || approveState(draft, (stageInfo(state.stage) || {}).status).disabled) return;
  const question = approveConfirmText(draft);
  if (question && !window.confirm(question)) return;
  try {
    await api(`/projects/${state.projectId}/stages/${state.stage}/approve`, {
      method: "POST",
      json: { plan_id: draft.plan_id, version: draft.version },
    });
    await refresh();
  } catch (error) {
    report(error);
  }
});

// Đề xuất của AI (change proposals)
async function loadProposals() {
  const list = $("proposal-list");
  list.replaceChildren();
  const { items } = await api(`/projects/${state.projectId}/proposals?status=pending`);
  for (const proposal of items) {
    const decide = (action) => async () => {
      try {
        await api(`/projects/${state.projectId}/proposals/${proposal.id}/${action}`, { method: "POST" });
        await refresh();
      } catch (error) {
        report(error);
      }
    };
    const accept = el("button", { textContent: "Chấp nhận" });
    accept.addEventListener("click", decide("accept"));
    const reject = el("button", { textContent: "Từ chối" });
    reject.addEventListener("click", decide("reject"));
    list.append(el("li", {}, `[${proposal.source_stage} → ${proposal.target_stage}] ${proposal.reason} `, accept, " ", reject));
  }
}

// Artifact: tải xuống (SLD xem ở tab "Sơ đồ SLD", sld.js)
async function fetchBlobUrl(url) {
  const response = await api(url, { raw: true });
  if (!response.ok) throw new Error(`HTTP_${response.status}`);
  return URL.createObjectURL(await response.blob());
}

async function loadArtifacts() {
  const list = $("artifact-list");
  list.replaceChildren();
  const { items } = await api(`/projects/${state.projectId}/artifacts?stage=${state.stage}`);
  for (const artifact of items) {
    const label = `${artifact.kind} v${artifact.version} · ${artifact.status}`;
    const li = el("li", {}, label, " ");
    if (artifact.download_url) {
      const link = el("button", { textContent: "Tải" });
      link.addEventListener("click", async () => {
        const url = await fetchBlobUrl(artifact.download_url);
        const a = el("a", { href: url, download: `${artifact.kind}-${artifact.id}` });
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 10000);
      });
      li.append(link);
    } else if (artifact.status === "failed" && artifact.kind.startsWith("sld_")) {
      const retry = el("button", { textContent: "Render lại" });
      retry.addEventListener("click", async () => {
        try {
          await api(`/projects/${state.projectId}/artifacts/${artifact.id}/retry`, { method: "POST" });
          await loadArtifacts();
        } catch (error) {
          report(error);
        }
      });
      li.append(retry);
    }
    list.append(li);
  }
}

// --- 3. Nhật ký (WebSocket) ------------------------------------------------------------------

function log(event) {
  const text = describeEvent(event);
  const box = $("event-log");
  // L8: dòng lặp lại liên tiếp (vd. "Có thay đổi từ chat…") gộp thành một dòng có đếm
  const last = box.lastElementChild;
  if (last && last.dataset.text === text) {
    const count = Number(last.dataset.count || 1) + 1;
    last.dataset.count = String(count);
    last.textContent = `${text} (×${count})`;
    return;
  }
  const li = el("li", { textContent: text });
  li.dataset.text = text;
  if (event.type === "error") li.classList.add("ev-error");
  box.append(li);
  while (box.children.length > 200) box.firstElementChild.remove();
  li.scrollIntoView({ block: "nearest" });
}

function connectEvents() {
  if (state.socket) state.socket.close();
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const protocols = token() ? [tokenProtocol(token())] : [];
  const socket = new WebSocket(`${scheme}://${location.host}/projects/${state.projectId}/events`, protocols);
  state.socket = socket;
  socket.onopen = () => {
    $("ws-status").textContent = "WS: kết nối";
    $("ws-status").classList.add("on");
  };
  socket.onclose = () => {
    $("ws-status").textContent = "WS: ngắt";
    $("ws-status").classList.remove("on");
  };
  socket.onmessage = (message) => {
    const event = JSON.parse(message.data);
    if (event.type === "pong") return;
    if (event.type === "state_changed") {
      // M07: MCP server (tiến trình khác) vừa lưu draft / mở, đóng phiên → tải lại, không cần F5.
      log(event);
      plan.scheduleReload();
      refresh({ remote: true }).catch(report);
      return;
    }
    const last = state.lastSeq[event.run_id];
    if (last !== undefined && event.seq <= last) return; // đã hiển thị
    state.lastSeq[event.run_id] = event.seq;
    log(event);
    if (isOverlayEvent(event)) plan.scheduleReload();
    if (!event.replayed && ["done", "error", "stage_status"].includes(event.type)) refresh().catch(report);
  };
}

$("token").value = localStorage.getItem("api_token") || "";
$("token").addEventListener("change", () => {
  localStorage.setItem("api_token", token());
  loadProjects().catch(report);
});

// review_url của MCP (M02, M07): mở đúng project, stage; dải trên cho biết version của link.
loadProjects()
  .then(() => {
    const link = deepLink(location.search);
    if (!link) return;
    state.link = link;
    if (link.stage) selectStage(link.stage);
    if (link.stage === "questionnaire") showView("review-view"); // V16: link bảng hỏi mở đúng tab
    return selectProject(link.project);
  })
  .catch(report);
