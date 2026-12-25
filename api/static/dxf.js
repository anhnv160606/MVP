// M29: tạo project từ mặt bằng DXF — tải lên, khớp layer, xem đè lên bản gốc, xác nhận chiều cao.
// Bản vẽ sai thì sửa trong AutoCAD rồi tải lại; màn hình này không sửa nét vẽ.

export const ROLE_LABELS = {
  wall: "Tường",
  low_wall: "Tường lửng",
  column: "Cột",
  door: "Cửa đi",
  window: "Cửa sổ",
  room_boundary: "Nét ngăn phòng",
  room_name: "Tên phòng",
  slab: "Mép sàn",
  void: "Thông tầng, hộp kỹ thuật",
  stair: "Thang",
  stair_hidden: "Thang (phần khuất)",
  railing: "Lan can",
  beam: "Dầm",
  furniture: "Nội thất",
  sanitary: "Thiết bị vệ sinh",
  axis: "Trục",
  note: "Ghi chú",
  title: "Tiêu đề, khung tên",
  ignore: "Bỏ qua",
};
const SOURCE_LABELS = { drawing: "bản vẽ", assumed: "giả định", engineer: "kỹ sư nhập" };
const SVG = "http://www.w3.org/2000/svg";

/** Dòng chiều cao: giá trị đang hiện (mm), nguồn, còn chờ xác nhận hay không. */
export function valueRows(values, edits) {
  return values.map((v) => {
    const edited = Object.hasOwn(edits, v.key);
    const read = v.value_m === null ? null : v.value_m * 1000; // null: không bắt buộc (trần)
    const mm = edited ? edits[v.key] : read;
    const kept = edited && read !== null && Math.abs(mm - read) < 0.05;
    return {
      ...v,
      mm: mm === null ? null : Math.round(mm * 10) / 10,
      shown: edited && !kept ? "engineer" : v.source,
      confirmed: edited,
      waiting: v.source === "assumed" && !edited,
    };
  });
}

/** Phần gửi lên server: chỉ gửi giá trị kỹ sư đã xác nhận hoặc nhập. */
export function confirmationOf({ roles, edits, names }) {
  const values = {};
  for (const [key, mm] of Object.entries(edits)) values[key] = Math.round(mm * 10) / 10000;
  const rooms = {};
  for (const [key, name] of Object.entries(names)) if (name.trim()) rooms[key] = name.trim();
  return { layer_roles: roles, values, room_names: rooms };
}

/** Nút tạo: khóa khi còn lỗi nặng, giả định chưa xác nhận, hoặc thiếu tên project. */
export function createState({ analysis, edits, name, busy }) {
  if (busy) return { disabled: true, reason: "Đang xử lý…" };
  if (!analysis) return { disabled: true, reason: "Chọn file DXF" };
  const errors = analysis.draft.issues.filter((i) => i.severity === "error").length;
  if (errors) return { disabled: true, reason: `Bản vẽ còn ${errors} lỗi phải sửa` };
  const waiting = valueRows(analysis.values, edits).filter((r) => r.waiting).length;
  if (waiting) return { disabled: true, reason: `Còn ${waiting} giá trị giả định chưa xác nhận` };
  if (!name.trim()) return { disabled: true, reason: "Nhập tên project" };
  return { disabled: false, reason: "" };
}

/** Cùng nội dung → cùng mã yêu cầu (bấm lại không tạo trùng); đổi nội dung → mã mới. */
export function requestTracker(newId) {
  let last = null;
  let id = null;
  return (content) => {
    if (content !== last) {
      last = content;
      id = newId();
    }
    return id;
  };
}

/** Khung nhìn quanh tường và phòng của tầng (mét, y hướng lên), chừa lề. */
export function planBox(storey) {
  const points = [
    ...storey.walls.flatMap((w) => [w.start, w.end]),
    ...storey.rooms.flatMap((r) => r.outline),
    ...storey.slabs.flatMap((s) => s.outline),
  ];
  if (!points.length) return [0, 0, 10, 10];
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const pad = 1.2;
  const [x0, x1] = [Math.min(...xs) - pad, Math.max(...xs) + pad];
  const [y0, y1] = [Math.min(...ys) - pad, Math.max(...ys) + pad];
  return [x0, -y1, x1 - x0, y1 - y0];
}

/** Bốn góc của đoạn tường. */
export function wallCorners({ start, end, thickness_m: t }) {
  const n = Math.hypot(end[0] - start[0], end[1] - start[1]) || 1;
  const [dx, dy] = [((end[1] - start[1]) / n) * (t / 2), ((end[0] - start[0]) / n) * (t / 2)];
  return [
    [start[0] + dx, start[1] - dy],
    [end[0] + dx, end[1] - dy],
    [end[0] - dx, end[1] + dy],
    [start[0] - dx, start[1] + dy],
  ];
}

const uuid = () =>
  crypto.randomUUID
    ? crypto.randomUUID()
    : "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) =>
        (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16),
      );

export function createDxfImport({ api, onCreated }) {
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    Object.assign(node, props);
    node.append(...children);
    return node;
  };
  const svg = (tag, attrs) => {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  };
  const requestId = requestTracker(uuid);
  let model;
  let run = 0;
  const reset = () => {
    model = { files: [], analysis: null, roles: {}, edits: {}, names: {}, storey: 0, busy: false };
  };
  reset();

  const name = el("input", { placeholder: "Tên project", required: true });
  const picker = el("input", { type: "file", accept: ".dxf", multiple: true });
  const status = el("p", { className: "sub", role: "status" });
  const issues = el("ul", { className: "dxf-issues" });
  const layers = el("details", { className: "dxf-layers" });
  const values = el("div", { className: "dxf-values" });
  const rooms = el("div", { className: "dxf-rooms" });
  const tabs = el("div", { className: "seg" });
  const plan = svg("svg", { class: "dxf-plan", "aria-label": "Phần máy nhận ra vẽ đè lên bản gốc" });
  const reason = el("span", { className: "muted" });
  const submit = el("button", { type: "button", className: "primary", textContent: "Tạo project" });
  const close = el("button", { type: "button", textContent: "Đóng" });
  const dialog = el(
    "dialog",
    { className: "dxf-dialog", ariaLabel: "Tạo project từ mặt bằng DXF" },
    el("header", {}, el("strong", { textContent: "Tạo project từ mặt bằng DXF" }), close),
    el(
      "div",
      { className: "dxf-body" },
      el(
        "div",
        { className: "dxf-side" },
        name,
        el("label", { className: "field" }, "File DXF (mỗi tầng một file, hoặc một file nhiều mặt bằng)", picker),
        status,
        issues,
        rooms,
        values,
        layers,
      ),
      el(
        "div",
        { className: "dxf-main" },
        tabs,
        plan,
        el("p", {
          className: "sub",
          textContent:
            "Xám: nét gốc. Xanh: tường. Tím: tường lửng. Đỏ: cột. Vàng: cửa. Xanh lá: thang. Nét đứt: dầm. Hồng: nội thất. Nền xanh: phòng; nền cam: vùng chưa có tên.",
        }),
      ),
    ),
    el("footer", {}, reason, submit),
  );
  document.body.append(dialog);

  close.addEventListener("click", () => dialog.close());
  name.addEventListener("input", renderCreate);
  picker.addEventListener("change", () => {
    model = { ...model, files: [...picker.files], analysis: null, roles: {}, edits: {}, names: {}, storey: 0 };
    render();
    if (model.files.length) analyze();
  });
  submit.addEventListener("click", create);

  function form() {
    const data = new FormData();
    for (const file of model.files) data.append("files", file, file.name);
    data.append("confirmation", JSON.stringify(confirmationOf(model)));
    return data;
  }

  async function analyze() {
    const mine = ++run; // chỉ nhận kết quả của lượt mới nhất
    model.busy = true;
    say("Đang đọc bản vẽ…");
    renderCreate();
    try {
      const analysis = await api("/dxf/analyze", { method: "POST", body: form() });
      if (mine !== run) return;
      model.analysis = analysis;
      // giá trị và tên vùng của lần nhận dạng trước có thể không còn dòng tương ứng
      const keys = new Set(analysis.values.map((v) => v.key));
      const regions = new Set(analysis.draft.storeys.flatMap((s) => s.rooms.map((r) => r.room_key)));
      model.edits = Object.fromEntries(Object.entries(model.edits).filter(([k]) => keys.has(k)));
      model.names = Object.fromEntries(Object.entries(model.names).filter(([k]) => regions.has(k)));
      model.storey = Math.min(model.storey, analysis.draft.storeys.length - 1);
      const count = analysis.draft.storeys.length;
      say(`Đọc được ${count} mặt bằng: ${analysis.draft.storeys.map((s) => s.name).join(", ")}.`);
    } catch (error) {
      if (mine !== run) return;
      model.analysis = null;
      say(error.message, true);
    }
    model.busy = false;
    render();
  }

  async function create() {
    const content = JSON.stringify([
      name.value.trim(),
      model.files.map((f) => [f.name, f.size, f.lastModified]),
      confirmationOf(model),
    ]);
    const data = form();
    data.append("name", name.value.trim());
    data.append("request_id", requestId(content));
    model.busy = true;
    say("Đang dựng IFC và tạo project…");
    renderCreate();
    try {
      const created = await api("/projects/from-dxf", { method: "POST", body: data });
      dialog.close();
      reset();
      name.value = picker.value = "";
      say("");
      render();
      await onCreated(created.project_id);
    } catch (error) {
      model.busy = false;
      say(error.message, true);
      renderCreate();
    }
  }

  function say(text, bad = false) {
    status.textContent = text;
    status.classList.toggle("warn-text", bad);
  }

  function render() {
    renderIssues();
    renderRooms();
    renderValues();
    renderLayers();
    renderPlan();
    renderCreate();
  }

  function renderCreate() {
    const gate = createState({ ...model, name: name.value });
    submit.disabled = gate.disabled;
    reason.textContent = gate.reason;
  }

  function show(storeyKey) {
    const index = model.analysis.draft.storeys.findIndex((s) => s.storey_key === storeyKey);
    if (index >= 0 && index !== model.storey) {
      model.storey = index;
      renderPlan();
    }
  }

  function renderIssues() {
    const found = model.analysis ? model.analysis.draft.issues : [];
    const order = [...found].sort((a, b) => (a.severity > b.severity) - (a.severity < b.severity));
    issues.replaceChildren(
      ...order.map((i) => {
        const li = el("li", {
          className: i.severity,
          textContent: `${i.severity === "error" ? "Lỗi" : "Cảnh báo"}: ${i.message}`,
        });
        if (i.storey_key) li.addEventListener("click", () => show(i.storey_key));
        return li;
      }),
    );
  }

  function renderRooms() {
    const blank = (model.analysis ? model.analysis.draft.storeys : []).flatMap((s) =>
      s.rooms.filter((r) => !r.name).map((r) => ({ ...r, storey: s })),
    );
    rooms.hidden = !blank.length;
    rooms.replaceChildren(
      el("h3", { textContent: "Vùng chưa có tên (để trống = không phải phòng)" }),
      ...blank.map((r) => {
        const input = el("input", { value: model.names[r.room_key] || "", placeholder: "Tên phòng" });
        input.addEventListener("focus", () => show(r.storey.storey_key));
        input.addEventListener("input", () => {
          model.names[r.room_key] = input.value;
          renderPlan();
        });
        const label = `${r.storey.name}, ${r.area_m2.toFixed(1)} m²`;
        return el("label", { className: "dxf-row" }, el("span", { textContent: label }), input);
      }),
    );
  }

  function renderValues() {
    const rows = model.analysis ? valueRows(model.analysis.values, model.edits) : [];
    values.replaceChildren();
    if (!rows.length) return;
    const waiting = rows.filter((r) => r.waiting);
    values.append(el("h3", { textContent: "Chiều cao (mm)" }));
    if (waiting.length) {
      const all = el("button", { type: "button", textContent: `Xác nhận cả ${waiting.length} giá trị giả định` });
      all.addEventListener("click", () => {
        for (const r of waiting) model.edits[r.key] = r.mm;
        renderValues();
        renderCreate();
      });
      values.append(all);
    }
    for (const storey of model.analysis.draft.storeys) {
      values.append(el("h4", { textContent: storey.name }));
      for (const r of rows.filter((row) => row.storey_key === storey.storey_key)) values.append(valueRow(r));
    }
  }

  function valueRow(r) {
    const input = el("input", { type: "number", step: "any", value: r.mm ?? "", ariaLabel: r.label });
    if (r.mm === null) input.placeholder = "không có";
    const set = (mm) => {
      if (Number.isFinite(mm)) model.edits[r.key] = mm;
      else delete model.edits[r.key];
      renderValues();
      renderCreate();
    };
    input.addEventListener("change", () => set(input.value === "" ? NaN : Number(input.value)));
    const row = el(
      "div",
      { className: `dxf-row${r.waiting ? " waiting" : ""}` },
      el("span", { textContent: r.label }),
      input,
      el("small", { className: `src ${r.shown}`, textContent: SOURCE_LABELS[r.shown] || "" }),
    );
    if (r.source === "assumed") {
      const box = el("input", { type: "checkbox", checked: r.confirmed, title: "Xác nhận giá trị này" });
      box.addEventListener("change", () => set(box.checked ? Number(input.value) : NaN));
      row.append(box);
    }
    return row;
  }

  function renderLayers() {
    const found = model.analysis ? model.analysis.draft.layers : [];
    layers.hidden = !found.length;
    if (found.some((l) => l.role === "wall")) layers.open = layers.open || false;
    else layers.open = found.length > 0;
    layers.replaceChildren(
      el("summary", { textContent: `Khớp layer (${found.length})` }),
      ...found.map((l) => {
        const select = el("select", { ariaLabel: `Vai trò của ${l.name}` });
        for (const [value, label] of Object.entries(ROLE_LABELS)) {
          select.append(el("option", { value, textContent: label, selected: value === l.role }));
        }
        select.addEventListener("change", () => {
          model.roles[l.name] = select.value;
          analyze();
        });
        return el("label", { className: "dxf-row" }, el("span", { textContent: `${l.name} (${l.entity_count})` }), select);
      }),
    );
  }

  // --- bản vẽ ---------------------------------------------------------------------------------

  const path = (points, closed) =>
    points.length ? `M${points.map((p) => `${p[0]} ${-p[1]}`).join("L")}${closed ? "Z" : ""}` : "";

  function renderPlan() {
    const storeys = model.analysis ? model.analysis.draft.storeys : [];
    tabs.replaceChildren(
      ...storeys.map((s, i) => {
        const button = el("button", { type: "button", textContent: s.name, className: i === model.storey ? "on" : "" });
        button.addEventListener("click", () => {
          model.storey = i;
          renderPlan();
        });
        return button;
      }),
    );
    plan.replaceChildren();
    const s = storeys[model.storey];
    if (!s) return;
    if (plan.dataset.storey !== s.storey_key || plan.dataset.run !== String(run)) {
      plan.setAttribute("viewBox", planBox(s).join(" "));
      plan.dataset.storey = s.storey_key;
      plan.dataset.run = String(run);
    }
    const add = (cls, d) => plan.append(svg("path", { class: cls, d }));
    const area = (item) => [item.outline, ...(item.holes || [])].map((r) => path(r, true)).join("");
    for (const r of s.rooms) add(r.name || model.names[r.room_key] ? "room" : "room blank", area(r));
    add("origin", model.analysis.background[s.storey_key].map(([, points]) => path(points)).join(""));
    add("furniture", s.furniture.map((f) => path(f.outline, true)).join(""));
    add("beam", s.beams.map((b) => path(b.outline, true)).join(""));
    add("stair", s.stairs.flatMap((t) => t.treads.map((b) => path(b.outline, true))).join(""));
    add("wall", s.walls.filter((w) => !w.low).map((w) => path(wallCorners(w), true)).join(""));
    add("low", s.walls.filter((w) => w.low).map((w) => path(wallCorners(w), true)).join(""));
    add("column", s.columns.map((c) => path(c.outline, true)).join(""));
    add("opening", s.openings.map((o) => path([o.start, o.end]) + swing(o)).join(""));
    for (const r of s.rooms) {
      const text = r.name || model.names[r.room_key];
      if (!text) continue;
      const [x, y] = middle(r.outline);
      const node = svg("text", { x, y: -y, class: "room-name" });
      node.textContent = text;
      plan.append(node);
    }
    for (const i of model.analysis.draft.issues) {
      if (i.at && i.storey_key === s.storey_key) {
        plan.append(svg("circle", { cx: i.at[0], cy: -i.at[1], r: 0.16, class: `mark ${i.severity}` }));
      }
    }
  }

  function middle(points) {
    const xs = points.map((p) => p[0]);
    const ys = points.map((p) => p[1]);
    return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2];
  }

  /** Cánh cửa mở về bên trái hướng start → end. */
  function swing(o) {
    if (o.kind !== "door" || !o.hinge || o.hinge === "double") return "";
    const [a, b] = o.hinge === "left" ? [o.start, o.end] : [o.end, o.start];
    const leaf = [o.start[1] - o.end[1], o.end[0] - o.start[0]];
    const tip = [a[0] + leaf[0], a[1] + leaf[1]];
    const r = Math.hypot(...leaf);
    return `M${a[0]} ${-a[1]}L${tip[0]} ${-tip[1]}A${r} ${r} 0 0 ${o.hinge === "left" ? 1 : 0} ${b[0]} ${-b[1]}`;
  }

  const viewBox = () => plan.getAttribute("viewBox").split(" ").map(Number);
  plan.addEventListener(
    "wheel",
    (event) => {
      if (!plan.hasAttribute("viewBox")) return;
      event.preventDefault();
      const [x, y, w, h] = viewBox();
      const k = event.deltaY > 0 ? 1.15 : 1 / 1.15;
      const at = new DOMPoint(event.clientX, event.clientY).matrixTransform(plan.getScreenCTM().inverse());
      plan.setAttribute("viewBox", [at.x - (at.x - x) * k, at.y - (at.y - y) * k, w * k, h * k].join(" "));
    },
    { passive: false },
  );
  plan.addEventListener("pointermove", (event) => {
    if (!(event.buttons & 1) || !plan.hasAttribute("viewBox")) return;
    const [x, y, w, h] = viewBox();
    const scale = plan.getScreenCTM().a;
    plan.setAttribute("viewBox", [x - event.movementX / scale, y - event.movementY / scale, w, h].join(" "));
  });

  render();
  return { open: () => dialog.showModal() };
}
