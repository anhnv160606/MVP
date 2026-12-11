// F044 (§10.9) — tab dev "Ứng viên ổ cắm": vẽ toàn bộ mặt bằng tầng chứa phòng (như viewer.html, dữ liệu
// GET /projects/{id}/floor-plan) và chồng lên ứng viên giữ/bị loại, slot LLM đã chọn, nhãn tường/cửa
// W*/D*/N* của engine. Zoom (cuộn), kéo, bấm đúp để vừa tầng; bấm phòng trên mặt bằng để chọn phòng.
// Chỉ hiện khi backend bật DEV_TOOLS_ENABLED (router /dev/devices/* có mặt).
import { PLAN_LAYERS, defaultHiddenLayers, elementLayer } from "./ui.js";

const NS = "http://www.w3.org/2000/svg";
const SYMBOL_PX = 7; // bán kính ký hiệu trên màn hình (px), không đổi khi zoom
const ROOM_PAD_M = 1.5;
/** Lớp kiến trúc theo thứ tự vẽ (dưới → trên); thiết bị điện IFC không vẽ ở tab này. */
export const ARCH_ORDER = [
  "slab", "covering", "space", "structure", "furniture", "equipment", "other", "wall", "window", "door", "stair", "rail",
];
/** Lớp phủ của engine theo thứ tự vẽ; khóa trùng checkbox `c-layer-<key>`. */
export const OVERLAY_LAYERS = ["engine", "rejected", "kept", "others", "chosen"];
const ARCH_LABEL = Object.fromEntries(PLAN_LAYERS.map((l) => [l.key, l.label]));
const OTHER_KIND = { light: "light", switch: "switch" };

const f = (n) => Math.round(n * 1000) / 1000;
const ringD = (r) => "M" + r.map((p) => f(p[0]) + " " + f(-p[1])).join("L") + "Z";
const elD = (rec) => rec.geometry.map((p) => ringD(p.exterior) + p.holes.map(ringD).join("")).join("");

// Thiết bị của draft: ổ cắm đặt theo slot O* = LLM đã chọn; còn lại (đèn, công tắc...) = khác.
export function splitDevices(devices) {
  const chosen = [];
  const others = [];
  for (const d of devices || []) (d.type === "outlet" && d.slot && d.slot.startsWith("O") ? chosen : others).push(d);
  return { chosen, others };
}

export function summary(view) {
  const { chosen } = splitDevices(view.devices);
  const reasons = {};
  for (const r of view.rejected) reasons[r.reason] = (reasons[r.reason] || 0) + 1;
  return { kept: view.kept.length, rejected: view.rejected.length, chosen: chosen.length, reasons };
}

/** Chỉ số tầng chứa phòng (storey_id = GlobalId tầng); không thấy → -1. */
export function storeyIndex(plan, storeyId) {
  return ((plan && plan.storeys) || []).findIndex((s) => s.guid === storeyId);
}

/**
 * Hình kiến trúc của một tầng: `shapes` [{layer, guid, d, rec}] (bỏ thiết bị điện IFC và phần tử không có
 * hình), `labels` [{x, y, text, area}] của phòng, `layers` [{key, label, count}] theo ARCH_ORDER.
 */
export function archShapes(storey) {
  const shapes = [];
  const labels = [];
  const counts = new Map();
  for (const rec of (storey && storey.elements) || []) {
    if (rec.electrical || rec.point || !(rec.geometry || []).length) continue;
    const layer = elementLayer(rec);
    if (!ARCH_ORDER.includes(layer)) continue;
    shapes.push({ layer, guid: rec.guid, d: elD(rec), rec });
    counts.set(layer, (counts.get(layer) || 0) + 1);
    if (layer === "space" && rec.label_point) {
      labels.push({ x: rec.label_point[0], y: rec.label_point[1], text: rec.long_name || rec.name || "", area: rec.area_m2 || null });
    }
  }
  const layers = ARCH_ORDER.filter((k) => counts.get(k)).map((k) => ({ key: k, label: ARCH_LABEL[k] || k, count: counts.get(k) }));
  return { shapes, labels, layers };
}

/** viewBox SVG (trục y lật) bao các điểm thế giới [[x, y]] với lề pad_m; rỗng → null. */
export function viewBoxOf(points, padM = 1) {
  if (!points || !points.length) return null;
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  return { x: x0 - padM, y: -y1 - padM, w: x1 - x0 + 2 * padM, h: y1 - y0 + 2 * padM };
}

/** viewBox của cả tầng: `bounds` [xmin, ymin, xmax, ymax] của backend, thiếu thì tính từ hình. */
export function storeyBox(storey, padM = 1) {
  const b = storey && storey.bounds;
  if (b) return viewBoxOf([[b[0], b[1]], [b[2], b[3]]], padM);
  const pts = [];
  for (const rec of (storey && storey.elements) || []) for (const p of rec.geometry || []) pts.push(...p.exterior);
  return viewBoxOf(pts, padM);
}

/**
 * Lớp phủ của engine (tọa độ thế giới): [{layer, kind, x, y, label, title, item, line?, box?}].
 * layer ∈ OVERLAY_LAYERS: engine = tường W* (line) / cửa D*,N* (box); kept/rejected = ứng viên;
 * chosen = ổ cắm LLM đặt theo slot O*; others = thiết bị khác của draft trong phòng.
 */
export function overlayMarks(view) {
  const marks = [];
  for (const w of view.walls || []) {
    const [[ax, ay], [bx, by]] = [w.start, w.end];
    const kind = w.external ? "wall-ext" : "wall";
    const title = `Tường ${w.label} · dày ${w.thickness_m} m${w.external ? " · ngoài nhà" : ""}`;
    marks.push({ layer: "engine", kind, x: (ax + bx) / 2, y: (ay + by) / 2, label: w.label, title, item: w, line: [w.start, w.end] });
  }
  for (const o of view.openings || []) {
    const box = [o.min[0], o.min[1], o.max[0], o.max[1]];
    const title = `${o.label} · ${o.kind === "door" ? "cửa đi" : "cửa sổ"} trên ${o.wall} ${o.span_m.join("–")} m`;
    marks.push({ layer: "engine", kind: o.kind === "door" ? "door" : "window", x: (box[0] + box[2]) / 2, y: (box[1] + box[3]) / 2, label: o.label, title, item: o, box });
  }
  for (const r of view.rejected || []) {
    marks.push({ layer: "rejected", kind: "rejected", x: r.x_m, y: r.y_m, label: "", title: `Bị loại ${r.wall_ref}: ${r.reason}`, item: r });
  }
  for (const c of view.kept || []) {
    const tags = (c.tags || []).join("|");
    marks.push({ layer: "kept", kind: c.anchor ? "kept-anchor" : "kept", x: c.x_m, y: c.y_m, label: c.label, title: `${c.label} ${c.wall_ref} ${tags}`, item: c });
  }
  const { chosen, others } = splitDevices(view.devices);
  for (const d of others) {
    marks.push({ layer: "others", kind: OTHER_KIND[d.type] || "device", x: d.x_m, y: d.y_m, label: d.slot || "", title: `${d.type} ${d.name || d.id}`, item: d });
  }
  for (const d of chosen) {
    marks.push({ layer: "chosen", kind: "chosen", x: d.x_m, y: d.y_m, label: d.slot, title: `LLM chọn ${d.slot} ${d.name || ""}`.trim(), item: d });
  }
  return marks;
}

// --- DOM ---------------------------------------------------------------------------------

const $ = (id) => document.getElementById(id);
function S(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const k in props || {}) k === "class" ? (e.className = props[k]) : e.setAttribute(k, props[k]);
  for (const c of kids) if (c !== null && c !== undefined && c !== false) e.append(c);
  return e;
}
function fmt(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "number") return String(Math.round(v * 1000) / 1000);
  if (typeof v === "boolean") return v ? "có" : "không";
  if (Array.isArray(v)) return v.map(fmt).join(v.every((x) => typeof x === "number") ? ", " : " | ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

async function get(path) {
  const headers = {};
  const token = localStorage.getItem("api_token") || "";
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { headers });
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`${response.status}: ${body?.error?.message || body?.detail || response.statusText}`);
  return body;
}

const st = {
  project: null, plan: null, planError: "", storey: -1, current: null,
  base: null, vb: null, markers: [], hidden: defaultHiddenLayers(), rooms: new Set(), sel: null, drag: null,
};

function svg() {
  return $("c-plan");
}

function applyVB() {
  const el = svg();
  if (!st.vb) return;
  el.setAttribute("viewBox", [st.vb.x, st.vb.y, st.vb.w, st.vb.h].map(f).join(" "));
  const px = el.clientWidth || 800;
  const pxH = el.clientHeight || 600;
  const k = Math.max(st.vb.w / px, st.vb.h / pxH) * SYMBOL_PX; // preserveAspectRatio meet
  for (const m of st.markers) m.setAttribute("transform", `translate(${f(m._x)} ${f(-m._y)}) scale(${f(k)})`);
}

function fit(box) {
  if (!box) return;
  st.vb = { ...box };
  applyVB();
}

function roomBox() {
  return st.current ? viewBoxOf(st.current.footprint, ROOM_PAD_M) : null;
}

function drawSymbol(g, kind) {
  switch (kind) {
    case "kept":
    case "kept-anchor":
      S("circle", { r: 1, class: "sym-ring" }, g);
      if (kind === "kept-anchor") S("circle", { r: 0.35, class: "sym-dot" }, g);
      break;
    case "rejected":
      S("path", { d: "M-.8 -.8L.8 .8M.8 -.8L-.8 .8", class: "sym-x" }, g);
      break;
    case "chosen":
      S("circle", { r: 0.75, class: "sym-dot" }, g);
      break;
    case "light":
    case "switch":
    case "device":
      S("rect", { x: -0.7, y: -0.7, width: 1.4, height: 1.4, class: "sym-dot" }, g);
      break;
    default: // nhãn tường/cửa engine: chỉ chữ
      break;
  }
  S("circle", { r: 1.6, class: "hit" }, g);
}

function marker(parent, mark) {
  const g = S("g", { class: `mk mk-${mark.kind}` }, parent);
  g._x = mark.x;
  g._y = mark.y;
  g._mark = mark;
  drawSymbol(g, mark.kind);
  if (mark.label) {
    const onlyText = mark.layer === "engine";
    const t = S("text", onlyText ? { y: 0.5, class: "mk-label" } : { x: 1.2, y: -1, class: "mk-label" }, g);
    t.textContent = mark.label;
  }
  st.markers.push(g);
  return g;
}

/** Vẽ cả tầng + lớp phủ của phòng đang chọn. Giữ khung nhìn nếu keepView. */
function render(keepView = false) {
  const el = svg();
  el.replaceChildren();
  st.markers = [];
  st.sel = null;
  const groups = {};
  for (const k of [...ARCH_ORDER, "label", "room", ...OVERLAY_LAYERS]) groups[k] = S("g", { class: "layer " + k }, el);
  const storey = st.plan && st.storey >= 0 ? st.plan.storeys[st.storey] : null;
  const arch = archShapes(storey);
  for (const s of arch.shapes) {
    const p = S("path", { d: s.d, class: "shape", "data-guid": s.guid }, groups[s.layer]);
    p._rec = s.rec;
    if (s.layer === "space" && st.current && s.guid === st.current.space_id) p.classList.add("room-cur");
  }
  for (const l of arch.labels) {
    S("text", { x: f(l.x), y: f(-l.y), "font-size": 0.32 }, groups.label).textContent = l.text;
    if (l.area) S("text", { x: f(l.x), y: f(-l.y + 0.38), "font-size": 0.22, class: "a" }, groups.label).textContent = l.area.toFixed(1) + " m²";
  }
  renderArchChips(arch.layers);

  const view = st.current;
  if (view && view.footprint.length) S("path", { d: ringD(view.footprint), class: "room-outline" }, groups.room);
  for (const m of view ? overlayMarks(view) : []) {
    const g = groups[m.layer];
    if (m.line) {
      const [[ax, ay], [bx, by]] = m.line;
      S("line", { x1: f(ax), y1: f(-ay), x2: f(bx), y2: f(-by), class: `eng-wall ${m.kind}` }, g);
    }
    if (m.box) {
      const [x0, y0, x1, y1] = m.box;
      S("rect", { x: f(x0), y: f(-y1), width: f(Math.max(x1 - x0, 0.02)), height: f(Math.max(y1 - y0, 0.02)), class: `eng-open ${m.kind}` }, g);
    }
    marker(g, m);
  }
  applyVisibility();
  const storeyName = storey ? `${storey.name} (${storey.elevation >= 0 ? "+" : ""}${storey.elevation.toFixed(2)} m)` : "";
  $("c-storey").textContent = storey ? `Tầng ${storeyName}` : st.planError ? `Không tải được mặt bằng tầng (${st.planError}); chỉ vẽ phòng.` : "";
  if (!keepView || !st.vb) fit(roomBox() || storeyBox(storey));
  else applyVB();
  showInfo(null);
}

function applyVisibility() {
  const el = svg();
  for (const k of ARCH_ORDER) el.classList.toggle("hide-" + k, st.hidden.has(k));
  el.classList.toggle("hide-label", st.hidden.has("label"));
  for (const k of OVERLAY_LAYERS) el.classList.toggle("hide-" + k, !$(`c-layer-${k}`).checked);
}

function renderArchChips(layers) {
  const box = $("c-arch-layers");
  box.replaceChildren();
  for (const l of [...layers, { key: "label", label: "Nhãn phòng", count: null }]) {
    const cb = h("input", { type: "checkbox" });
    cb.checked = !st.hidden.has(l.key);
    cb.addEventListener("change", () => {
      if (cb.checked) st.hidden.delete(l.key);
      else st.hidden.add(l.key);
      applyVisibility();
    });
    box.append(h("label", { title: l.count === null ? "" : `${l.count} phần tử` }, cb, " " + l.label));
  }
}

function table(rows) {
  const t = h("table", { class: "kv" });
  for (const [k, v] of rows) t.append(h("tr", {}, h("td", {}, k), h("td", {}, fmt(v))));
  return t;
}

const MARK_TITLE = {
  kept: "Ứng viên (engine)", "kept-anchor": "Ứng viên neo (engine)", rejected: "Ứng viên bị loại", chosen: "Ổ cắm LLM đã chọn",
  light: "Đèn (draft)", switch: "Công tắc (draft)", device: "Thiết bị (draft)", wall: "Tường (engine)", "wall-ext": "Tường ngoài nhà (engine)",
  door: "Cửa đi (engine)", window: "Cửa sổ (engine)",
};

function showInfo(target) {
  const info = $("c-side");
  if (!target) {
    const view = st.current;
    if (!view) {
      info.replaceChildren(h("p", { class: "muted" }, "Nhập project_id, bấm Tải phòng rồi chọn phòng (hoặc bấm phòng trên mặt bằng)."));
      return;
    }
    const s = summary(view);
    const reasons = Object.entries(s.reasons).map(([k, v]) => `${k}: ${v}`);
    const kids = [
      h("h3", {}, view.name || view.space_id),
      h("div", { class: "muted small" }, view.space_id),
      table([
        ["Ứng viên giữ", s.kept],
        ["Bị loại", s.rejected],
        ["Lý do loại", reasons.join(", ") || "—"],
        ["LLM chọn", s.chosen],
        ["Draft", view.draft ? `v${view.draft.version}` : "chưa có"],
        ["Lượt Agent", view.agent_run_id || "—"],
      ]),
      (view.notes || []).length ? h("p", { class: "error small" }, view.notes.join(" · ")) : null,
      h("details", {}, h("summary", {}, `Tag của ứng viên (${view.kept.length})`),
        h("ul", { class: "small" }, ...view.kept.map((c) => h("li", {}, `${c.label} ${c.wall_ref} ${(c.tags || []).join("|")}`)))),
      h("p", { class: "muted small" }, "Bấm ký hiệu/phòng để xem chi tiết. Cuộn để zoom, kéo để di chuyển, bấm đúp để vừa tầng."),
    ];
    info.replaceChildren(...kids.filter(Boolean));
    return;
  }
  if (target._mark) {
    const m = target._mark;
    info.replaceChildren(
      h("h3", {}, m.label || MARK_TITLE[m.kind] || m.kind),
      h("div", { class: "muted small" }, MARK_TITLE[m.kind] || m.kind),
      table(Object.entries(m.item).filter(([k]) => !["start", "end", "min", "max"].includes(k) || m.layer === "engine")),
      h("button", { type: "button", id: "c-back" }, "← Tóm tắt phòng"),
    );
  } else {
    const rec = target._rec;
    const rows = [["Lớp IFC", rec.type || rec.category], ["Tên", rec.long_name || rec.name], ["GlobalId", rec.guid]];
    if (rec.area_m2) rows.push(["Diện tích", rec.area_m2.toFixed(2) + " m²"]);
    if (rec.OverallWidth) rows.push(["Rộng × cao", `${rec.OverallWidth} × ${rec.OverallHeight} m`]);
    const kids = [h("h3", {}, rec.long_name || rec.name || rec.type), table(rows)];
    if (st.rooms.has(rec.guid) && (!st.current || rec.guid !== st.current.space_id)) {
      kids.push(h("p", { class: "muted small" }, "Bấm lần nữa hoặc chọn trong danh sách để xem ứng viên của phòng này."));
    }
    kids.push(h("button", { type: "button", id: "c-back" }, "← Tóm tắt phòng"));
    info.replaceChildren(...kids);
  }
  $("c-back").addEventListener("click", () => select(null));
}

function select(target) {
  if (st.sel) st.sel.classList.remove("sel");
  st.sel = target;
  if (target) target.classList.add("sel");
  showInfo(target);
}

function setStatus() {
  const view = st.current;
  if (!view) return;
  const s = summary(view);
  const draft = view.draft ? ` · draft v${view.draft.version}` : " · chưa có draft";
  $("c-info").textContent = `${view.name}: giữ ${s.kept}, loại ${s.rejected}, LLM chọn ${s.chosen}${draft}`;
}

async function loadPlan(project) {
  st.plan = null;
  st.planError = "";
  try {
    st.plan = await get(`/projects/${encodeURIComponent(project)}/floor-plan`);
  } catch (error) {
    st.planError = error.message;
  }
}

async function loadRooms() {
  const project = $("c-project").value.trim();
  if (!project) return;
  $("c-error").textContent = "";
  $("c-info").textContent = "Đang tải phòng và mặt bằng… (lần đầu trích mặt bằng từ IFC có thể mất một lúc)";
  try {
    const [{ items }] = await Promise.all([get(`/dev/devices/rooms?project_id=${encodeURIComponent(project)}`), loadPlan(project)]);
    st.project = project;
    st.storey = -1;
    st.rooms = new Set(items.map((r) => r.space_id));
    const names = new Map(((st.plan && st.plan.storeys) || []).map((s) => [s.guid, s.name]));
    $("c-room").replaceChildren(
      ...items.map((r) => {
        const option = document.createElement("option");
        option.value = r.space_id;
        option.textContent = `${names.get(r.storey_id) ? names.get(r.storey_id) + " · " : ""}${r.name} (${r.space_id})`;
        return option;
      }),
    );
    await loadRoom();
  } catch (error) {
    $("c-error").textContent = error.message;
    $("c-info").textContent = "";
  }
}

async function loadRoom() {
  const project = st.project;
  const room = $("c-room").value;
  if (!project || !room) return;
  $("c-error").textContent = "";
  try {
    st.current = await get(`/dev/devices/candidates?project_id=${encodeURIComponent(project)}&space_id=${encodeURIComponent(room)}`);
    st.storey = storeyIndex(st.plan, st.current.storey_id);
    render(false);
    setStatus();
  } catch (error) {
    $("c-error").textContent = error.message;
  }
}

function toSvg(e) {
  const el = svg();
  const p = el.createSVGPoint();
  p.x = e.clientX;
  p.y = e.clientY;
  return p.matrixTransform(el.getScreenCTM().inverse());
}

function bindPlan() {
  const el = svg();
  const tip = $("c-tip");
  el.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (!st.vb) return;
    const k = e.deltaY < 0 ? 0.85 : 1 / 0.85;
    const p = toSvg(e);
    st.vb = { x: p.x - (p.x - st.vb.x) * k, y: p.y - (p.y - st.vb.y) * k, w: st.vb.w * k, h: st.vb.h * k };
    applyVB();
  }, { passive: false });
  el.addEventListener("pointerdown", (e) => {
    st.drag = { x: e.clientX, y: e.clientY, moved: false };
  });
  window.addEventListener("pointermove", (e) => {
    const d = st.drag;
    if (!d || !st.vb) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) < 5) return;
    d.moved = true;
    el.classList.add("drag");
    const s = el.getScreenCTM().a;
    st.vb.x -= dx / s;
    st.vb.y -= dy / s;
    d.x = e.clientX;
    d.y = e.clientY;
    applyVB();
  });
  window.addEventListener("pointerup", (e) => {
    const d = st.drag;
    st.drag = null;
    el.classList.remove("drag");
    if (!d || d.moved || !el.contains(e.target)) return;
    const mk = e.target.closest(".mk");
    const shape = !mk && e.target.closest("[data-guid]");
    if (shape && st.sel === shape && st.rooms.has(shape._rec.guid) && shape._rec.guid !== st.current?.space_id) {
      $("c-room").value = shape._rec.guid;
      loadRoom();
      return;
    }
    select(mk || shape || null);
  });
  el.addEventListener("dblclick", () => fit(storeyBox(st.plan?.storeys[st.storey]) || roomBox()));
  el.addEventListener("mousemove", (e) => {
    const mk = e.target.closest && e.target.closest(".mk");
    const shape = !mk && e.target.closest && e.target.closest("[data-guid]");
    const text = mk ? mk._mark.title : shape ? shape._rec.long_name || shape._rec.name || shape._rec.type : "";
    if (!text || st.drag?.moved) {
      tip.style.display = "none";
      return;
    }
    tip.textContent = text;
    tip.style.display = "block";
    tip.style.left = e.clientX + 14 + "px";
    tip.style.top = e.clientY + 14 + "px";
  });
  el.addEventListener("mouseleave", () => (tip.style.display = "none"));
  new ResizeObserver(() => applyVB()).observe(el);
}

if (typeof document !== "undefined") {
  document.addEventListener("DOMContentLoaded", async () => {
    // Router chỉ có khi DEV_TOOLS_ENABLED: thiếu project_id → 422; không có router → 404.
    const probe = await fetch("/dev/devices/rooms").catch(() => null);
    if (!probe || probe.status === 404) return;
    $("tab-candidates").hidden = false;
    // Tab đang ẩn khi tải → kích thước SVG = 0; tính lại khung khi mở tab.
    $("tab-candidates").addEventListener("click", () => requestAnimationFrame(() => applyVB()));
    const project = new URLSearchParams(location.search).get("project_id");
    if (project) $("c-project").value = project;
    $("c-load").addEventListener("click", loadRooms);
    $("c-room").addEventListener("change", loadRoom);
    $("c-fit-room").addEventListener("click", () => fit(roomBox()));
    $("c-fit-storey").addEventListener("click", () => fit(storeyBox(st.plan?.storeys[st.storey]) || roomBox()));
    for (const name of OVERLAY_LAYERS) $(`c-layer-${name}`).addEventListener("change", applyVisibility);
    bindPlan();
    showInfo(null);
  });
}
