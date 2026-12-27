// Tab "Sơ đồ SLD" (M21): vẽ trên trình duyệt từ bản nháp Tủ & mạch (và Tiết diện khi có), nền tối.
// Trang "Cây tủ": dải theo tầng, cột theo phòng, cáp trục có màu. Trang mỗi tủ: thanh cái ngang, mạch dọc,
// thẻ giá trị. Bấm phần tử → onSelect(kind, ref); bấm đúp tủ ở cây → mở SLD của tủ. Chỉ xem, không sửa.
// Bố cục: sld_layout.js (logic thuần). File SVG in/tải vẫn do sld/renderer.py sinh.
import { panelLayout, sizingIndex, treeLayout } from "./sld_layout.js";

const NS = "http://www.w3.org/2000/svg";

function S(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function T(parent, x, y, text, cls, attrs = {}) {
  const t = S("text", { x, y, class: cls, ...attrs }, parent);
  t.textContent = text;
  return t;
}
function title(parent, text) {
  S("title", {}, parent).textContent = text;
}
const pts = (points) => points.map(([x, y]) => `${x},${y}`).join(" ");
const clip = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

export function createSldView({ api, report, getData, onSelect, onDeselect }) {
  const $ = (id) => document.getElementById(id);
  const canvas = $("sld-canvas");
  const scroller = $("sld-scroll");
  const st = { projectId: null, visible: false, dirty: true, page: "tree", sel: null, scale: null, layout: null, sizing: null, sizingKey: null, showSizing: true, seq: 0 };

  function button(label, on, onclick, tip) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    if (tip) b.title = tip;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", String(on));
    b.addEventListener("click", onclick);
    return b;
  }
  function showEmpty(text) {
    const box = $("sld-empty");
    box.hidden = !text;
    box.textContent = text || "";
  }

  // --- dữ liệu ----------------------------------------------------------------------------------
  async function fetchSizing() {
    let draft = null;
    try {
      draft = await api(`/projects/${st.projectId}/stages/sizing/draft`);
    } catch (error) {
      if (error.status !== 404) throw error;
    }
    if (!draft) return null;
    const key = `${draft.plan_id}:${draft.version}`;
    if (st.sizingKey === key) return st.sizing;
    const out = {};
    for (const section of ["lines", "rcd_selections", "panel_selections"]) {
      const total = (draft.sections && draft.sections[section]) || 0;
      out[section] = [];
      for (let offset = 0; offset < total; offset += 1000) {
        const page = await api(`/projects/${st.projectId}/stages/sizing/draft?section=${section}&offset=${offset}&limit=1000`);
        out[section].push(...page.items);
      }
    }
    st.sizingKey = key;
    st.sizing = out;
    return out;
  }

  async function load() {
    if (!st.projectId) return;
    const seq = ++st.seq;
    st.dirty = false;
    await fetchSizing().catch((error) => {
      st.sizing = null;
      st.sizingKey = null;
      report(error);
    });
    if (seq !== st.seq) return;
    render();
  }

  function model() {
    const d = getData();
    const ov = d.overlay || {};
    const rooms = d.rooms || new Map();
    return {
      draft: d.draft,
      data: {
        storeys: d.storeys || [],
        panels: ov.panels || [],
        feeders: ov.feeders || [],
        circuits: ov.circuits || [],
        rcd_groups: ov.rcd_groups || [],
        roomName: (id) => {
          const r = rooms.get(id);
          if (!r) return rooms.size ? "Hành lang (IFC không có phòng)" : id;
          return r.long_name || r.name || id;
        },
      },
    };
  }

  // --- vẽ ---------------------------------------------------------------------------------------
  function render() {
    const { draft, data } = model();
    const sizing = st.showSizing ? sizingIndex(st.sizing) : null;
    if (st.page !== "tree" && !data.panels.some((p) => p.panel_id === st.page)) st.page = "tree";
    renderTabs(data);
    canvas.replaceChildren();
    if (!draft || !data.panels.length) {
      renderHead(null, draft);
      st.layout = null;
      showEmpty(draft ? "Bản nháp Tủ & mạch chưa có tủ." : "Chưa có bản nháp Tủ & mạch: đặt tủ tổng rồi chạy stage Tủ & mạch.");
      return;
    }
    showEmpty("");
    if (st.page === "tree") {
      const layout = treeLayout(data);
      st.layout = layout;
      renderHead({
        title: "Cây tủ điện",
        subtitle: `${data.panels.length} tủ · ${data.circuits.length} mạch · ${data.feeders.length} cáp trục`,
        note: "Bấm để xem thông tin · bấm đúp vào tủ để mở SLD của tủ",
      }, draft);
      drawTree(layout);
    } else {
      const layout = panelLayout(st.page, data, sizing);
      st.layout = layout;
      renderHead(layout.head, draft);
      drawPanel(layout);
    }
    applyScale(st.scale === null);
    applySelection();
  }

  function renderTabs(data) {
    const panels = [...data.panels].sort((a, b) => (a.name || "").localeCompare(b.name || "") || a.panel_id.localeCompare(b.panel_id));
    $("sld-pages").replaceChildren(
      button("Cây tủ", st.page === "tree", () => openPage("tree")),
      ...panels.map((p) => button(p.name || p.panel_id, st.page === p.panel_id, () => openPage(p.panel_id))),
    );
    const box = $("sld-sizing-box");
    box.hidden = !st.sizing;
    $("sld-sizing").checked = st.showSizing;
  }

  function renderHead(head, draft) {
    const el = (tag, cls, text) => {
      const n = document.createElement(tag);
      if (cls) n.className = cls;
      n.textContent = text;
      return n;
    };
    const issues = (draft && draft.validation && draft.validation.issues) || [];
    const badges = [];
    if (draft) badges.push(el("span", "pill", `Bản nháp Tủ & mạch v${draft.version} · ${draft.review_status}`));
    if (st.sizing && st.showSizing) badges.push(el("span", "pill", "Kèm kết quả Tiết diện"));
    if (issues.some((i) => i.code === "PLAYBOOK_UNVERIFIED")) badges.push(el("span", "pill warn", "Có giá trị playbook chưa kiểm chứng (PLAYBOOK_UNVERIFIED)"));
    $("sld-head").replaceChildren(
      ...(head ? [el("h3", "", head.title), el("div", "sub", head.subtitle)] : []),
      el("div", "sld-badges", ""),
    );
    const row = $("sld-head").lastChild;
    row.append(...badges);
    if (head && head.note) row.append(el("span", "muted", head.note));
  }

  function hit(parent, attrs) {
    return S("rect", { class: "hit", ...attrs }, parent);
  }

  function drawTree(L) {
    canvas.setAttribute("class", "sld-tree");
    for (const b of L.bands) {
      S("line", { x1: 8, y1: b.y, x2: L.width - 8, y2: b.y, class: "band-line" }, canvas);
      const elev = typeof b.elevation === "number" && Number.isFinite(b.elevation) ? ` · ${b.elevation >= 0 ? "+" : ""}${b.elevation.toFixed(2)}` : "";
      T(canvas, L.labelX, b.y + 20, b.name + elev, "band-label");
    }
    for (const c of L.columns) {
      S("rect", { x: c.x, y: c.y, width: c.w, height: c.h, class: "col-box" }, canvas);
      T(canvas, c.x + 6, c.y + 12, clip(String(c.label).toUpperCase(), Math.max(6, Math.floor(c.w / 6.2))), "col-label");
    }
    if (L.source) {
      const s = L.source;
      S("rect", { x: s.x, y: s.y, width: s.w, height: s.h, class: "source-box" }, canvas);
      T(canvas, s.x + s.w / 2, s.y + s.h / 2 + 4, "Điểm đấu nối nguồn", "source-label");
    }
    for (const f of L.feeders) {
      const g = S("g", { "data-kind": "feeder", "data-ref": f.feeder_id, "data-up": f.upstream_panel_id || "", "data-down": f.downstream_panel_id, class: "feeder", style: `--fc: ${f.color}` }, canvas);
      title(g, f.info);
      S("polyline", { points: pts(f.points), class: "feeder-line" }, g);
      S("polyline", { points: pts(f.points), class: "hit-line" }, g);
      const end = f.points[f.points.length - 1];
      S("circle", { cx: end[0], cy: end[1], r: 3, class: "feeder-dot" }, g);
      T(g, f.label.x, f.label.y, f.name, "feeder-label");
    }
    for (const p of L.panels) {
      const g = S("g", { "data-kind": "panel", "data-ref": p.panel_id, class: `panel-box role-${p.role}` }, canvas);
      title(g, `${p.name} · ${p.sub} · ${p.circuits} mạch — bấm đúp để mở SLD của tủ`);
      S("rect", { x: p.x, y: p.y, width: p.w, height: p.h, rx: 3, class: "box" }, g);
      T(g, p.x + p.w / 2, p.y + 24, clip(p.name || p.panel_id, 14), "box-name");
      T(g, p.x + p.w / 2, p.y + 40, p.sub, "box-sub");
      T(g, p.x + p.w / 2, p.y + 54, `${p.circuits} mạch`, "box-sub");
    }
  }

  function drawPanel(L) {
    canvas.setAttribute("class", "sld-panel");
    const inc = L.incoming;
    const fg = S("g", { "data-kind": L.feeder_id ? "feeder" : "none", "data-ref": L.feeder_id || "", class: "incoming" }, canvas);
    if (!L.feeder_id) fg.removeAttribute("data-kind");
    S("line", { x1: inc.x, y1: inc.y1, x2: inc.x, y2: inc.y2, class: "wire" }, fg);
    inc.lines.forEach((text, i) => T(fg, inc.x + 10, inc.y1 + 12 + i * 15, text, i ? "txt-sub" : "txt-strong"));
    hit(fg, { x: inc.x - 8, y: inc.y1 - 4, width: 560, height: inc.y2 - inc.y1 - 8 });

    const bus = S("g", { "data-kind": "panel", "data-ref": L.panel_id, class: "busbar" }, canvas);
    S("line", { x1: L.bus.x1, y1: L.bus.y, x2: L.bus.x2, y2: L.bus.y, class: "bus" }, bus);
    T(bus, L.bus.x1, L.bus.y - 8, L.bus.label, "txt-strong");
    hit(bus, { x: L.bus.x1, y: L.bus.y - 22, width: L.bus.x2 - L.bus.x1, height: 30 });

    for (const r of L.rowLabels) T(canvas, 16, r.y, r.label, "row-label");
    if (L.empty) T(canvas, L.bus.x1 + 60, L.bus.y + 50, "Chưa có mạch", "txt-sub");

    // khung cụm RCD vẽ trước (dưới mạch), chữ và thiết bị của cụm vẽ sau mạch để không bị dây đè
    for (const gr of L.groups) S("rect", { x: gr.x, y: gr.y, width: gr.w, height: gr.h, rx: 6, class: "rcd-frame", "data-frame": gr.rcd_group_id }, canvas);
    const drawGroups = () => L.groups.forEach((gr) => {
      const g = S("g", { "data-kind": "rcd", "data-ref": gr.rcd_group_id, class: "rcd-group" }, canvas);
      title(g, `${gr.name} · ${gr.info}`);
      T(g, gr.x + 8, gr.y + 14, clip(gr.name, Math.floor(gr.w / 6.4)), "txt-strong");
      T(g, gr.x + 8, gr.y + 28, clip(gr.info, Math.floor(gr.w / 5.6)), "txt-sub");
      if (gr.device) T(g, gr.x + 8, gr.y + 42, gr.device, "txt-sub");
      if (gr.rcd) {
        S("line", { x1: gr.rcd.cx, y1: L.bus.y, x2: gr.rcd.cx, y2: gr.rcd.y, class: "wire" }, g);
        S("rect", { x: gr.rcd.x, y: gr.rcd.y, width: gr.rcd.w, height: gr.rcd.h, rx: 3, class: "device-box" }, g);
        T(g, gr.rcd.cx, gr.rcd.y + 14, "RCD", "device-text");
        S("line", { x1: gr.rcd.cx, y1: gr.rcd.y + gr.rcd.h, x2: gr.rcd.cx, y2: gr.subBus.y, class: "wire" }, g);
        S("line", { x1: gr.subBus.x1, y1: gr.subBus.y, x2: gr.subBus.x2, y2: gr.subBus.y, class: "bus sub" }, g);
      }
      hit(g, { x: gr.x, y: gr.y, width: gr.w, height: 46 });
    });

    for (const c of L.circuits) {
      const g = S("g", { "data-kind": "circuit", "data-ref": c.circuit_id, class: "circuit-col" }, canvas);
      title(g, `C${c.number} · ${c.name}`);
      const left = c.x - c.cardW / 2;
      S("line", { x1: c.x, y1: c.top, x2: c.x, y2: c.cardY, class: "wire" }, g);
      if (c.rcbo) {
        S("rect", { x: c.x - 9, y: c.cbY, width: 18, height: 16, rx: 2, class: "device-box" }, g);
        T(g, c.x, c.cbY + 12, "R", "device-text");
      } else if (c.breaker) {
        S("line", { x1: c.x, y1: c.cbY, x2: c.x + 9, y2: c.cbY + 16, class: "wire contact" }, g);
        S("circle", { cx: c.x, cy: c.cbY, r: 2.2, class: "dot" }, g);
      }
      S("circle", { cx: c.x, cy: c.top, r: 2.6, class: "dot" }, g);
      S("rect", { x: left, y: c.cardY, width: c.cardW, height: c.cardH, rx: 5, class: "card" }, g);
      T(g, c.x, c.cardY + 15, `C${c.number}`, "card-no");
      T(g, c.x, c.cardY + 28, clip(c.name, Math.floor(c.cardW / 5.6)), "card-name");
      c.values.forEach((v, i) => T(g, c.x, L.rowLabels[i].y, clip(String(v), Math.floor(c.cardW / 6)), "card-val"));
      hit(g, { x: left, y: c.top, width: c.cardW, height: c.cardY + c.cardH - c.top });
    }
    drawGroups();
  }

  // --- chọn ---------------------------------------------------------------------------------------
  function applySelection() {
    for (const n of canvas.querySelectorAll(".sel, .rel")) n.classList.remove("sel", "rel");
    canvas.classList.toggle("has-sel", Boolean(st.sel));
    if (!st.sel) return;
    for (const n of canvas.querySelectorAll("[data-kind][data-ref]")) {
      const kind = n.getAttribute("data-kind");
      const ref = n.getAttribute("data-ref");
      if (kind === st.sel.kind && ref === st.sel.ref) n.classList.add("sel");
      if (kind === "rcd" && st.sel.kind === "rcd" && ref === st.sel.ref) {
        for (const fr of canvas.querySelectorAll(".rcd-frame")) if (fr.getAttribute("data-frame") === ref) fr.classList.add("sel");
      }
      else if (st.sel.kind === "panel" && kind === "feeder" && (n.getAttribute("data-up") === st.sel.ref || n.getAttribute("data-down") === st.sel.ref)) n.classList.add("rel");
    }
  }
  function openPage(page) {
    st.page = page;
    st.scale = null;
    render();
    scroller.scrollTo(0, 0);
  }

  canvas.addEventListener("click", (e) => {
    const node = e.target.closest && e.target.closest("[data-kind][data-ref]");
    if (!node) {
      if (st.sel && onDeselect) onDeselect();
      st.sel = null;
      return applySelection();
    }
    st.sel = { kind: node.getAttribute("data-kind"), ref: node.getAttribute("data-ref") };
    applySelection();
    if (onSelect) onSelect(st.sel.kind, st.sel.ref);
  });
  canvas.addEventListener("dblclick", (e) => {
    const node = e.target.closest && e.target.closest('[data-kind="panel"]');
    if (node && st.page === "tree") openPage(node.getAttribute("data-ref"));
  });

  // --- zoom: kích thước thật của SVG, cuộn bằng thanh cuộn của trang -------------------------------
  function fitScale() {
    const L = st.layout;
    if (!L) return 1;
    const w = scroller.clientWidth || 900;
    const h = scroller.clientHeight || 600;
    return Math.min(1.4, Math.max(0.25, Math.min((w - 8) / L.width, (h - 8) / L.height)));
  }
  function applyScale(fit) {
    const L = st.layout;
    if (!L) return;
    if (fit) st.scale = st.page === "tree" ? fitScale() : Math.min(1, Math.max(fitScale(), 0.8));
    canvas.setAttribute("viewBox", `0 0 ${L.width} ${L.height}`);
    canvas.setAttribute("width", Math.round(L.width * st.scale));
    canvas.setAttribute("height", Math.round(L.height * st.scale));
    $("sld-zoom-level").textContent = `${Math.round(st.scale * 100)} %`;
  }
  function zoom(k) {
    if (!st.layout) return;
    st.scale = Math.min(3, Math.max(0.2, st.scale * k));
    applyScale(false);
  }
  $("sld-zoom-in").addEventListener("click", () => zoom(1.2));
  $("sld-zoom-out").addEventListener("click", () => zoom(1 / 1.2));
  $("sld-fit").addEventListener("click", () => applyScale(true));
  scroller.addEventListener("wheel", (e) => {
    if (!e.ctrlKey) return; // cuộn thường = cuộn trang; Ctrl + cuộn = zoom
    e.preventDefault();
    zoom(e.deltaY < 0 ? 1.1 : 1 / 1.1);
  }, { passive: false });
  $("sld-sizing").addEventListener("change", (e) => {
    st.showSizing = e.target.checked;
    render();
  });

  function reset() {
    st.seq++;
    st.projectId = null;
    st.page = "tree";
    st.sel = null;
    st.scale = null;
    st.layout = null;
    st.sizing = null;
    st.sizingKey = null;
    canvas.replaceChildren();
    $("sld-pages").replaceChildren();
    $("sld-head").replaceChildren();
    showEmpty("Chọn project để xem SLD.");
  }

  reset();
  return {
    /** Bản nháp đổi (overlay mặt bằng tải lại): vẽ lại ngay nếu tab đang mở, không thì khi mở tab. */
    invalidate(projectId) {
      if (projectId !== st.projectId) {
        reset();
        st.projectId = projectId;
      }
      st.dirty = true;
      return st.visible ? load() : Promise.resolve();
    },
    show() {
      st.visible = true;
      if (st.dirty) return load();
      return Promise.resolve();
    },
    hide() {
      st.visible = false;
    },
    reset,
  };
}
