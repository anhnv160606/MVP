// Form thêm/sửa phần tử (§8.3.1, F047): dựng từ mô tả trường của backend (`POST draft/form`), không tự
// biết trường nào sửa được. Logic thuần (so sánh, kiểm tra, thao tác) nằm ở ui.js.
import { fieldErrors, formChanges, parseFieldValue } from "./ui.js";

const MOUNTING = new Set(["space_id", "x_m", "y_m", "mounting_height_m", "host_id", "yaw_deg"]);
const DEBOUNCE_MS = 350;

function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const k in props || {}) {
    if (k === "class") e.className = props[k];
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), props[k]);
    else if (props[k] !== undefined && props[k] !== null && props[k] !== false) e.setAttribute(k, props[k] === true ? "" : props[k]);
  }
  for (const c of kids) if (c !== null && c !== undefined && c !== false) e.append(c);
  return e;
}

/**
 * Mở form trong `container`.
 * `load(values)` → EntityForm; `onPreview(values)` mỗi khi vị trí đổi; `onSave(changes, reason, form)`.
 * Trả `{ ready, setPoint({x, y}, spaceId) }`: kéo/bấm trên mặt bằng cập nhật ô nhập.
 */
export function openEntityForm(container, { initial, defaultReason, load, onPreview, onSave, onCancel }) {
  let form = null; // EntityForm mới nhất
  let original = null; // giá trị đang lưu trong draft (form sửa)
  let values = { ...initial };
  const touched = new Set(Object.keys(initial || {}));
  const inputs = new Map();
  let seq = 0;
  let timer = null;

  const title = h("h2", {}, "Đang tải form…");
  const hint = h("p", { class: "sub" }, "Gõ số, hoặc bấm/kéo ký hiệu màu vàng trên mặt bằng để đổi vị trí. Chỉ ghi khi bấm Lưu.");
  const body = h("div", { class: "entity-fields" });
  const reason = h("input", { maxlength: "500", value: defaultReason || "", "aria-label": "Lý do" });
  const msg = h("p", { class: "sub", role: "status" });
  const save = h("button", { type: "submit", class: "primary", disabled: true }, "Lưu");
  const cancel = h("button", { type: "button", onclick: onCancel }, "Hủy");
  const root = h(
    "form",
    { class: "entity-form", novalidate: true, onsubmit: submit },
    title, hint, body,
    h("label", { class: "field" }, "Lý do", reason),
    msg,
    h("div", { class: "actions entity-actions" }, save, cancel),
  );
  container.replaceChildren(root);

  function say(text, error = false) {
    msg.textContent = text || "";
    msg.classList.toggle("error-text", error);
  }

  function changes() {
    return formChanges(form.fields, original, values, touched);
  }

  async function refresh() {
    clearTimeout(timer);
    const mine = ++seq;
    const sent = form ? changes() : { ...values };
    const before = values;
    save.disabled = true;
    say(form ? "Đang cập nhật vị trí và lựa chọn…" : "Đang đọc hình học phòng… (lần đầu với file lớn có thể mất một lúc)");
    try {
      const next = await load(sent);
      if (mine !== seq) return;
      if (!form && next.entity_id) original = (await originalValues(next, sent)) || next.values;
      if (mine !== seq) return;
      form = next;
      // Vị trí theo backend (đã bắt vào tường); trường khác giữ giá trị kỹ sư đang nhập.
      const local = values;
      values = { ...next.values };
      for (const [key, value] of Object.entries(sent)) if (!MOUNTING.has(key)) values[key] = value;
      for (const key of touched) {
        // MOUNTING: chỉ giữ khi kỹ sư gõ thêm trong lúc chờ (giá trị khác lúc gửi).
        if (key in local && (!MOUNTING.has(key) || local[key] !== before[key])) values[key] = local[key];
      }
      draw();
      save.disabled = false;
      say(next.notes.join(" "), next.notes.length > 0);
      onPreview(values);
    } catch (error) {
      if (mine !== seq) return;
      save.disabled = !form;
      say(error.message, true);
    }
  }

  /** Form sửa mở bằng kéo thả đã mang x, y mới: lấy giá trị đang lưu để biết trường nào đổi. */
  async function originalValues(next, sent) {
    return Object.keys(sent).length ? (await load({})).values : next.values;
  }

  function later() {
    clearTimeout(timer);
    timer = setTimeout(refresh, DEBOUNCE_MS);
  }

  function changed(field, raw) {
    let value;
    try {
      value = parseFieldValue(field, raw);
    } catch (error) {
      inputs.get(field.key)?.classList.add("invalid");
      save.disabled = true;
      return say(error.message, true);
    }
    values[field.key] = value;
    touched.add(field.key);
    if (field.key === "device_type") {
      // Đổi loại: lựa chọn kỹ thuật của loại cũ không còn nghĩa, lấy lại mặc định.
      for (const key of [...touched]) if (!["device_type", "name", "space_id", "x_m", "y_m", "note"].includes(key)) touched.delete(key);
    }
    if (["space_id", "x_m", "y_m"].includes(field.key)) for (const key of ["host_id", "yaw_deg"]) touched.delete(key);
    const option = field.kind === "select" ? field.options.find((o) => o.value === value) : null;
    const fill = (option && option.fill) || {};
    for (const [key, filled] of Object.entries(fill)) {
      if (filled === null || filled === undefined) continue;
      values[key] = filled;
      touched.add(key);
    }
    if (Object.keys(fill).length) draw();
    check();
    if (field.refresh) (field.kind === "number" ? later : refresh)();
    else if (MOUNTING.has(field.key)) onPreview(values);
  }

  function check() {
    const errors = fieldErrors(form.fields, values);
    const bad = new Set(errors.map((e) => e.key));
    for (const [key, input] of inputs) input.classList.toggle("invalid", bad.has(key));
    save.disabled = errors.length > 0;
    say(errors.length ? errors[0].message : "", errors.length > 0);
    return errors;
  }

  function control(field) {
    const value = values[field.key];
    const common = { name: field.key, id: `ef-${field.key}`, disabled: field.readonly };
    let input;
    if (field.kind === "select") {
      const index = field.options.findIndex((o) => o.value === value);
      const unknown = index < 0 && value !== null && value !== undefined;
      input = h("select", common);
      if (field.nullable || index < 0) input.append(h("option", { value: "" }, unknown ? String(value) : "—"));
      field.options.forEach((o, i) => input.append(h("option", { value: String(i), selected: i === index }, o.label)));
      input.addEventListener("change", () => changed(field, input.value));
    } else if (field.kind === "bool") {
      input = h("input", { ...common, type: "checkbox", checked: Boolean(value) });
      input.addEventListener("change", () => changed(field, input.checked));
    } else if (field.kind === "multiselect") {
      const chosen = new Set(value || []);
      input = h("div", { class: "checks", id: common.id });
      for (const o of field.options) {
        const box = h("input", { type: "checkbox", checked: chosen.has(o.value) });
        box.addEventListener("change", () => {
          if (box.checked) chosen.add(o.value);
          else chosen.delete(o.value);
          changed(field, chosen);
        });
        input.append(h("label", {}, box, o.label));
      }
      if (!field.options.length) input.append(h("span", { class: "sub" }, "Phòng này chưa có lựa chọn"));
    } else if (field.kind === "textarea") {
      input = h("textarea", { ...common, rows: "2" });
      input.value = value ?? "";
      input.addEventListener("input", () => changed(field, input.value));
    } else {
      input = h("input", { ...common, type: "text", inputmode: field.kind === "number" ? "decimal" : undefined, autocomplete: "off" });
      input.value = value ?? "";
      input.addEventListener("input", () => changed(field, input.value));
      if (field.kind === "number" && field.step) {
        input.addEventListener("keydown", (e) => {
          const dir = { ArrowUp: 1, ArrowDown: -1 }[e.key];
          if (!dir || typeof values[field.key] !== "number") return;
          e.preventDefault();
          const next = Math.round((values[field.key] + dir * field.step) * 1e6) / 1e6;
          input.value = String(next);
          changed(field, input.value);
        });
      }
    }
    return input;
  }

  function draw() {
    const active = document.activeElement && body.contains(document.activeElement) ? document.activeElement : null;
    const focus = active && { id: active.id, start: active.selectionStart, text: active.value };
    title.textContent = form.title;
    inputs.clear();
    const groups = new Map();
    for (const field of form.fields) {
      if (!groups.has(field.group)) groups.set(field.group, h("fieldset", {}, h("legend", {}, field.group)));
      const input = control(field);
      inputs.set(field.key, input);
      const saved = original && !["host_id", "yaw_deg"].includes(field.key) && field.key in changes();
      const name = `${field.label}${field.unit ? ` (${field.unit})` : ""}${field.required ? " *" : ""}`;
      groups.get(field.group).append(
        h(
          "div",
          { class: `entity-field kind-${field.kind}${saved ? " changed" : ""}`, "data-field": field.key },
          h("label", { for: `ef-${field.key}` }, name),
          input,
          field.help ? h("small", {}, field.help) : null,
        ),
      );
    }
    body.replaceChildren(...groups.values());
    if (focus && focus.id) {
      const again = document.getElementById(focus.id);
      if (again) {
        again.focus();
        if (again.type === "text" && focus.start !== null) again.setSelectionRange(focus.start, focus.start);
      }
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (!form || save.disabled || check().length) return;
    const sent = changes();
    if (!Object.keys(sent).length) return say("Chưa có trường nào thay đổi.");
    save.disabled = cancel.disabled = true;
    say("Đang kiểm tra và lưu… (lần lưu đầu với file IFC lớn có thể mất vài phút)");
    try {
      await onSave(sent, reason.value, form);
    } catch (error) {
      say(`Không lưu được: ${error.message}`, true);
      save.disabled = cancel.disabled = false;
    }
  }

  return {
    ready: refresh(),
    setPoint(point, spaceId) {
      values = { ...values, x_m: Math.round(point.x * 1000) / 1000, y_m: Math.round(point.y * 1000) / 1000 };
      if (spaceId) values.space_id = spaceId;
      for (const key of ["x_m", "y_m", "space_id"]) touched.add(key);
      for (const key of ["host_id", "yaw_deg"]) touched.delete(key);
      onPreview(values);
      return refresh();
    },
  };
}
