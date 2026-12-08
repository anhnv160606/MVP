// F044 (§10.9) — tab dev "Ứng viên ổ cắm": vẽ ứng viên giữ/bị loại và slot LLM đã chọn của một phòng.
// Chỉ hiện khi backend bật DEV_TOOLS_ENABLED (router /dev/devices/* có mặt).

const PAD_M = 0.6;
const LAYERS = ["kept", "rejected", "chosen", "others"];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// Thiết bị của draft: ổ cắm đặt theo slot O* = LLM đã chọn; còn lại (đèn, công tắc...) = khác.
export function splitDevices(devices) {
  const chosen = [];
  const others = [];
  for (const d of devices || []) (d.type === "outlet" && d.slot && d.slot.startsWith("O") ? chosen : others).push(d);
  return { chosen, others };
}

export function candidateSvg(view, layers = {}, scale = 70) {
  const on = (name) => layers[name] !== false;
  const xs = view.footprint.map((p) => p[0]);
  const ys = view.footprint.map((p) => p[1]);
  if (!xs.length) return `<svg xmlns="http://www.w3.org/2000/svg" width="300" height="40"><text x="6" y="24">Phòng không có mặt bằng</text></svg>`;
  const x0 = Math.min(...xs) - PAD_M;
  const y0 = Math.min(...ys) - PAD_M;
  const w = Math.max(...xs) - x0 + PAD_M;
  const h = Math.max(...ys) - y0 + PAD_M;
  const px = (x) => ((x - x0) * scale).toFixed(1);
  const py = (y) => ((y0 + h - y) * scale).toFixed(1);
  const out = [
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${(w * scale).toFixed(0)} ${(h * scale).toFixed(0)}" font-family="sans-serif" font-size="11">`,
    `<polygon points="${view.footprint.map(([x, y]) => `${px(x)},${py(y)}`).join(" ")}" fill="#f6f6f2" stroke="#999"/>`,
  ];
  for (const wall of view.walls) {
    const [[ax, ay], [bx, by]] = [wall.start, wall.end];
    out.push(
      `<line x1="${px(ax)}" y1="${py(ay)}" x2="${px(bx)}" y2="${py(by)}" stroke="${wall.external ? "#555" : "#999"}" ` +
        `stroke-width="${Math.max(wall.thickness_m * scale, 2).toFixed(1)}" stroke-opacity="0.35"/>`,
      `<text x="${px((ax + bx) / 2)}" y="${py((ay + by) / 2)}" fill="#444">${esc(wall.label)}</text>`,
    );
  }
  for (const o of view.openings) {
    const colour = o.kind === "door" ? "#1f5fbf" : "#16a0b5";
    const [x1, x2] = [px(o.min[0]), px(o.max[0])].map(Number);
    const [y1, y2] = [py(o.min[1]), py(o.max[1])].map(Number);
    out.push(
      `<rect x="${Math.min(x1, x2)}" y="${Math.min(y1, y2)}" width="${Math.abs(x2 - x1)}" height="${Math.abs(y2 - y1)}" fill="${colour}" fill-opacity="0.5">` +
        `<title>${esc(o.label)} ${o.kind} ${esc(o.wall)} ${o.span_m.join("–")} m</title></rect>`,
      `<text x="${Math.min(x1, x2)}" y="${Math.min(y1, y2) - 4}" fill="${colour}">${esc(o.label)}</text>`,
    );
  }
  if (on("rejected")) {
    for (const r of view.rejected) {
      const [cx, cy] = [Number(px(r.x_m)), Number(py(r.y_m))];
      out.push(
        `<g class="rejected" stroke="#aaa"><title>${esc(r.wall_ref)}: ${esc(r.reason)}</title>` +
          `<line x1="${cx - 4}" y1="${cy - 4}" x2="${cx + 4}" y2="${cy + 4}"/><line x1="${cx - 4}" y1="${cy + 4}" x2="${cx + 4}" y2="${cy - 4}"/></g>`,
      );
    }
  }
  if (on("kept")) {
    for (const c of view.kept) {
      const [cx, cy] = [px(c.x_m), py(c.y_m)];
      out.push(
        `<g class="kept"><title>${esc(c.label)} ${esc(c.wall_ref)} ${esc(c.tags.join("|"))}</title>` +
          `<circle cx="${cx}" cy="${cy}" r="6" fill="white" stroke="#1a8f3c" stroke-width="2"/>` +
          `<text x="${Number(cx) + 7}" y="${Number(cy) - 6}" fill="#1a8f3c">${esc(c.label)}</text></g>`,
      );
    }
  }
  const { chosen, others } = splitDevices(view.devices);
  if (on("others")) {
    for (const d of others) {
      const colour = d.type === "light" ? "#d9a400" : d.type === "switch" ? "#1f5fbf" : "#777";
      out.push(
        `<g class="other"><title>${esc(d.type)} ${esc(d.name || d.id)}</title>` +
          `<rect x="${Number(px(d.x_m)) - 4}" y="${Number(py(d.y_m)) - 4}" width="8" height="8" fill="${colour}"/></g>`,
      );
    }
  }
  if (on("chosen")) {
    for (const d of chosen) {
      out.push(
        `<g class="chosen"><title>LLM chọn ${esc(d.slot)} ${esc(d.name || "")}</title>` +
          `<circle cx="${px(d.x_m)}" cy="${py(d.y_m)}" r="5" fill="#d1382c"/></g>`,
      );
    }
  }
  out.push("</svg>");
  return out.join("\n");
}

export function summary(view) {
  const { chosen } = splitDevices(view.devices);
  const reasons = {};
  for (const r of view.rejected) reasons[r.reason] = (reasons[r.reason] || 0) + 1;
  return { kept: view.kept.length, rejected: view.rejected.length, chosen: chosen.length, reasons };
}

// --- DOM ---------------------------------------------------------------------------------

const $ = (id) => document.getElementById(id);

async function get(path) {
  const headers = {};
  const token = localStorage.getItem("api_token") || "";
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { headers });
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`${response.status}: ${body?.error?.message || body?.detail || response.statusText}`);
  return body;
}

let current = null;

function layers() {
  return Object.fromEntries(LAYERS.map((name) => [name, $(`c-layer-${name}`).checked]));
}

function draw() {
  if (!current) return;
  $("c-svg").innerHTML = candidateSvg(current, layers());
  const s = summary(current);
  const reasons = Object.entries(s.reasons).map(([k, v]) => `${k}: ${v}`).join(", ");
  const run = current.agent_run_id ? ` · lượt Agent ${current.agent_run_id}` : "";
  const draft = current.draft ? ` · draft v${current.draft.version}` : " · chưa có draft";
  $("c-info").textContent = `${current.name}: giữ ${s.kept}, loại ${s.rejected} (${reasons || "—"}), LLM chọn ${s.chosen}${draft}${run}`;
  $("c-notes").textContent = (current.notes || []).join(" · ");
  $("c-tags").replaceChildren(
    ...current.kept.map((c) => {
      const li = document.createElement("li");
      li.textContent = `${c.label} ${c.wall_ref} ${c.tags.join("|")}`;
      return li;
    }),
  );
}

async function loadRooms() {
  const project = $("c-project").value.trim();
  if (!project) return;
  $("c-error").textContent = "";
  try {
    const { items } = await get(`/dev/devices/rooms?project_id=${encodeURIComponent(project)}`);
    $("c-room").replaceChildren(
      ...items.map((r) => {
        const option = document.createElement("option");
        option.value = r.space_id;
        option.textContent = `${r.name} (${r.space_id})`;
        return option;
      }),
    );
    await loadRoom();
  } catch (error) {
    $("c-error").textContent = error.message;
  }
}

async function loadRoom() {
  const project = $("c-project").value.trim();
  const room = $("c-room").value;
  if (!project || !room) return;
  $("c-error").textContent = "";
  try {
    current = await get(`/dev/devices/candidates?project_id=${encodeURIComponent(project)}&space_id=${encodeURIComponent(room)}`);
    draw();
  } catch (error) {
    $("c-error").textContent = error.message;
  }
}

if (typeof document !== "undefined") {
  document.addEventListener("DOMContentLoaded", async () => {
    // Router chỉ có khi DEV_TOOLS_ENABLED: thiếu project_id → 422; không có router → 404.
    const probe = await fetch("/dev/devices/rooms").catch(() => null);
    if (!probe || probe.status === 404) return;
    $("tab-candidates").hidden = false;
    const project = new URLSearchParams(location.search).get("project_id");
    if (project) $("c-project").value = project;
    $("c-load").addEventListener("click", loadRooms);
    $("c-room").addEventListener("change", loadRoom);
    for (const name of LAYERS) $(`c-layer-${name}`).addEventListener("change", draw);
  });
}
