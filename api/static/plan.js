// Mặt bằng 2D theo tầng (logic vẽ/zoom/kéo từ viewer.html): kiến trúc + thiết bị điện có trong IFC
// + overlay draft (thiết bị, tủ điện, tuyến cáp) + kéo thả để sửa vị trí qua `draft/operations`.
import {
  DRAG_STAGE,
  PLAN_LAYERS,
  STAGE_LABELS,
  SYMBOL_LABELS,
  changeStatusMap,
  circuitInfoSections,
  circuitLabel,
  circuitOfDevice,
  contentFields,
  PLAN_MODES,
  detailMinPx,
  deviceLayer,
  deviceName,
  dragOperation,
  drawSequence,
  editBlock,
  isEditable,
  MOUNTING_LABELS,
  mainPanelOf,
  mainPanelRequest,
  mainPanelVerdict,
  elementLayer,
  entityOf,
  fmtPoint,
  formOperation,
  modeHiddenLayers,
  planMode,
  planOverlay,
  removalNote,
  removeOperation,
  placedRiserOf,
  riserCables,
  riserLockOps,
  riserRequest,
  riserVerdict,
  sectionActions,
  showsDetail,
  spaceAt,
  storeyLayers,
  symbolKind,
} from "./ui.js";
import { openEntityForm } from "./entity_form.js";

const NS = "http://www.w3.org/2000/svg";
// Lớp (chip) do ui.js::PLAN_LAYERS/storeyLayers() quyết định; đây là thứ tự vẽ (dưới → trên).
const DRAW_ORDER = [
  "slab", "covering", "space", "structure", "furniture", "plant", "kitchen", "sanitary", "equipment", "other", "wall", "window", "door",
  "stair", "rail", "grounding", "lightning", "ifcelec", "lighting", "containments", "routes", "circuits", "panels",
  "devices", "risers", "label", "ghost", // trục đứng trên thiết bị (M24): không bị icon che
];
const CHANGE_LABELS = { new: "mới", affected: "đã sửa", removed: "đã xóa", lock_conflict: "xung đột khóa" };
const ZONE_LABELS = {
  ceiling: "trên trần", wall_chase: "âm tường (đứng)", wall_horizontal: "âm tường (ngang)",
  floor_screed: "trong sàn", shaft: "hộp kỹ thuật", panel_entry: "vào tủ", device_entry: "vào thiết bị",
};
const PLAN_LAYER_LABEL = Object.fromEntries(PLAN_LAYERS.map((l) => [l.key, l.label]));
const MODE_KEY = "mvp.plan-mode.v1"; // chỉ là tùy chọn hiển thị
const TOOLS_KEY = "mvp.plan-tools-collapsed.v1"; // chỉ là tùy chọn hiển thị
const SYMBOL_PX = 8; // bán kính ký hiệu trên màn hình (px), không đổi khi zoom

const f = (n) => Math.round(n * 1000) / 1000;
function S(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const k in props || {}) {
    if (k === "class") e.className = props[k];
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), props[k]);
    else e.setAttribute(k, props[k]);
  }
  for (const c of kids) if (c !== null && c !== undefined && c !== false) e.append(c);
  return e;
}
const ringD = (r) => "M" + r.map((p) => f(p[0]) + " " + f(-p[1])).join("L") + "Z";
const elD = (rec) => rec.geometry.map((p) => ringD(p.exterior) + p.holes.map(ringD).join("")).join("");
const linesD = (rec) => rec.lines.map((l) => "M" + l.map((p) => f(p[0]) + " " + f(-p[1])).join("L")).join("");
/** Cạnh dài của khung bao dấu chân (m). */
function longSide(rec) {
  const pts = rec.geometry.flatMap((p) => p.exterior);
  const span = (i) => pts.reduce((m, p) => Math.max(m, p[i]), -Infinity) - pts.reduce((m, p) => Math.min(m, p[i]), Infinity);
  return Math.max(span(0), span(1));
}
function fmt(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "number") return String(Math.round(v * 1000) / 1000);
  if (typeof v === "boolean") return v ? "có" : "không";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}
function table(rows) {
  const t = h("table", { class: "kv" });
  for (const [k, v] of rows) if (v !== undefined) t.append(h("tr", {}, h("td", {}, k), h("td", {}, v instanceof Node ? v : fmt(v))));
  return t;
}

/** Ký hiệu đơn vị (bán kính 1), group được scale để luôn ~SYMBOL_PX px trên màn hình. */
function drawSymbol(g, kind) {
  switch (kind) {
    case "outlet":
      S("circle", { r: 1, class: "sym-body" }, g);
      S("path", { d: "M-1 0A1 1 0 0 1 1 0Z", class: "sym-fill" }, g);
      break;
    case "light":
      S("circle", { r: 1, class: "sym-body" }, g);
      S("path", { d: "M-.7 -.7L.7 .7M.7 -.7L-.7 .7", class: "sym-line" }, g);
      break;
    case "switch":
      S("circle", { r: 0.6, class: "sym-body" }, g);
      S("path", { d: "M.42 -.42L1.3 -1.3L1.75 -.85", class: "sym-line" }, g);
      break;
    case "junction_box":
      S("rect", { x: -0.85, y: -0.85, width: 1.7, height: 1.7, class: "sym-body" }, g);
      break;
    case "appliance":
      S("path", { d: "M-1 0L-.5 -.87L.5 -.87L1 0L.5 .87L-.5 .87Z", class: "sym-body" }, g);
      S("circle", { r: 0.3, class: "sym-fill" }, g);
      break;
    case "isolator":
      S("rect", { x: -0.85, y: -0.85, width: 1.7, height: 1.7, class: "sym-body" }, g);
      S("path", { d: "M-.85 .85L.85 -.85", class: "sym-line" }, g);
      break;
    case "panel":
      S("rect", { x: -1.6, y: -1, width: 3.2, height: 2, class: "sym-body" }, g);
      S("path", { d: "M-1.6 1L1.6 -1L1.6 1Z", class: "sym-fill" }, g);
      break;
    case "riser":
      S("rect", { x: -0.9, y: -0.9, width: 1.8, height: 1.8, rx: 0.3, class: "sym-body" }, g);
      S("text", { y: 0.45, "font-size": 1.2, class: "sym-text" }, g).textContent = "R";
      break;
    case "vertical":
      S("circle", { r: 0.55, class: "sym-fill" }, g);
      break;
    case "earth":
      S("path", { d: "M0 -1.3V-.2M-1.1 -.2H1.1M-.7 .35H.7M-.3 .9H.3", class: "sym-line" }, g);
      break;
    case "lightning":
      S("path", { d: "M.35 -1.3L-.6 .15H.15L-.35 1.3L.75 -.2H0Z", class: "sym-fill" }, g);
      break;
    case "via":
      S("circle", { r: 0.7, class: "sym-body" }, g);
      S("path", { d: "M-1.2 0H1.2M0 -1.2V1.2", class: "sym-line" }, g);
      break;
    default:
      S("path", { d: "M0 -1L1 0L0 1L-1 0Z", class: "sym-body" }, g);
  }
  S("circle", { r: 1.9, class: "hit" }, g);
}

export function createPlan({ api, report, onEdited, onOverlay }) {
  const $ = (id) => document.getElementById(id);
  const svg = $("plan");
  const info = $("info");
  const tip = $("tip");
  const st = {
    projectId: null, data: null, cur: 0, base: null, vb: null, k: 0.1, seq: 0,
    rooms: new Map(), storeyNames: new Map(), props: new Map(),
    drafts: {}, overlay: {}, entries: new Map(), markers: [], sel: null,
    mode: null, hidden: new Set(), groups: {}, details: [], detailScale: 0,
    proposals: [], proposalId: null,
    editMode: false, addMode: false, place: null, stage: null, pending: null, ptr: null, reloadTimer: null,
  };

  // --- Thanh công cụ, chú giải -----------------------------------------------------------------
  const layersBox = $("plan-layers");
  /** Chip lớp của tầng đang xem; trạng thái bật/tắt giữ nguyên khi đổi tầng. */
  function renderLayerChips(storey, ov) {
    layersBox.replaceChildren();
    for (const layer of storeyLayers(storey, ov)) {
      const on = !st.hidden.has(layer.key);
      const title = layer.empty
        ? `IFC kiến trúc không có phần tử ${layer.label.toLowerCase()} ở tầng này (lớp chỉ để xem, nhận diện theo tên)`
        : `${layer.count} phần tử`;
      const chip = h(
        "button",
        { class: `chip${on ? " on" : ""}${layer.empty ? " empty" : ""}`, type: "button", "data-layer": layer.key, title },
        layer.label,
        layer.count ? h("small", {}, ` ${layer.count}`) : null,
        layer.empty ? h("small", {}, " · không có dữ liệu") : null,
      );
      chip.addEventListener("click", () => {
        const show = st.hidden.has(layer.key);
        if (show) st.hidden.delete(layer.key);
        else st.hidden.add(layer.key);
        chip.classList.toggle("on", show);
        applyLayerVisibility();
      });
      layersBox.append(chip);
    }
  }
  function applyLayerVisibility() {
    for (const [key, group] of Object.entries(st.groups)) group.style.display = st.hidden.has(key === "risers" ? "routes" : key) ? "none" : ""; // trục theo chip Tuyến cáp
  }
  const archBtn = $("plan-architecture");
  /** Chọn chế độ: đặt lại chip lớp theo chế độ, sau đó người dùng vẫn bật tắt từng lớp. */
  function setMode(key) {
    st.mode = planMode(key);
    st.hidden = modeHiddenLayers(st.mode);
    for (const m of PLAN_MODES) svg.classList.toggle(`mode-${m.key}`, m.key === st.mode);
    archBtn.classList.toggle("on", st.mode === "architecture");
    archBtn.setAttribute("aria-pressed", String(st.mode === "architecture"));
    for (const chip of layersBox.children) chip.classList.toggle("on", !st.hidden.has(chip.dataset.layer));
    applyLayerVisibility();
    try {
      localStorage.setItem(MODE_KEY, st.mode);
    } catch { /* trình duyệt chặn lưu: chỉ mất ghi nhớ chế độ */ }
  }
  /** Thêm/sửa thiết bị cần thấy thiết bị điện. */
  function ensureDevicesVisible() {
    if (st.mode === "architecture") setMode("design");
  }
  archBtn.addEventListener("click", () => setMode(st.mode === "architecture" ? "design" : "architecture"));
  let savedMode = null;
  try {
    savedMode = localStorage.getItem(MODE_KEY);
  } catch { /* dùng chế độ mặc định */ }
  setMode(savedMode);
  /** Thu gọn công cụ và chip lớp để bản vẽ cao hơn; chỉ ẩn nút, không đổi lớp hay chế độ đang bật. */
  const collapseBtn = $("plan-collapse");
  function setToolsCollapsed(on) {
    $("plan-view").classList.toggle("tools-collapsed", on);
    collapseBtn.textContent = on ? "▼ Công cụ" : "▲ Thu gọn";
    collapseBtn.title = on ? "Mở công cụ và lớp" : "Thu gọn công cụ và lớp";
    collapseBtn.setAttribute("aria-label", collapseBtn.title);
    collapseBtn.setAttribute("aria-expanded", String(!on));
  }
  collapseBtn.addEventListener("click", () => {
    const on = !$("plan-view").classList.contains("tools-collapsed");
    setToolsCollapsed(on);
    try {
      localStorage.setItem(TOOLS_KEY, on ? "1" : "0");
    } catch { /* chỉ mất ghi nhớ */ }
  });
  let savedTools = null;
  try {
    savedTools = localStorage.getItem(TOOLS_KEY);
  } catch { /* mặc định: mở */ }
  setToolsCollapsed(savedTools === "1");
  const legend = $("plan-legend");
  for (const kind of ["outlet", "light", "switch", "junction_box", "appliance", "isolator", "panel", "earth", "lightning", "other"]) {
    const icon = S("svg", { viewBox: "-2.2 -2.2 4.4 4.4", width: 18, height: 18 });
    const g = S("g", { class: `marker sym-${kind}` }, icon);
    drawSymbol(g, kind);
    legend.append(h("span", { class: "legend-item" }, icon, SYMBOL_LABELS[kind]));
  }
  legend.append(
    h("span", { class: "legend-item" }, h("i", { class: "swatch route-circuit" }), "Tuyến mạch nhánh"),
    h("span", { class: "legend-item" }, h("i", { class: "swatch route-feeder" }), "Cáp trục"),
    h("span", { class: "legend-item" }, h("i", { class: "swatch circuit-arc-swatch" }), "Phân mạch (sơ đồ, mũi tên về tủ)"),
    h("span", { class: "legend-item" }, h("i", { class: "swatch ifc-dash" }), "Có sẵn trong IFC"),
  );
  const addBtn = $("plan-add-device");
  const mainBtn = $("plan-main-panel");
  const riserBtn = $("plan-riser");
  const deviceStatus = () => st.drafts.devices && st.drafts.devices.stage_status;
  function updateAddButton() {
    addBtn.disabled = !isEditable(deviceStatus());
    if (addBtn.disabled) setAddMode(false);
  }
  function setAddMode(on) {
    st.addMode = on && !addBtn.disabled;
    addBtn.classList.toggle("on", st.addMode);
    svg.classList.toggle("adding", st.addMode);
  }
  $("edit-mode").addEventListener("change", (e) => {
    st.editMode = e.target.checked;
    svg.classList.toggle("editing", st.editMode);
    if (!st.editMode) cancelPending();
  });
  // F047: kỹ sư bấm "Thêm thiết bị" rồi bấm lên mặt bằng → form đầy đủ, điền sẵn từ playbook.
  addBtn.addEventListener("click", () => {
    cancelPending();
    setAddMode(!st.addMode);
    if (st.addMode) {
      ensureDevicesVisible();
      put(h("h2", {}, "Thêm thiết bị"), h("p", { class: "sub" }, "Bấm vào vị trí cần đặt, bên trong một phòng. Nhấn Esc để thôi."));
    }
  });
  $("plan-fit").addEventListener("click", fit);
  svg.addEventListener("dblclick", fit);
  window.addEventListener("resize", () => st.vb && applyVB());
  // Khung mặt bằng đổi kích thước khi kéo/thu gọn cột bên: vẽ lại ký hiệu theo tỉ lệ mới.
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => st.vb && applyVB()).observe($("plan-stage"));
  window.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (st.pending) cancelPending();
    else if (st.addMode) {
      setAddMode(false);
      select(st.sel);
    }
  });

  const put = (...nodes) => info.replaceChildren(...nodes.flat().filter((n) => n !== null && n !== undefined && n !== false));

  function setStatus(text) {
    $("plan-status").textContent = text || "";
  }
  function showEmpty(text) {
    const box = $("plan-empty");
    box.hidden = !text;
    box.textContent = text || "";
  }

  // --- Tải dữ liệu -----------------------------------------------------------------------------
  async function load(projectId) {
    const same = projectId === st.projectId && st.data;
    st.projectId = projectId;
    if (same) return reloadOverlays();
    const seq = ++st.seq;
    st.data = null;
    st.props.clear();
    st.sel = null;
    st.pending = null;
    svg.replaceChildren();
    $("storey-tabs").replaceChildren();
    showEmpty("Đang trích mặt bằng từ IFC… (lần đầu có thể mất một lúc với file lớn)");
    showHint();
    try {
      const [plan, rooms] = await Promise.all([
        api(`/projects/${projectId}/floor-plan`),
        api(`/projects/${projectId}/rooms`).catch(() => []),
      ]);
      if (seq !== st.seq) return;
      st.data = plan;
      st.rooms = new Map((rooms || []).map((r) => [r.space_id, r]));
      st.storeyNames = new Map(plan.storeys.map((s) => [s.guid, s.name]));
      let bad = 0;
      for (const c of Object.values(plan.summary || {})) for (const [s, n] of Object.entries(c)) if (s !== "ok") bad += n;
      setStatus(bad ? `⚠ ${bad} phần tử IFC không có hình 2D` : "");
      showEmpty(plan.storeys.length ? "" : "IFC không có tầng nào");
      await reloadOverlays(false);
      if (seq !== st.seq) return;
      render(0);
    } catch (error) {
      if (seq !== st.seq) return;
      showEmpty(`Không tải được mặt bằng (${error.message})`);
      report(error);
    }
  }

  async function fetchStage(stage, sections) {
    let draft = null;
    try {
      draft = await api(`/projects/${st.projectId}/stages/${stage}/draft`);
    } catch (error) {
      if (error.status !== 404) throw error;
    }
    const out = { draft, changes: draft ? changeStatusMap(draft) : new Map() };
    await Promise.all(
      sections.map(async (section) => {
        const total = (draft && draft.sections[section]) || 0;
        const items = [];
        for (let offset = 0; offset < total; offset += 1000) {
          const page = await api(
            `/projects/${st.projectId}/stages/${stage}/draft?section=${section}&offset=${offset}&limit=1000`,
          );
          items.push(...page.items);
        }
        out[section] = items;
      }),
    );
    return out;
  }

  async function reloadOverlays(rerender = true) {
    if (!st.projectId) return;
    const projectId = st.projectId;
    const [dev, pan, rou, siz] = await Promise.all([
      fetchStage("devices", ["devices"]),
      fetchStage("panels", ["panels", "circuits", "feeders", "rcd_groups"]),
      fetchStage("routing", ["routes", "containments", "risers", "riser_candidates"]),
      fetchStage("sizing", ["lines"]).catch(() => ({ lines: [] })), // cáp đã chọn (3D, M23)
    ]);
    if (projectId !== st.projectId) return;
    st.drafts = { devices: dev.draft, panels: pan.draft, routing: rou.draft, sizing: siz.draft || null };
    st.overlayProjectId = projectId;
    st.overlay = {
      devices: dev.devices, panels: pan.panels, circuits: pan.circuits, feeders: pan.feeders, rcd_groups: pan.rcd_groups,
      routes: rou.routes, containments: rou.containments, risers: rou.risers, riser_candidates: rou.riser_candidates,
      lines: siz.lines || [],
      changes: { devices: dev.changes, panels: pan.changes, routing: rou.changes },
    };
    updateAddButton();
    updateAddPanelButton();
    updateMainButton();
    updateRiserButton();
    if (rerender && st.data && !st.pending) render(st.cur, true);
    if (onOverlay) onOverlay();
  }

  /** Dữ liệu đã tải cho trình xem 3D (chỉ đọc). */
  function getScene() {
    const overlay = st.overlayProjectId === st.projectId ? st.overlay : {};
    return { projectId: st.projectId, storeys: (st.data && st.data.storeys) || [], overlay, rooms: st.rooms };
  }

  /** Host/engine lưu draft liên tục khi chạy: gom các sự kiện gần nhau thành một lần tải lại. */
  function scheduleReload() {
    clearTimeout(st.reloadTimer);
    st.reloadTimer = setTimeout(() => reloadOverlays().catch(report), 300);
  }

  // --- Vẽ --------------------------------------------------------------------------------------
  function renderTabs() {
    const tabs = $("storey-tabs");
    tabs.replaceChildren();
    st.data.storeys.forEach((s, i) => {
      const count = (st.overlay.devices || []).filter((d) => d.storey_id === s.guid).length;
      const sign = s.elevation >= 0 ? "+" : "";
      const b = h(
        "button",
        { type: "button", class: i === st.cur ? "on" : "", title: `Cao độ ${sign}${s.elevation.toFixed(2)} m` },
        s.name || `Tầng ${i + 1}`,
        h("small", {}, ` ${sign}${s.elevation.toFixed(2)}`),
        count ? h("span", { class: "badge" }, String(count)) : null,
      );
      b.addEventListener("click", () => {
        if (st.place && st.place.riser) { // xem điểm vừa bấm trên tầng khác: giữ nguyên điểm
          render(i);
          drawRiserGhost();
          return renderRiser();
        }
        if (st.place && st.place.pick) cancelPending(); // chọn điểm chỉ đúng trên tầng của đề xuất
        const placing = st.place; // đổi tầng khi đang đặt tủ tổng: giữ chế độ đặt, bỏ điểm cũ
        cancelPending();
        render(i);
        if (placing) startPlace(placing.mounting);
      });
      tabs.append(b);
    });
  }

  function addEntry(key, entry, node) {
    let e = st.entries.get(key);
    if (!e) st.entries.set(key, (e = { ...entry, key, nodes: [] }));
    if (node) {
      node.setAttribute("data-key", key);
      e.nodes.push(node);
    }
    return e;
  }

  function marker(parent, kind, x, y, cls) {
    const g = S("g", { class: `marker sym-${kind} ${cls || ""}` }, parent);
    g._x = x;
    g._y = y;
    drawSymbol(g, kind);
    st.markers.push(g);
    placeMarker(g);
    return g;
  }
  function placeMarker(g) {
    g.setAttribute("transform", `translate(${f(g._x)} ${f(-g._y)}) scale(${st.k})`);
  }
  function statusRing(g, status, locked) {
    if (status) g.insertBefore(S("circle", { r: 1.55, class: `ring ring-${status}` }, g), g.firstChild);
    if (locked) S("circle", { r: 0.32, cx: 1.25, cy: -1.25, class: "lock-dot" }, g);
  }

  // M21: sơ đồ phân mạch — cung nối thiết bị cùng mạch, mũi tên về tủ, vòng màu quanh thiết bị, nhãn.
  function drawCircuit(layer, c) {
    const key = "circuit:" + c.circuit_id;
    const entry = addEntry(key, { kind: "circuit", item: c.item, schematic: c });
    const grp = S("g", { class: "circuit", style: `--cc: ${c.color}` }, layer);
    addEntry(key, entry, grp);
    const arcs = c.segments.map((s) => [s, "circuit-arc"]);
    if (c.homeRun) arcs.push([c.homeRun, "circuit-arc home-run"]);
    for (const [s, cls] of arcs) {
      const d = `M${f(s.x1)} ${f(-s.y1)}Q${f(s.cx)} ${f(-s.cy)} ${f(s.x2)} ${f(-s.y2)}`;
      addEntry(key, entry, S("path", { d, class: cls }, grp));
      addEntry(key, entry, S("path", { d, class: "hit hit-line" }, grp));
    }
    for (const p of c.points) {
      const ring = S("g", { class: "marker circuit-ring" }, grp);
      ring._x = p.x;
      ring._y = p.y;
      S("circle", { r: 1.45 }, ring);
      st.markers.push(ring);
      placeMarker(ring);
    }
    if (c.homeRun) {
      const s = c.homeRun;
      const arrow = S("g", { class: "marker circuit-arrow" }, grp);
      arrow._x = s.x2;
      arrow._y = s.y2;
      const deg = (Math.atan2(-(s.y2 - s.cy), s.x2 - s.cx) * 180) / Math.PI;
      S("path", { d: "M-1.5 0L-2.9 -.6L-2.9 .6Z", transform: `rotate(${f(deg)})` }, arrow);
      st.markers.push(arrow);
      placeMarker(arrow);
      addEntry(key, entry, arrow);
    }
    const text = c.offStorey ? `${c.label} ↗` : c.label;
    const tag = S("g", { class: "marker circuit-tag" }, grp);
    tag._x = c.anchor.x;
    tag._y = c.anchor.y;
    const width = text.length * 0.62 + 0.8;
    S("rect", { x: 1.5, y: -3.3, width: f(width), height: 1.7, rx: 0.2 }, tag);
    S("text", { x: 1.9, y: -2.05, "font-size": 1.1 }, tag).textContent = text;
    st.markers.push(tag);
    placeMarker(tag);
    addEntry(key, entry, tag);
  }

  function render(i, keepView = false) {
    const storey = st.data.storeys[i];
    if (!storey) return;
    const sameStorey = keepView && i === st.cur && st.vb;
    st.cur = i;
    st.entries = new Map();
    st.markers = [];
    st.details = [];
    st.detailScale = 0;
    renderTabs();
    svg.replaceChildren();
    const g = {};
    for (const k of DRAW_ORDER) g[k] = S("g", { class: "layer " + k }, svg);
    st.groups = g;
    const ov = planOverlay(storey.guid, st.overlay);
    renderLayerChips(storey, ov);
    applyLayerVisibility();
    const xs = [];
    const ys = [];
    const grow = (x, y) => {
      xs.push(x);
      ys.push(y);
    };

    for (const rec of drawSequence(storey.elements)) {
      const layer = elementLayer(rec);
      if (rec.electrical || rec.point) {
        // Thiết bị điện, phần tử nối đất/chống sét: dấu chân (nét đứt) + ký hiệu tại điểm.
        if (rec.electrical && ov.hiddenIfcGuids.has(rec.guid)) continue; // thiết bị do hệ thống sinh: vẽ từ draft
        const key = "ifc:" + rec.guid;
        if (rec.geometry.length) addEntry(key, { kind: "ifc", rec }, S("path", { d: elD(rec), class: "shape elec-shape" }, g[layer]));
        addDetail(key, rec, g[layer]);
        if (rec.point) {
          const m = marker(g[layer], symbolKind(rec), rec.point[0], rec.point[1], "from-ifc");
          addEntry(key, { kind: "ifc", rec }, m);
          grow(rec.point[0], rec.point[1]);
        }
        continue;
      }
      if (!rec.geometry.length) continue;
      const key = "ifc:" + rec.guid;
      addEntry(key, { kind: "ifc", rec }, S("path", { d: elD(rec), class: "shape" }, g[layer]));
      addDetail(key, rec, g[layer]);
      if ((layer === "door" || layer === "window") && rec.origin && rec.x_axis && rec.OverallWidth) {
        const [ox, oy] = rec.origin;
        const [ax, ay] = rec.x_axis;
        const w = rec.OverallWidth;
        addEntry(key, {}, S("line", { x1: f(ox), y1: f(-oy), x2: f(ox + ax * w), y2: f(-(oy + ay * w)), class: "hit" }, g[layer]));
      }
      if (layer === "space" && rec.label_point) {
        const [lx, ly] = rec.label_point;
        S("text", { x: f(lx), y: f(-ly), "font-size": 0.32 }, g.label).textContent = rec.long_name || rec.name || "";
        if (rec.area_m2) S("text", { x: f(lx), y: f(-ly + 0.38), "font-size": 0.22, class: "a" }, g.label).textContent = rec.area_m2.toFixed(1) + " m²";
      }
    }

    for (const c of ov.containments) {
      const d = "M" + c.points.map(([x, y]) => f(x) + " " + f(-y)).join("L");
      addEntry("containment:" + c.id, { kind: "containment", item: c.item }, S("path", { d, class: "containment" }, g.containments));
    }
    for (const r of ov.routes) {
      const key = "route:" + r.id;
      const cls = `route route-${r.owner_type}${r.status ? " change-" + r.status : ""}`;
      const entry = addEntry(key, { kind: "route", item: r.item, status: r.status, drag: r.owner_type === "circuit" });
      r.lines.forEach((ln, idx) => {
        const attrs = { x1: f(ln.x1), y1: f(-ln.y1), x2: f(ln.x2), y2: f(-ln.y2) };
        addEntry(key, entry, S("line", { ...attrs, class: cls }, g.routes));
        const hit = S("line", { ...attrs, class: "hit hit-line", "data-seg": idx }, g.routes);
        hit._segment = ln.segment;
        addEntry(key, entry, hit);
        grow(ln.x1, ln.y1);
        grow(ln.x2, ln.y2);
      });
      for (const v of r.verticals) {
        const m = marker(g.routes, "vertical", v.x, v.y, cls);
        m._segment = v.segment;
        addEntry(key, entry, m);
      }
      for (const p of r.item.via_points || []) {
        if (r.lines.some((ln) => Math.abs((ln.segment.start.z + ln.segment.end.z) / 2 - p.z) < 0.5)) {
          addEntry(key, entry, marker(g.routes, "via", p.x, p.y, "via-point"));
        }
      }
    }
    for (const r of ov.risers) {
      const m = marker(g.risers, "riser", r.x, r.y, r.locked ? "riser-locked" : "riser-unconfirmed");
      statusRing(m, null, r.locked);
      addEntry("riser:" + r.id, { kind: "riser", item: r.item, locked: r.locked }, m);
      grow(r.x, r.y);
    }
    for (const r of ov.riserCandidates || []) {
      addEntry("riser:" + r.id, { kind: "riser_candidate", item: r.item, rank: r.rank }, marker(g.risers, "riser", r.x, r.y, "riser-candidate"));
      grow(r.x, r.y);
    }
    for (const c of ov.circuits) drawCircuit(g.circuits, c);
    for (const p of ov.panels) {
      const m = marker(g.panels, "panel", p.x, p.y, p.status ? "change-" + p.status : "");
      statusRing(m, p.status, p.locked);
      S("text", { y: 2.9, "font-size": 1.5, class: "sym-label" }, m).textContent = p.item.name || "";
      addEntry("panel:" + p.id, { kind: "panel", item: p.item, status: p.status, drag: true }, m);
      grow(p.x, p.y);
    }
    for (const d of ov.devices) {
      const m = marker(g[deviceLayer(d.item)], d.kind, d.x, d.y, d.status ? "change-" + d.status : "");
      statusRing(m, d.status, d.locked);
      addEntry("device:" + d.id, { kind: "device", item: d.item, status: d.status, drag: true }, m);
      grow(d.x, d.y);
    }

    drawProposals();

    let b = storey.bounds;
    if (b) {
      grow(b[0], b[1]);
      grow(b[2], b[3]);
    }
    b = xs.length ? [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] : [0, 0, 10, 10];
    const pad = 1;
    st.base = { x: b[0] - pad, y: -b[3] - pad, w: b[2] - b[0] + 2 * pad, h: b[3] - b[1] + 2 * pad };
    if (!sameStorey) st.vb = { ...st.base };
    applyVB();
    const lights = ov.devices.filter((d) => deviceLayer(d.item) === "lighting").length;
    const counts = `${storey.elements.length} phần tử IFC · ${ov.devices.length - lights} thiết bị · ${lights} đèn · ${ov.panels.length} tủ · ${ov.routes.length} tuyến`;
    $("plan-counts").textContent = counts;
    if (st.sel && st.entries.has(st.sel)) select(st.sel);
    else {
      st.sel = null;
      showHint();
    }
  }

  /** Nét chi tiết nằm trên dấu chân, không nhận chuột: bấm chọn vẫn theo dấu chân. */
  function addDetail(key, rec, group) {
    if (!rec.lines || !rec.lines.length || !rec.geometry.length) return;
    const shape = group.lastChild;
    const lines = S("path", { d: linesD(rec), class: "detail" }, group);
    addEntry(key, {}, lines);
    st.details.push({ shape, lines, size: longSide(rec), minPx: detailMinPx(rec.lines), on: null });
  }
  function applyDetail(pxPerM) {
    if (pxPerM === st.detailScale) return;
    st.detailScale = pxPerM;
    for (const d of st.details) {
      const on = showsDetail(d.size, d.minPx, pxPerM);
      if (on === d.on) continue;
      d.on = on;
      d.lines.style.display = on ? "" : "none";
      d.shape.classList.toggle("lined", on);
    }
  }

  function applyVB() {
    const vb = st.vb;
    svg.setAttribute("viewBox", [vb.x, vb.y, vb.w, vb.h].map(f).join(" "));
    const w = svg.clientWidth || 800;
    const hgt = svg.clientHeight || 600;
    const mPerPx = Math.max(vb.w / w, vb.h / hgt);
    st.k = mPerPx * SYMBOL_PX;
    applyDetail(1 / mPerPx);
    for (const m of st.markers) placeMarker(m);
  }
  function fit() {
    if (st.base) {
      st.vb = { ...st.base };
      applyVB();
    }
  }

  // --- Zoom, kéo màn hình, kéo thả thiết bị ----------------------------------------------------
  function toSvg(e) {
    const p = svg.createSVGPoint();
    p.x = e.clientX;
    p.y = e.clientY;
    return p.matrixTransform(svg.getScreenCTM().inverse());
  }
  svg.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      if (!st.vb) return;
      const k = e.deltaY < 0 ? 0.85 : 1 / 0.85;
      const p = toSvg(e);
      const vb = st.vb;
      st.vb = { x: p.x - (p.x - vb.x) * k, y: p.y - (p.y - vb.y) * k, w: vb.w * k, h: vb.h * k };
      applyVB();
    },
    { passive: false },
  );

  svg.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !st.vb) return;
    const node = e.target.closest && e.target.closest("[data-key]");
    const key = node ? node.getAttribute("data-key") : null;
    const entry = key ? st.entries.get(key) : null;
    let drag = st.editMode && !st.addMode && entry && entry.drag && !st.pending ? entry : null;
    if (key === "ghost" && st.pending && st.pending.form) drag = entry; // ký hiệu của form đang mở
    let z = null;
    if (drag && drag.kind === "route") {
      const seg = node._segment;
      if (seg) z = (seg.start.z + seg.end.z) / 2;
      else drag = null; // điểm via đã có: chỉ chọn, không kéo
    }
    st.ptr = { x: e.clientX, y: e.clientY, moved: false, key, drag, node, z };
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener("pointermove", (e) => {
    const ptr = st.ptr;
    if (!ptr) return hover(e);
    const dx = e.clientX - ptr.x;
    const dy = e.clientY - ptr.y;
    if (!ptr.moved && Math.hypot(dx, dy) < 5) return;
    ptr.moved = true;
    tip.style.display = "none";
    if (ptr.drag) {
      const p = toSvg(e);
      moveGhost(ptr, p.x, -p.y);
      return;
    }
    svg.classList.add("drag");
    const s = svg.getScreenCTM().a;
    st.vb.x -= dx / s;
    st.vb.y -= dy / s;
    ptr.x = e.clientX;
    ptr.y = e.clientY;
    applyVB();
  });
  svg.addEventListener("pointerup", (e) => {
    const ptr = st.ptr;
    st.ptr = null;
    svg.classList.remove("drag");
    if (!ptr) return;
    if (!ptr.moved && st.place) {
      const p = toSvg(e);
      const point = { x: p.x, y: -p.y };
      if (st.place.pick) return pickedPoint(point);
      return (st.place.riser ? checkRiser : checkPlace)(point);
    }
    if (!ptr.moved && st.addMode && !st.pending) {
      const p = toSvg(e);
      return openAddForm({ x: p.x, y: -p.y });
    }
    if (st.pending && st.pending.form && (!ptr.moved || ptr.drag)) {
      const p = toSvg(e);
      return moveFormPoint({ x: p.x, y: -p.y });
    }
    if (!ptr.moved) return st.pending ? undefined : select(ptr.key);
    if (ptr.drag && ptr.ghost) {
      const p = toSvg(e);
      if (ptr.drag.kind === "device") {
        return openDeviceForm(ptr.drag.item, formPoint({ x: p.x, y: -p.y }));
      }
      startPending(ptr.drag, { x: p.x, y: -p.y, z: ptr.z }, ptr.key);
    }
  });
  svg.addEventListener("pointercancel", () => {
    st.ptr = null;
    svg.classList.remove("drag");
  });
  svg.addEventListener("mouseleave", () => (tip.style.display = "none"));

  function moveGhost(ptr, x, y) {
    if (ptr.drag.kind === "route") {
      if (!ptr.ghost) ptr.ghost = marker(svg.querySelector(".layer.ghost"), "via", x, y, "ghost");
      ptr.ghost._x = x;
      ptr.ghost._y = y;
      placeMarker(ptr.ghost);
      return;
    }
    const node = ptr.drag.nodes[0];
    ptr.ghost = node;
    node.classList.add("dragging");
    node._x = x;
    node._y = y;
    placeMarker(node);
  }

  function hover(e) {
    const node = e.target.closest && e.target.closest("[data-key]");
    const entry = node && st.entries.get(node.getAttribute("data-key"));
    if (!entry) {
      tip.style.display = "none";
      return;
    }
    tip.textContent = titleOf(entry);
    tip.style.display = "block";
    tip.style.left = e.clientX + 14 + "px";
    tip.style.top = e.clientY + 14 + "px";
  }

  // --- Chọn + bảng thông tin -------------------------------------------------------------------
  const roomLabel = (spaceId) => {
    const r = st.rooms.get(spaceId);
    if (!r) return spaceId ? (st.rooms.size ? "Hành lang (IFC không có phòng)" : spaceId) : "—";
    return r.long_name && r.long_name !== r.name ? `${r.name} – ${r.long_name}` : r.name;
  };
  const panelName = (panelId) => {
    const p = (st.overlay.panels || []).find((x) => x.panel_id === panelId);
    return p ? p.name : panelId || "—";
  };
  function titleOf(entry) {
    if (entry.kind === "ifc") return entry.rec.long_name || entry.rec.name || entry.rec.type;
    if (entry.kind === "ghost") return "Vị trí đang nhập · kéo để đổi";
    if (entry.kind === "device") return `${deviceName(entry.item)} · ${roomLabel(entry.item.space_id)}`;
    if (entry.kind === "panel") return `Tủ ${entry.item.name}`;
    if (entry.kind === "circuit") {
      const sc = entry.schematic;
      const where = sc && sc.offStorey ? ` · tủ ${sc.offStorey} ở tầng khác` : "";
      return `Mạch ${circuitLabel(entry.item, st.overlay.panels)} · ${entry.item.name}${where}`;
    }
    if (entry.kind === "route") return `Tuyến ${ownerName(entry.item)}`;
    if (entry.kind === "containment") return `${entry.item.kind} ${entry.item.containment_id}`;
    if (entry.kind === "riser") return `Trục đứng ${entry.item.riser_id}`;
    if (entry.kind === "riser_candidate") return `Ứng viên trục #${entry.rank} · ${entry.item.riser_id}`;
    return entry.key;
  }
  function ownerName(route) {
    if (route.owner_type === "circuit") {
      const c = (st.overlay.circuits || []).find((x) => x.circuit_id === route.owner_id);
      return c ? c.name : route.owner_id;
    }
    const fd = (st.overlay.feeders || []).find((x) => x.feeder_id === route.owner_id);
    return fd ? fd.name : route.owner_id;
  }

  function select(key) {
    for (const e of st.entries.values()) for (const n of e.nodes) n.classList.remove("sel", "circuit-member");
    st.sel = key && st.entries.has(key) ? key : null;
    svg.classList.toggle("circuit-focus", Boolean(st.sel && st.sel.startsWith("circuit:")));
    if (!st.sel) return showHint();
    const entry = st.entries.get(st.sel);
    for (const n of entry.nodes) n.classList.add("sel");
    if (entry.kind === "circuit") {
      // M21: thiết bị của mạch đang chọn nổi bật, các mạch khác mờ đi (CSS #plan.circuit-focus)
      for (const id of entry.item.device_ids || []) {
        const dev = st.entries.get("device:" + id);
        if (dev) for (const n of dev.nodes) n.classList.add("circuit-member");
      }
    }
    showInfo(entry);
  }

  function showHint() {
    const lines = [
      "Bấm vào phòng, tường, cửa, nội thất, thiết bị, tủ điện hoặc tuyến cáp để xem thông tin. Bấm chip lớp để ẩn/hiện.",
      "Cuộn chuột để zoom, kéo để di chuyển, bấm đúp để vừa khung.",
      "Bấm một thiết bị, tủ, mạch hoặc tuyến rồi chọn Sửa hoặc Xóa; bấm “Thêm thiết bị” để đặt thiết bị mới. Ctrl+Z hoàn tác, Ctrl+Y làm lại.",
      "Bật “Kéo thả” rồi kéo thiết bị/tủ để dời vị trí, hoặc kéo một tuyến mạch nhánh để thêm điểm đi qua. Mỗi lần thả cần xác nhận trước khi ghi vào draft.",
    ];
    put(h("details", { class: "plan-help" }, h("summary", {}, "Cách dùng mặt bằng"), ...lines.map((t) => h("p", { class: "sub" }, t))));
  }

  function header(title, source) {
    return [h("h2", {}, title), h("div", { class: "sub" }, source)];
  }
  function draftBadge(stage) {
    const d = st.drafts[stage];
    return d ? `Draft ${STAGE_LABELS[stage]} v${d.version} · ${d.review_status}` : STAGE_LABELS[stage];
  }
  function changeCell(entry) {
    if (!entry.status) return undefined;
    return h("span", { class: `change change-${entry.status}` }, CHANGE_LABELS[entry.status] || entry.status);
  }
  function allFields(section, item) {
    return h("details", {}, h("summary", {}, "Tất cả trường"), table(contentFields(section, item)));
  }

  /** Lỗi/cảnh báo của một phần tử trong lần kiểm tra draft gần nhất. */
  function issueList(stage, entityId) {
    const draft = st.drafts[stage];
    const issues = ((draft && draft.validation && draft.validation.issues) || []).filter((i) => i.entity_id === entityId);
    if (!issues.length) return null;
    return h("ul", { class: "entity-issues" }, ...issues.map((i) => h("li", { class: `sev-${i.severity}` }, i.message)));
  }

  function deviceActions(item) {
    const block = editBlock(deviceStatus());
    if (!block) {
      return h(
        "div",
        { class: "actions entity-actions" },
        h("button", { type: "button", class: "primary", "data-act": "edit", onclick: () => openDeviceForm(item) }, "Sửa"),
        h("button", { type: "button", class: "danger", "data-act": "remove", onclick: () => confirmRemove(item) }, "Xóa"),
      );
    }
    return h(
      "div",
      { class: "entity-actions" },
      h("p", { class: "sub warn-text" }, block.text),
    );
  }

  /** Nút Sửa/Xóa của tủ, mạch, tuyến, ống/máng (M11); `more`: nút thêm vào cùng hàng. */
  function entityActions(stage, section, item, more = []) {
    const draft = st.drafts[stage];
    if (!draft) return null;
    const block = editBlock(draft.stage_status);
    if (block) {
      return h(
        "div",
        { class: "entity-actions" },
        h("p", { class: "sub warn-text" }, block.text),
      );
    }
    const { entity_type: type, entity_id: id } = entityOf(section, item);
    const can = sectionActions(stage, section, item);
    return h(
      "div",
      { class: "actions entity-actions" },
      can.edit ? h("button", { type: "button", class: "primary", "data-act": "edit", onclick: () => openEntity(stage, type, id) }, "Sửa") : null,
      ...more,
      can.remove ? h("button", { type: "button", class: "danger", "data-act": "remove", onclick: () => openEntity(stage, type, id, "remove") }, "Xóa") : null,
    );
  }
  /** Từ tuyến: mở form chọn cáp và CB nếu đã có kết quả Tiết diện. */
  function sizingButton(route) {
    const draft = st.drafts.sizing;
    const line = (st.overlay.lines || []).find((l) => l.owner_id === route.owner_id);
    if (!line || !draft || !isEditable(draft.stage_status)) return [];
    return [h("button", { type: "button", "data-act": "sizing", onclick: () => openEntity("sizing", "line", line.owner_id) }, "Chọn cáp, CB")];
  }

  // Dàn nóng ↔ dàn lạnh (M13); máy có sẵn trong IFC không nằm trong danh sách thiết bị thiết kế.
  function linkedNames(item) {
    const devices = st.overlay.devices || [];
    return item.linked_device_ids
      .map((id) => devices.find((d) => d.device_id === id))
      .map((d) => (d ? deviceName(d) : "máy có sẵn trong IFC"))
      .join(", ");
  }

  /** Nút mở mạch: chọn trên mặt bằng nếu mạch có ở tầng này, không thì chuyển tầng (M21). */
  function circuitLink(circuit) {
    return h(
      "button",
      { type: "button", class: "link-btn", title: "Xem mạch", onclick: () => focus("circuit", circuit.circuit_id) },
      `${circuitLabel(circuit, st.overlay.panels)} · ${circuit.name}`,
    );
  }
  function deviceLink(id) {
    const dev = (st.overlay.devices || []).find((d) => d.device_id === id);
    const label = dev ? `${deviceName(dev)} · ${roomLabel(dev.space_id)}` : id;
    return h("li", {}, h("button", { type: "button", class: "link-btn", onclick: () => focus("device", id) }, label));
  }
  /** Bảng thông tin mạch, cụm RCD, cáp trục — dùng cho mặt bằng và tab SLD. */
  function circuitInfo(item, extra) {
    const sections = circuitInfoSections(item, st.overlay);
    put(
      ...header(`Mạch ${circuitLabel(item, st.overlay.panels)}`, `${item.name} · ${draftBadge("panels")}`),
      ...sections.map(([title, rows]) => [h("h3", { class: "kv-h" }, title), table(rows)]).flat(),
      h("details", { open: "" }, h("summary", {}, `Thiết bị (${(item.device_ids || []).length})`),
        h("ul", { class: "list device-links" }, ...(item.device_ids || []).map(deviceLink))),
      issueList("panels", item.circuit_id),
      entityActions("panels", "circuits", item),
      extra,
      allFields("circuits", item),
    );
  }
  function rcdInfo(item, extra) {
    const circuits = (st.overlay.circuits || []).filter((c) => (item.circuit_ids || []).includes(c.circuit_id));
    put(
      ...header(item.name, `Cụm chống dòng rò · tủ ${panelName(item.panel_id)} · ${draftBadge("panels")}`),
      table([
        ["Cách lắp", item.implementation === "shared_rccb" ? "RCCB chung cho cụm" : "RCBO từng mạch"],
        ["IΔn yêu cầu", item.required_idn_ma ? `${item.required_idn_ma} mA` : "—"],
        ["Loại", item.required_type || "—"],
        ["Lý do", item.reason || "—"],
        ["Số mạch", circuits.length],
      ]),
      h("ul", { class: "list device-links" }, ...circuits.map((c) => h("li", {}, circuitLink(c)))),
      issueList("panels", item.rcd_group_id),
      entityActions("panels", "rcd_groups", item),
      extra,
      allFields("rcd_groups", item),
    );
  }
  function feederInfo(item, extra) {
    const kw = (w) => (typeof w === "number" ? `${(w / 1000).toFixed(2)} kW` : "—");
    put(
      ...header(`Cáp trục ${item.name}`, draftBadge("panels")),
      table([
        ["Từ", item.upstream_panel_id ? panelName(item.upstream_panel_id) : "điểm đấu nối nguồn"],
        ["Tới tủ", panelName(item.downstream_panel_id)],
        ["Pha", (item.phases || []).join(", ")],
        ["Công suất đặt", kw(item.p_installed_w)],
        ["Hệ số đồng thời", item.simultaneity_factor ?? "—"],
        ["Công suất tính toán", kw(item.p_demand_w)],
        ["Dòng Ib", typeof item.ib_a === "number" ? `${item.ib_a.toFixed(1)} A` : "—"],
        ["Cáp / CB", "— (chờ stage Tiết diện)"],
      ]),
      issueList("panels", item.feeder_id),
      extra,
      allFields("feeders", item),
    );
  }

  const SECTION_OF = { panel: ["panels", "panel_id"], circuit: ["circuits", "circuit_id"], rcd: ["rcd_groups", "rcd_group_id"], feeder: ["feeders", "feeder_id"], device: ["devices", "device_id"] };
  function findItem(kind, ref) {
    const [section, idKey] = SECTION_OF[kind] || [];
    return section ? (st.overlay[section] || []).find((x) => x[idKey] === ref) || null : null;
  }

  /** Tầng để xem một phần tử: tủ → tầng đặt tủ; mạch → tầng tủ nếu có thiết bị ở đó, không thì tầng có thiết bị. */
  function storeyOf(kind, item) {
    if (!st.data) return -1;
    const idx = (guid) => st.data.storeys.findIndex((s) => s.guid === guid);
    if (kind === "device") return idx(item.storey_id);
    if (kind === "panel") return item.location ? idx(item.storey_id) : -1;
    if (kind === "feeder") return storeyOf("panel", findItem("panel", item.downstream_panel_id) || {});
    if (kind === "rcd") {
      const first = (st.overlay.circuits || []).find((c) => (item.circuit_ids || []).includes(c.circuit_id));
      return first ? storeyOf("circuit", first) : storeyOf("panel", findItem("panel", item.panel_id) || {});
    }
    const devs = (item.device_ids || []).map((id) => findItem("device", id)).filter((d) => d && d.position_m);
    const panel = findItem("panel", item.panel_id);
    if (panel && devs.some((d) => d.storey_id === panel.storey_id)) return idx(panel.storey_id);
    return devs.length ? idx(devs[0].storey_id) : -1;
  }

  /** Chuyển tới tầng chứa phần tử, chọn và zoom vào (dùng cho nút từ tab SLD, danh sách thiết bị). */
  function focus(kind, ref) {
    let item = findItem(kind, ref);
    if (!item || !st.data) return false;
    if (kind === "feeder") return focus("panel", item.downstream_panel_id);
    let key = `${kind}:${ref}`;
    if (kind === "rcd") {
      const first = sortedFirst(item.circuit_ids);
      if (!first) return focus("panel", item.panel_id);
      kind = "circuit";
      item = first;
      key = "circuit:" + first.circuit_id;
    }
    const storey = storeyOf(kind, item);
    if (storey < 0) return false;
    cancelPending();
    if (kind === "circuit" || kind === "device" || kind === "panel") {
      ensureDevicesVisible();
      const layer = kind === "circuit" ? "circuits" : kind === "panel" ? "panels" : null;
      if (layer && st.hidden.has(layer)) {
        st.hidden.delete(layer);
      }
    }
    st.sel = key;
    render(storey, true);
    zoomTo(st.entries.get(key));
    return true;
  }
  function sortedFirst(circuitIds) {
    const list = (st.overlay.circuits || []).filter((c) => (circuitIds || []).includes(c.circuit_id));
    list.sort((a, b) => (a.number || 0) - (b.number || 0));
    return list[0] || null;
  }
  function zoomTo(entry) {
    if (!entry) return;
    const pts = [];
    if (entry.kind === "circuit" && entry.schematic) {
      for (const p of entry.schematic.points) pts.push([p.x, p.y]);
      if (entry.schematic.homeRun) pts.push([entry.schematic.homeRun.x2, entry.schematic.homeRun.y2]);
    } else {
      for (const n of entry.nodes) if (n._x !== undefined) pts.push([n._x, n._y]);
    }
    if (!pts.length || !st.vb) return;
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const pad = 2;
    const w = Math.max(Math.max(...xs) - Math.min(...xs) + 2 * pad, 6);
    const hh = Math.max(Math.max(...ys) - Math.min(...ys) + 2 * pad, 6);
    const cx = (Math.max(...xs) + Math.min(...xs)) / 2;
    const cy = (Math.max(...ys) + Math.min(...ys)) / 2;
    st.vb = { x: cx - w / 2, y: -cy - hh / 2, w, h: hh };
    applyVB();
  }

  /** Thông tin một phần tử của bản nháp Tủ & mạch (từ tab SLD), kèm nút xem trên mặt bằng. */
  function showEntity(kind, ref, onLocate) {
    const item = findItem(kind, ref);
    if (!item) {
      put(h("h2", {}, "Thông tin"), h("p", { class: "sub warn-text" }, "Phần tử này không còn trong bản nháp Tủ & mạch hiện tại (SLD có thể thuộc version cũ)."));
      return false;
    }
    const locate = onLocate && storeyOf(kind, item) >= 0
      ? h("button", { type: "button", class: "primary ghost-btn", "data-act": "locate", onclick: onLocate }, "Xem trên mặt bằng")
      : onLocate ? h("p", { class: "sub muted" }, "Chưa có vị trí trên mặt bằng.") : null;
    if (kind === "circuit") circuitInfo(item, locate);
    else if (kind === "rcd") rcdInfo(item, locate);
    else if (kind === "feeder") feederInfo(item, locate);
    else if (kind === "panel") {
      showInfo({ kind: "panel", item, status: undefined });
      if (locate) info.insertBefore(locate, info.querySelector("details"));
    }
    return true;
  }

  function showInfo(entry) {
    if (entry.kind === "ifc") return showIfc(entry.rec);
    if (entry.kind === "circuit") return circuitInfo(entry.item, null);
    const item = entry.item;
    const locked = (item.meta && item.meta.locked_fields) || [];
    const lockRow = locked.length ? ["Trường đã khóa", locked.join(", ")] : [undefined, undefined];
    if (entry.kind === "device") {
      const circuit = circuitOfDevice(st.overlay.circuits, item.device_id);
      put(
        ...header(deviceName(item), `${draftBadge("devices")} · ${st.storeyNames.get(item.storey_id) || ""}`),
        table([
          ["Loại", SYMBOL_LABELS[symbolKind(item)]],
          ["Lớp IFC", item.ifc_class],
          ["Phòng", roomLabel(item.space_id)],
          ["Vị trí (x, y, z)", fmtPoint(item.position_m)],
          ["Cao độ lắp", item.mounting_height_m !== undefined ? `${fmt(item.mounting_height_m)} m` : undefined],
          ["Công suất", item.p_w !== null && item.p_w !== undefined ? `${fmt(item.p_w)} W` : "—"],
          ["Hệ số công suất", item.power_factor],
          ["Số pha", item.phases_required],
          ["Lớp phụ tải", item.load_class_id],
          ["Mạch", circuit ? circuitLink(circuit) : "chưa phân mạch"],
          ["Điều khiển", (item.controls_device_ids || []).length ? `${item.controls_device_ids.length} thiết bị` : undefined],
          ["Liên kết", (item.linked_device_ids || []).length ? linkedNames(item) : undefined],
          ["Thay đổi", changeCell(entry)],
          lockRow,
          ["GlobalId", item.ifc_global_id],
        ].filter(([k]) => k)),
        issueList("devices", item.device_id),
        deviceActions(item),
        allFields("devices", item),
      );
    } else if (entry.kind === "panel") {
      const loc = item.location || {};
      const env = item.envelope_m || {};
      const circuits = (st.overlay.circuits || []).filter((c) => c.panel_id === item.panel_id);
      put(
        ...header(`Tủ điện ${item.name}`, `${draftBadge("panels")} · ${st.storeyNames.get(item.storey_id) || ""}`),
        table([
          ["Vai trò", { main: "tủ tổng", storey: "tủ tầng", sub: "tủ phụ" }[item.role] || item.role],
          ["Pha", (item.phases || []).join(", ")],
          ["Cấp điện cho tầng", (item.served_storey_ids || []).map((id) => st.storeyNames.get(id) || id).join(", ")],
          ["Kích thước dự kiến", env.width_m ? `${fmt(env.width_m)} × ${fmt(env.height_m)} × ${fmt(env.depth_m)} m` : "—"],
          ["Lắp đặt", loc.mounting === "recessed" ? "âm tường" : loc.mounting === "surface" ? "nổi" : "—"],
          ["Phòng", roomLabel(loc.space_id)],
          ["Vị trí (x, y, z)", fmtPoint(loc.position_m)],
          ["Số mạch", circuits.length],
          ["Thay đổi", changeCell(entry)],
          lockRow,
        ].filter(([k]) => k)),
        circuits.length
          ? h("details", {}, h("summary", {}, `Mạch (${circuits.length})`),
            h("ul", { class: "list device-links" }, ...[...circuits].sort((a, b) => a.number - b.number).map((c) => h("li", {}, circuitLink(c)))))
          : null,
        issueList("panels", item.panel_id),
        entityActions("panels", "panels", item, [
          h("button", { type: "button", "data-act": "add-circuit", onclick: () => openEntity("panels", "circuit", null, "add", { panel_id: item.panel_id }) }, "Thêm mạch"),
        ]),
        allFields("panels", item),
      );
    } else if (entry.kind === "route") {
      const rows = [
        ["Loại", item.owner_type === "circuit" ? "Mạch nhánh" : "Cáp trục (feeder)"],
        ["Thuộc", ownerName(item)],
        ["Từ tủ", panelName(item.from_panel_id)],
        ["Số điểm dừng", (item.stops || []).length],
        ["Dài hình học", `${fmt(item.length_geometric_m)} m`],
        ["Dự phòng", `${fmt(item.length_allowance_m)} m`],
        ["Tổng chiều dài", `${fmt(item.length_total_m)} m`],
        ["Trục đứng", item.riser_id || undefined],
        ["Điểm đi qua", (item.via_points || []).length],
        ["Thay đổi", changeCell(entry)],
        lockRow,
      ].filter(([k]) => k);
      const segs = (item.segments || []).filter((s) => s.storey_id === st.data.storeys[st.cur].guid);
      const segTable = table(segs.map((s) => [ZONE_LABELS[s.zone] || s.zone, `${fmt(s.length_m)} m · ${s.containment_id || "—"}`]));
      const extra = [];
      if (item.owner_type === "circuit" && (item.via_points || []).length) {
        extra.push(
          h("button", { type: "button", class: "ghost-btn", onclick: () => submitOps("routing", [
            { op: "set", entity_type: "route", entity_id: item.route_id, path: "via_points", value: [], reason: "Xóa điểm đi qua trên mặt bằng" },
          ], "route:" + item.route_id) }, "Xóa mọi điểm đi qua"),
        );
      }
      put(
        ...header(`Tuyến ${ownerName(item)}`, draftBadge("routing")),
        table(rows),
        issueList("routing", item.route_id),
        entityActions("routing", "routes", item, sizingButton(item)),
        h("details", { open: "" }, h("summary", {}, `Đoạn trên tầng này (${segs.length})`), segTable),
        ...extra,
        allFields("routes", item),
      );
    } else if (entry.kind === "containment") {
      put(
        ...header(`Ống / máng ${item.containment_id}`, draftBadge("routing")),
        table([["Loại", item.kind], ["Lắp đặt", item.install], ["Số tuyến", (item.route_ids || []).length]]),
        entityActions("routing", "containments", item),
      );
    } else if (entry.kind === "riser" || entry.kind === "riser_candidate") {
      const candidate = entry.kind === "riser_candidate";
      const ops = riserLockOps(st.overlay.routes, st.overlay.panels, item.riser_id);
      const action = candidate || !entry.locked
        ? h("button", {
            type: "button",
            class: "primary ghost-btn",
            disabled: ops.length ? null : "",
            title: ops.length ? "Đặt trục này cho mọi cáp trục và mạch qua tầng rồi khóa lại" : "Chưa có cáp trục hay mạch nào qua tầng",
            onclick: () => submitOps("routing", ops, "riser:" + item.riser_id),
          }, candidate ? "Chọn trục này và khóa" : "Khóa trục này")
        : null;
      put(
        ...header(candidate ? `Ứng viên trục #${entry.rank}` : `Trục đứng ${item.riser_id}`, draftBadge("routing")),
        table([
          ["Trạng thái", candidate ? "Engine gợi ý, chưa chọn" : entry.locked ? "Kỹ sư đã chọn và khóa" : "Engine chọn tạm (điểm tốt nhất), chưa khóa"],
          ["Mã trục", item.riser_id],
          ["Kiểu", { shaft_space: "hộp kỹ thuật", wall_chase: "rãnh tường", stair_wall: "tường cầu thang", engineer: "kỹ sư đặt" }[item.kind] || item.kind],
          ["Điểm trục", fmtPoint(item.axis_point_m)],
          ["Qua tầng", (item.storey_ids || []).map((id) => st.storeyNames.get(id) || id).join(", ")],
          ["Điểm số (thấp = tốt)", item.score],
          ...riserCables(st.overlay.routes, st.overlay.panels, item.riser_id, ownerName).map((c) => [c.label, c.text]),
          ["Số tuyến sẽ đổi", candidate || !entry.locked ? ops.length : undefined],
        ].filter(([, v]) => v !== undefined)),
        action,
      );
    }
  }

  async function showIfc(rec) {
    const guid = rec.guid;
    const rows = [["Lớp IFC", rec.type]];
    if (rec.type === "IfcSpace") {
      rows.push(["Số phòng", rec.name]);
      if (rec.area_m2) rows.push(["Diện tích (hình vẽ)", rec.area_m2 + " m²"]);
    } else if (rec.name) rows.push(["Tên", rec.name]);
    if (rec.host_storey) rows.push(["Gán ở tầng (IFC)", `${rec.host_storey.name} — vẽ ở đây vì đi qua mặt cắt tầng này`]);
    if (rec.electrical || rec.point) {
      rows.push(["Ký hiệu", SYMBOL_LABELS[symbolKind(rec)]]);
      if (rec.predefined_type) rows.push(["PredefinedType", rec.predefined_type]);
      if (rec.point) rows.push(["Vị trí (x, y)", rec.point.map((v) => v.toFixed(3)).join(", ") + " m"]);
      if (rec.origin_z !== undefined) rows.push(["Cao độ gốc", rec.origin_z + " m"]);
      if (rec.status !== "ok") rows.push(["Hình học", rec.status]);
    }
    if (rec.OverallWidth) rows.push(["Rộng × cao", rec.OverallWidth + " × " + rec.OverallHeight + " m"]);
    if (rec.geometry_mode) rows.push(["Hình vẽ lấy từ", rec.geometry_mode === "section" ? "mặt cắt" : "dấu chân"]);
    if (rec.lines_source) rows.push(["Nét nội thất", rec.lines_source === "symbol" ? "ký hiệu vẽ sẵn" : "nét chiếu từ mẫu 3D"]);
    const layerLabel = (PLAN_LAYER_LABEL[elementLayer(rec)] || "").toLowerCase();
    const source = `${rec.electrical ? "Thiết bị điện có sẵn trong IFC" : "IFC kiến trúc"} · lớp ${layerLabel} · ${st.data.storeys[st.cur].name}`;
    const render = (props) => {
      if (st.sel !== "ifc:" + guid) return;
      const p = props || {};
      const ps = p.psets || {};
      const all = [...rows];
      if (p.type_name) all.splice(1, 0, ["Kiểu", p.type_name]);
      if (ps.BaseQuantities) for (const [k, v] of Object.entries(ps.BaseQuantities)) if (k !== "id") all.push([k, v]);
      for (const [n, set] of Object.entries(ps)) {
        if (/^Pset_.*Common$/.test(n)) for (const [k, v] of Object.entries(set)) if (k !== "id" && v !== "") all.push([k, v]);
      }
      all.push(["GlobalId", guid]);
      put(...header(rec.long_name || rec.name || rec.type, source), table(all));
      const names = Object.keys(ps);
      if (names.length) {
        const box = h("details", {}, h("summary", {}, `Tất cả thuộc tính (${names.length} nhóm)`));
        for (const n of names) {
          const items = Object.entries(ps[n]).filter(([k, v]) => k !== "id" && v !== "");
          if (items.length) box.append(h("details", {}, h("summary", {}, `${n} (${items.length})`), table(items)));
        }
        info.append(box);
      } else if (props === null) info.append(h("p", { class: "sub" }, "Đang tải thuộc tính…"));
    };
    if (st.props.has(guid)) return render(st.props.get(guid));
    render(null);
    try {
      const props = await api(`/projects/${st.projectId}/floor-plan/properties/${encodeURIComponent(guid)}`);
      st.props.set(guid, props);
      render(props);
    } catch (error) {
      st.props.set(guid, {});
      render({});
    }
  }

  // --- Kéo thả: xác nhận rồi ghi draft/operations ----------------------------------------------
  function startPending(entry, point, key) {
    st.pending = { entry, point, key };
    const stage = DRAG_STAGE[entry.kind];
    const draft = st.drafts[stage];
    const what = entry.kind === "route" ? `Thêm điểm đi qua cho tuyến ${ownerName(entry.item)}` : `Dời ${titleOf(entry)}`;
    const reason = h("input", { value: "Kéo thả trên mặt bằng", maxlength: "500" });
    const msg = h("p", { class: "sub" });
    const save = h("button", { type: "button", class: "primary" }, "Lưu vào draft");
    const cancel = h("button", { type: "button" }, "Hủy");
    cancel.addEventListener("click", cancelPending);
    save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        const op = dragOperation(entry.kind, entry.item, point, reason.value);
        await submitOps(stage, [op], key);
      } catch (error) {
        msg.textContent = `Không lưu được: ${error.message}`;
        msg.classList.add("error-text");
        save.disabled = false;
      }
    });
    put(
      h("h2", {}, "Xác nhận thay đổi"),
      h("div", { class: "sub" }, `${draftBadge(stage)}`),
      table([
        ["Thao tác", what],
        ["Vị trí mới (x, y)", `${point.x.toFixed(3)}, ${point.y.toFixed(3)} m`],
        ["Cao độ z", entry.kind === "route" ? `${point.z.toFixed(3)} m (theo đoạn tuyến)` : "giữ nguyên"],
      ]),
      h("label", { class: "field" }, "Lý do", reason),
      h("div", { class: "actions" }, save, cancel),
      draft ? null : h("p", { class: "sub error-text" }, "Stage chưa có draft để sửa."),
      draft && editBlock(draft.stage_status)
        ? h("p", { class: "sub warn-text" }, editBlock(draft.stage_status).text)
        : null,
      msg,
    );
    reason.focus();
  }

  // --- Form thêm/sửa/xóa thiết bị (§8.3.1, F047) -------------------------------------------------
  const currentStorey = () => st.data && st.data.storeys[st.cur];
  function formPoint(point) {
    const space = spaceAt(currentStorey(), point.x, point.y);
    const values = { x_m: Math.round(point.x * 1000) / 1000, y_m: Math.round(point.y * 1000) / 1000 };
    return space ? { ...values, space_id: space.guid } : values;
  }

  /** Ký hiệu vàng tại vị trí trong form; chỉ vẽ khi vị trí thuộc tầng đang xem. */
  function previewForm(values) {
    const layer = svg.querySelector(".layer.ghost");
    if (!layer || !st.pending || !st.pending.form) return;
    layer.replaceChildren();
    const old = new Set(st.pending.ghosts);
    st.markers = st.markers.filter((m) => !old.has(m));
    st.entries.delete("ghost");
    st.pending.ghosts = [];
    const storey = currentStorey() || {};
    if (st.pending.pick === "via") {
      for (const p of values.via_points || []) {
        if (!Number.isFinite(p.x) || !Number.isFinite(p.y) || (p.storey_id && p.storey_id !== storey.guid)) continue;
        st.pending.ghosts.push(marker(layer, "via", p.x, p.y, "ghost"));
      }
      return;
    }
    if (!st.pending.pick) return;
    const here = st.pending.pick === "panel"
      ? values.storey_id === storey.guid
      : (storey.elements || []).some((rec) => rec.guid === values.space_id);
    if (!here || typeof values.x_m !== "number" || typeof values.y_m !== "number") return;
    const symbol = st.pending.pick === "panel" ? "panel" : values.device_type || "outlet";
    const ghost = marker(layer, symbol, values.x_m, values.y_m, "ghost form-ghost");
    addEntry("ghost", { kind: "ghost", drag: true }, ghost);
    st.pending.ghosts.push(ghost);
  }

  /**
   * Mở form của backend ở cột phải. `pick`: bấm mặt bằng để đổi gì — "device" | "panel" (vị trí), "via" (thêm
   * điểm đi qua), null (form không có vị trí).
   */
  function openForm({ stage, type, id, initial, key, reason: defaultReason, pick, hint }) {
    st.pending = { entry: null, key, form: null, ghosts: [], pick };
    const pending = st.pending;
    pending.form = openEntityForm(info, {
      initial,
      defaultReason,
      hint,
      roomLabel,
      load: (values) =>
        api(`/projects/${st.projectId}/stages/${stage}/draft/form`, { method: "POST", json: { entity_type: type, entity_id: id, values } }),
      onPreview: (values) => st.pending === pending && previewForm(values),
      onCancel: cancelPending,
      onSave: async (values, reason, form) => {
        const saved = await submitOps(stage, [formOperation(type, id, values, reason)], key, form.draft_version);
        if (id) return;
        const added = new Set(((saved.diff && saved.diff.changes) || []).filter((c) => c.change === "added").map((c) => c.entity_id));
        if (type !== "device") {
          const [section, idKey] = SECTION_OF[type] || [];
          const item = (st.overlay[section] || []).find((x) => added.has(x[idKey]));
          if (item && !focus(type, item[idKey])) showEntity(type, item[idKey]);
          return;
        }
        // Thiết bị tiêu thụ thêm kèm điểm chờ tự sinh: chọn đúng thiết bị kỹ sư vừa thêm.
        const device = (st.overlay.devices || []).find((d) => added.has(d.device_id) && /:K\d+$/.test(d.proposed_id));
        if (device) select("device:" + device.device_id);
      },
    });
  }

  const HINTS = {
    panel: "Bấm sát mặt tường trên mặt bằng để đặt tủ, hoặc gõ X, Y. Chỉ ghi khi bấm Lưu.",
    via: "Bấm trên mặt bằng để thêm điểm đi qua. Chỉ ghi khi bấm Lưu.",
    none: "Trường đã sửa được khóa lại, lần chạy sau engine giữ nguyên. Chỉ ghi khi bấm Lưu.",
  };
  /** Bấm mặt bằng khi form đang mở thì đổi gì: vị trí tủ tầng, điểm đi qua của mạch nhánh, hoặc không gì cả. */
  function pickFor(stage, type, id) {
    if (stage === "panels" && type === "panel") {
      const found = id && findItem("panel", id);
      return found && found.role === "main" ? null : "panel";
    }
    if (stage === "routing" && type === "route") {
      const route = (st.overlay.routes || []).find((r) => r.route_id === id);
      return route && route.owner_type === "circuit" ? "via" : null;
    }
    return null;
  }
  /** Mở form thêm/sửa hoặc hộp xác nhận xóa của tủ, mạch, nhóm RCD, tuyến, ống/máng, tiết diện (M11). */
  function openEntity(stage, type, id, action = "edit", initial = {}) {
    if (!st.drafts[stage] || !st.data) return false;
    cancelPending();
    setAddMode(false);
    const key = id && st.entries.has(`${type}:${id}`) ? `${type}:${id}` : null;
    if (action === "remove") {
      const item = findItem(type, id);
      if (item) confirmRemoveEntity(stage, type, item);
      return Boolean(item);
    }
    const pick = pickFor(stage, type, id);
    const start = type === "panel" && !id ? { storey_id: (currentStorey() || {}).guid, ...initial } : initial;
    openForm({ stage, type, id, initial: start, key, pick, hint: HINTS[pick || "none"], reason: id ? "Kỹ sư sửa thông tin" : "Kỹ sư thêm mới" });
    return true;
  }

  function confirmRemoveEntity(stage, type, item) {
    const { entity_id: id } = entityOf(`${type}s`, item);
    st.pending = { entry: null, key: `${type}:${id}` };
    const label = type === "panel" ? "tủ" : "mạch";
    const reason = h("input", { value: `Kỹ sư xóa ${label}`, maxlength: "500" });
    const msg = h("p", { class: "sub", role: "status" });
    const remove = h("button", { type: "button", class: "danger", "data-act": "confirm-remove" }, `Xóa ${label}`);
    remove.addEventListener("click", async () => {
      remove.disabled = true;
      msg.textContent = "Đang kiểm tra và lưu…";
      try {
        await submitOps(stage, [removeOperation(type, id, reason.value)], null);
      } catch (error) {
        msg.textContent = `Không xóa được: ${error.message}`;
        msg.classList.add("error-text");
        remove.disabled = false;
      }
    });
    put(
      h("h2", {}, `Xóa ${label} ${item.name}?`),
      h("p", { class: "sub warn-text" }, removalNote(type, item, st.overlay)),
      h("p", { class: "sub" }, "Có thể hoàn tác bằng Ctrl+Z."),
      h("label", { class: "field" }, "Lý do", reason),
      h("div", { class: "actions entity-actions" }, remove, h("button", { type: "button", onclick: cancelPending }, "Hủy")),
      msg,
    );
  }

  function openDeviceForm(item, moved = {}) {
    openForm({
      stage: "devices", type: "device", id: item.device_id, initial: moved, key: "device:" + item.device_id,
      pick: "device", reason: "Kỹ sư sửa thông tin thiết bị",
    });
  }

  function openAddForm(point) {
    const values = formPoint(point);
    if (!values.space_id) {
      put(h("h2", {}, "Thêm thiết bị"), h("p", { class: "sub warn-text" }, "Điểm vừa bấm không nằm trong phòng nào. Bấm vào bên trong một phòng."));
      return;
    }
    setAddMode(false);
    openForm({
      stage: "devices", type: "device", id: null, initial: { device_type: "outlet", ...values }, key: null,
      pick: "device", reason: "Kỹ sư thêm thiết bị",
    });
  }

  function moveFormPoint(point) {
    const { pick, form } = st.pending;
    if (!pick) return undefined; // form không có vị trí (mạch, cỡ cáp…)
    const storeyId = (currentStorey() || {}).guid;
    if (pick === "via") return form.addPoint(point, storeyId);
    return form.setPoint(point, formPoint(point).space_id, storeyId);
  }

  function confirmRemove(item) {
    const key = "device:" + item.device_id;
    st.pending = { entry: null, key };
    const circuit = circuitOfDevice(st.overlay.circuits, item.device_id);
    const reason = h("input", { value: "Kỹ sư xóa thiết bị", maxlength: "500" });
    const msg = h("p", { class: "sub", role: "status" });
    const remove = h("button", { type: "button", class: "danger", "data-act": "confirm-remove" }, "Xóa thiết bị");
    remove.addEventListener("click", async () => {
      remove.disabled = true;
      msg.textContent = "Đang kiểm tra và lưu…";
      try {
        await submitOps("devices", [removeOperation("device", item.device_id, reason.value)], null);
      } catch (error) {
        msg.textContent = `Không xóa được: ${error.message}`;
        msg.classList.add("error-text");
        remove.disabled = false;
      }
    });
    put(
      h("h2", {}, `Xóa ${deviceName(item)}?`),
      h("p", { class: "sub" }, `${roomLabel(item.space_id)}. Chạy lại giai đoạn sẽ không đặt lại thiết bị này. Có thể hoàn tác bằng Ctrl+Z.`),
      circuit ? h("p", { class: "sub warn-text" }, `Đang thuộc mạch ${circuit.name}: cần đối soát Tủ & mạch sau khi duyệt.`) : null,
      h("label", { class: "field" }, "Lý do", reason),
      h("div", { class: "actions entity-actions" }, remove, h("button", { type: "button", onclick: cancelPending }, "Hủy")),
      msg,
    );
  }

  // --- M20: kỹ sư đặt / dời tủ tổng ---------------------------------------------------------------
  const panelStatus = () => st.drafts.panels && st.drafts.panels.stage_status;
  function updateMainButton() {
    const main = mainPanelOf(st.overlay.panels);
    mainBtn.hidden = st.stage !== "panels";
    mainBtn.textContent = main ? "Dời tủ tổng" : "Đặt tủ tổng";
    const status = panelStatus();
    const block = status && status !== "not_started" ? editBlock(status) : null;
    mainBtn.disabled = Boolean(block);
    mainBtn.title = block ? block.text : "Bấm nút này rồi bấm sát mặt tường để đặt hoặc dời tủ tổng";
    if ((mainBtn.hidden || mainBtn.disabled) && st.place && !st.place.riser && !st.place.pick) cancelPending();
  }
  const addPanelBtn = $("plan-add-panel");
  function updateAddPanelButton() {
    addPanelBtn.hidden = st.stage !== "panels" || !mainPanelOf(st.overlay.panels);
    addPanelBtn.disabled = !isEditable(panelStatus());
  }
  addPanelBtn.addEventListener("click", () => openEntity("panels", "panel", null, "add"));
  mainBtn.addEventListener("click", () => {
    if (st.place) return cancelPending();
    cancelPending();
    setAddMode(false);
    const main = mainPanelOf(st.overlay.panels);
    startPlace((main && main.location.mounting) || "recessed");
  });

  function startPlace(mounting) {
    st.place = { mounting, point: null, check: null, ghost: null, seq: 0, busy: false, message: "", error: false };
    st.pending = { key: st.sel, place: true };
    svg.classList.add("adding");
    mainBtn.classList.add("on");
    renderPlace();
  }

  function renderPlace() {
    const pl = st.place;
    if (!pl) return;
    const main = mainPanelOf(st.overlay.panels);
    const mountings = h("div", { class: "seg", role: "group", "aria-label": "Cách lắp" });
    for (const [value, label] of Object.entries(MOUNTING_LABELS)) {
      mountings.append(h("button", {
        type: "button", class: value === pl.mounting ? "on" : "", "data-mounting": value,
        onclick: () => {
          pl.mounting = value;
          if (pl.point) checkPlace(pl.point);
          else renderPlace();
        },
      }, label));
    }
    const save = h("button", { type: "button", class: "primary", "data-act": "save-main-panel" }, "Lưu vị trí");
    save.disabled = pl.busy || !pl.check;
    save.addEventListener("click", () => savePlace().catch((error) => {
      pl.busy = false;
      pl.message = `Không lưu được: ${error.message}`;
      pl.error = true;
      renderPlace();
    }));
    const verdict = pl.check && !pl.busy ? mainPanelVerdict(pl.check) : null;
    const cls = pl.error || (verdict && !verdict.ok) ? "sub error-text" : verdict ? "sub ok-text" : "sub";
    put(
      h("h2", {}, main ? "Dời tủ tổng" : "Đặt tủ tổng"),
      h("p", { class: "sub" }, "Bấm sát mặt tường, ở chỗ muốn đặt tủ. Bấm chỗ khác để thử lại. Esc để thôi."),
      main ? h("p", { class: "sub" }, `Đang ở: ${roomLabel(main.location.space_id)}, ${st.storeyNames.get(main.storey_id) || ""}.`) : null,
      h("label", { class: "field" }, "Cách lắp", mountings),
      h("p", { class: cls, role: "status" }, pl.message || (verdict ? verdict.text : "Chưa chọn vị trí.")),
      h("div", { class: "actions entity-actions" }, save, h("button", { type: "button", onclick: cancelPending }, "Hủy")),
      main && main.location ? h("p", { class: "sub" }, "Dời tủ tổng sau khi đã chạy thì bản nháp cũ, cần bấm Chạy lại.") : null,
    );
  }

  function drawPlaceGhost(point, ok) {
    const pl = st.place;
    if (pl.ghost) pl.ghost.remove();
    pl.ghost = null;
    if (!point) return;
    const layer = svg.querySelector(".layer.ghost");
    if (!layer) return;
    pl.ghost = marker(layer, "panel", point.x, point.y, `ghost main-ghost ${ok === null ? "" : ok ? "fits" : "bad"}`);
  }

  async function checkPlace(point) {
    const pl = st.place;
    const storey = st.data && st.data.storeys[st.cur];
    if (!pl || !storey) return;
    const seq = ++pl.seq;
    pl.point = point;
    pl.check = null;
    pl.busy = true;
    pl.error = false;
    pl.message = "Đang kiểm tra vị trí… Lần đầu với IFC lớn có thể mất khoảng nửa phút để đọc tường và cửa.";
    drawPlaceGhost(point, null);
    renderPlace();
    const draft = st.drafts.panels;
    try {
      const out = await api(`/projects/${st.projectId}/stages/panels/main-panel`, {
        method: "POST",
        json: mainPanelRequest(storey.guid, point, pl.mounting, draft && draft.version, true),
      });
      if (st.place !== pl || seq !== pl.seq) return;
      pl.check = out.check;
      pl.message = "";
      drawPlaceGhost(out.check.location.position_m, out.check.fits);
    } catch (error) {
      if (st.place !== pl || seq !== pl.seq) return;
      pl.message = error.message;
      pl.error = true;
      drawPlaceGhost(null);
    }
    pl.busy = false;
    renderPlace();
  }

  async function savePlace() {
    const pl = st.place;
    const storey = st.data && st.data.storeys[st.cur];
    if (!pl || !pl.point || !storey) return;
    pl.busy = true;
    pl.message = "Đang lưu…";
    renderPlace();
    const draft = st.drafts.panels;
    const out = await api(`/projects/${st.projectId}/stages/panels/main-panel`, {
      method: "POST",
      json: mainPanelRequest(storey.guid, pl.point, pl.mounting, draft && draft.version, false),
    });
    stopPlace();
    st.pending = null;
    await reloadOverlays(false);
    const main = mainPanelOf(st.overlay.panels);
    st.sel = main ? "panel:" + main.panel_id : null;
    render(st.cur, true);
    if (onEdited) await onEdited("panels");
    return out;
  }

  // --- M24: kỹ sư tự đặt trục đứng ----------------------------------------------------------------
  function updateRiserButton() {
    const draft = st.drafts.routing;
    riserBtn.hidden = st.stage !== "routing" || !draft;
    riserBtn.textContent = placedRiserOf(st.overlay.risers) ? "Dời trục đứng" : "Đặt trục đứng";
    riserBtn.disabled = !draft || !isEditable(draft.stage_status);
    riserBtn.title = riserBtn.disabled && draft
      ? editBlock(draft.stage_status).text
      : "Bấm nút này rồi bấm chỗ muốn cho cáp đi lên tầng trên";
    if ((riserBtn.hidden || riserBtn.disabled) && st.place && st.place.riser) cancelPending();
  }
  riserBtn.addEventListener("click", () => {
    if (st.place) return cancelPending();
    cancelPending();
    setAddMode(false);
    st.hidden.delete("routes"); // phải thấy trục và cáp trục vừa đặt
    renderLayerChips(st.data.storeys[st.cur], planOverlay(st.data.storeys[st.cur].guid, st.overlay));
    applyLayerVisibility();
    st.place = { riser: true, point: null, check: null, ghost: null, seq: 0, busy: false, message: "", error: false };
    st.pending = { key: st.sel, place: true };
    svg.classList.add("adding");
    riserBtn.classList.add("on");
    renderRiser();
  });

  function renderRiser() {
    const pl = st.place;
    if (!pl || !pl.riser) return;
    const verdict = pl.check && !pl.busy ? riserVerdict(pl.check) : null;
    const save = h("button", { type: "button", class: "primary", "data-act": "save-riser" }, "Lưu trục");
    save.disabled = pl.busy || !verdict || !verdict.ok;
    save.addEventListener("click", () => saveRiser().catch((error) => {
      pl.busy = false;
      pl.message = `Không lưu được: ${error.message}`;
      pl.error = true;
      renderRiser();
    }));
    const cls = pl.error || (verdict && !verdict.ok) ? "sub error-text" : verdict ? "sub ok-text" : "sub";
    put(
      h("h2", {}, placedRiserOf(st.overlay.risers) ? "Dời trục đứng" : "Đặt trục đứng"),
      h("p", { class: "sub" }, "Bấm chỗ muốn cho cáp đi lên tầng trên. Bấm chỗ khác để thử lại, đổi tầng để xem điểm đó ở tầng kia. Esc để thôi."),
      h("p", { class: "sub" }, "Chọn chỗ có sàn ở mọi tầng, sát tường. Tránh lối đi và trước cửa."),
      h("p", { class: cls, role: "status" }, pl.message || (verdict ? verdict.text : "Chưa chọn vị trí.")),
      ...(verdict ? verdict.warnings.map((w) => h("p", { class: "sub" }, w)) : []),
      h("div", { class: "actions entity-actions" }, save, h("button", { type: "button", onclick: cancelPending }, "Hủy")),
      h("p", { class: "sub" }, "Lưu xong, cáp trục đi lại qua trục này và trục được khóa; Chạy lại vẫn giữ. Hoàn tác được."),
    );
  }

  function drawRiserGhost() {
    const pl = st.place;
    if (!pl) return;
    if (pl.ghost) pl.ghost.remove();
    pl.ghost = null;
    const layer = svg.querySelector(".layer.ghost");
    const at = (pl.check && pl.check.riser && pl.check.riser.axis_point_m) || pl.point;
    if (!at || !layer) return;
    pl.ghost = marker(layer, "riser", at.x, at.y, `ghost main-ghost ${pl.check ? (pl.check.fits ? "fits" : "bad") : ""}`);
  }

  async function checkRiser(point) {
    const pl = st.place;
    if (!pl || pl.saving) return;
    const seq = ++pl.seq;
    Object.assign(pl, {
      point, check: null, busy: true, error: false,
      message: "Đang kiểm tra và đi thử cáp… Lần đầu với IFC lớn có thể mất vài phút, các lần sau nhanh hơn.",
    });
    drawRiserGhost();
    renderRiser();
    const draft = st.drafts.routing;
    try {
      const out = await api(`/projects/${st.projectId}/stages/routing/riser`, {
        method: "POST", json: riserRequest(point, draft && draft.version, true),
      });
      if (st.place !== pl || seq !== pl.seq) return;
      pl.check = out.check;
      pl.message = "";
    } catch (error) {
      if (st.place !== pl || seq !== pl.seq) return;
      pl.message = error.message;
      pl.error = true;
    }
    pl.busy = false;
    drawRiserGhost();
    renderRiser();
  }

  async function saveRiser() {
    const pl = st.place;
    if (!pl || !pl.point) return;
    pl.busy = pl.saving = true;
    pl.message = "Đang lưu…";
    renderRiser();
    const draft = st.drafts.routing;
    try {
      await api(`/projects/${st.projectId}/stages/routing/riser`, {
        method: "POST", json: riserRequest(pl.point, draft && draft.version, false),
      });
    } finally {
      pl.saving = false;
    }
    if (st.place === pl) stopPlace();
    st.pending = null;
    await reloadOverlays(false);
    const riser = placedRiserOf(st.overlay.risers);
    st.sel = riser ? "riser:" + riser.riser_id : null;
    render(st.cur, true);
    if (onEdited) await onEdited("routing");
  }

  // --- M43: vị trí cũ và mới của đề xuất --------------------------------------------------------------
  function drawProposals() {
    const layer = svg.querySelector(".layer.ghost");
    const storey = st.data && st.data.storeys[st.cur];
    if (!layer || !storey) return;
    for (const old of layer.querySelectorAll(".proposal-mark")) old.remove();
    st.markers = st.markers.filter((m) => m.isConnected);
    st.proposals.forEach((proposal, i) => {
      for (const mark of proposal.markers) {
        if (mark.storey_id !== storey.guid || !mark.after_m) continue;
        const { before_m: from, after_m: to } = mark;
        const on = proposal.proposal_id === st.proposalId ? " on" : "";
        const g = S("g", { class: `proposal-mark${on}` }, layer);
        if (from) {
          S("line", { x1: f(from.x), y1: f(-from.y), x2: f(to.x), y2: f(-to.y) }, g);
          const ring = S("g", { class: "marker proposal-old" }, g);
          ring._x = from.x;
          ring._y = from.y;
          S("circle", { r: 1.6 }, ring);
          st.markers.push(ring);
          placeMarker(ring);
        }
        const item = (st.overlay.devices || []).find((d) => d.device_id === mark.entity_id);
        const kind = mark.entity_type === "panel" ? "panel" : item ? symbolKind(item) : "outlet";
        const fresh = marker(g, kind, to.x, to.y, "proposal-new");
        S("text", { y: -1.9, "font-size": 1.5, class: "sym-label" }, fresh).textContent = `Đề xuất ${i + 1}`;
      }
    });
  }
  function setProposals(list) {
    st.proposals = list;
    drawProposals();
  }
  /** Mở đúng tầng và tô đậm đề xuất; false khi chưa có mặt bằng hoặc đề xuất không dời gì. */
  function focusProposal(id) {
    const proposal = st.proposals.find((p) => p.proposal_id === id);
    const mark = proposal && proposal.markers[0];
    const index = mark && st.data ? st.data.storeys.findIndex((s) => s.guid === mark.storey_id) : -1;
    if (index < 0) return false;
    cancelPending();
    ensureDevicesVisible();
    st.proposalId = id;
    render(index, true);
    return true;
  }
  /** Chờ kỹ sư bấm một điểm trên mặt bằng; Esc, đổi tầng hoặc mở việc khác thì thôi. */
  function pickPoint({ onPick, onCancel }) {
    cancelPending();
    setAddMode(false);
    st.place = { pick: true, onPick, onCancel, ghost: null };
    st.pending = { key: st.sel, place: true };
    svg.classList.add("adding");
  }
  function pickedPoint(point) {
    const { onPick } = st.place;
    st.place.onCancel = null;
    cancelPending();
    onPick(point);
  }

  function stopPlace() {
    if (!st.place) return;
    if (st.place.ghost) st.place.ghost.remove();
    if (st.place.onCancel) st.place.onCancel();
    st.place = null;
    svg.classList.remove("adding");
    mainBtn.classList.remove("on");
    riserBtn.classList.remove("on");
  }

  /** Mở form/xác nhận xóa một thiết bị từ bảng Review: chuyển đúng tầng rồi chọn. */
  function openDevice(deviceId, action) {
    const item = (st.overlay.devices || []).find((d) => d.device_id === deviceId);
    const storey = item && st.data ? st.data.storeys.findIndex((s) => s.guid === item.storey_id) : -1;
    if (storey < 0) return false;
    cancelPending();
    ensureDevicesVisible();
    st.sel = "device:" + deviceId;
    render(storey, true);
    if (action === "remove") confirmRemove(item);
    else openDeviceForm(item);
    return true;
  }

  async function submitOps(stage, operations, key, version) {
    const draft = st.drafts[stage];
    if (!draft) throw new Error("Stage chưa có draft");
    const saved = await api(`/projects/${st.projectId}/stages/${stage}/draft/operations`, {
      method: "POST",
      json: { expected_version: version || draft.version, operations },
    });
    st.pending = null;
    st.sel = key;
    await reloadOverlays();
    if (onEdited) await onEdited(stage);
    return saved;
  }

  function cancelPending() {
    stopPlace();
    if (!st.pending) return;
    const key = st.pending.key;
    st.pending = null;
    st.sel = key;
    render(st.cur, true);
  }

  function reset() {
    st.seq++;
    st.projectId = null;
    st.data = null;
    svg.replaceChildren();
    $("storey-tabs").replaceChildren();
    layersBox.replaceChildren();
    showEmpty("Chọn hoặc tạo project để xem mặt bằng.");
    showHint();
  }

  reset();
  return {
    load, reloadOverlays, getScene, scheduleReload, reset, openDevice, openEntity, isEditing: () => Boolean(st.pending),
    focus, showEntity, setProposals, focusProposal, pickPoint, panelsDraft: () => st.drafts.panels || null,
    mainPanel: () => mainPanelOf(st.overlay.panels),
    setStage: (stage) => {
      st.stage = stage;
      updateMainButton();
      updateAddPanelButton();
      updateRiserButton();
    },
    fit: () => st.vb && applyVB(),
  };
}
