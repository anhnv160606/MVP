// Bố cục SLD trên Workbench (M21), logic thuần không chạm DOM: tính tọa độ (px) để sld.js vẽ SVG.
// Nội dung giống SLD của sld/renderer.py (cây tủ, thanh cái, mạch, nhóm RCD, feeder; thêm CB/cáp khi có
// bản nháp Tiết diện); chỉ khác cách trình bày. Hằng số ở đây là bố cục màn hình, không phải giá trị kỹ thuật.

export const SLD_COLORS = [
  "#ef5350", "#42a5f5", "#66bb6a", "#ffa726", "#ab47bc", "#26c6da", "#d4e157", "#ec407a",
  "#8d6e63", "#5c6bc0", "#9ccc65", "#ffca28", "#26a69a", "#7e57c2", "#ff7043", "#78909c",
];

const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
const num = (v) => typeof v === "number" && Number.isFinite(v);

// --- định dạng giống sld/renderer.py ------------------------------------------------------------
export const kw = (w) => (num(w) ? (w / 1000).toFixed(2) : "—");
export const amps = (a) => (num(a) ? a.toFixed(1) : "—");
export const phasesText = (p) => ((p || []).length ? p.join("/") : "—");
export const roleLabel = (role) => ({ main: "Tủ tổng", storey: "Tủ tầng", sub: "Tủ phụ" })[role] || role;
const g = (v) => String(Number(v));
export function deviceText(p) {
  let text = `${String(p.kind).toUpperCase()} ${p.curve || ""}${g(p.in_a)}A ${p.poles}P`;
  if (p.idn_ma !== null && p.idn_ma !== undefined) text = `${text} ${p.idn_ma}mA ${p.rcd_type || ""}`.trimEnd();
  return text;
}
export function cableText(c) {
  const size = c.cores <= 1 ? g(c.phase_mm2) : `${c.cores}×${g(c.phase_mm2)}`;
  return `${c.material}/${c.insulation} ${size}`;
}
export function lineSummary(line) {
  return `${deviceText(line.protection)} · ${cableText(line.cable)} mm² · L ${line.length_m.toFixed(1)} m · ` +
    `${line.installation.method} · ΔU ${line.voltage_drop.du_total_pct.toFixed(2)} % · ` +
    `Ik max ${line.short_circuit.ik_max_origin_ka.toFixed(2)} kA`;
}

/** Kết quả Tiết diện tra theo id; null khi chưa có bản nháp Tiết diện. */
export function sizingIndex(sizing) {
  if (!sizing) return null;
  return {
    lines: new Map((sizing.lines || []).map((l) => [l.owner_id, l])),
    rcd: new Map((sizing.rcd_selections || []).map((r) => [r.rcd_group_id, r])),
    panels: new Map((sizing.panel_selections || []).map((p) => [p.panel_id, p])),
  };
}

// --- cây tủ: dải theo tầng, cột theo phòng --------------------------------------------------------
const T = { left: 210, top: 16, pw: 104, ph: 66, gap: 14, colPad: 14, colGap: 22, head: 30, lane: 9, srcW: 170, srcH: 30 };

/**
 * Cây tủ: [{bands, columns, panels, feeders, source, width, height}]. Tầng cao ở trên; trong mỗi tầng,
 * tủ gom theo phòng (`location.space_id`), cột xếp theo x của tủ. Feeder: đi xuống từ đáy tủ cấp
 * (mỗi feeder một làn ngang dưới dải tủ), ngang tới tủ nhận rồi lên đáy (hoặc xuống đỉnh) tủ nhận.
 */
export function treeLayout(data) {
  const d = data || {};
  const storeyInfo = new Map((d.storeys || []).map((s) => [s.guid, s]));
  const roomName = d.roomName || ((id) => id || "");
  const panels = [...(d.panels || [])].sort((a, b) => cmp(a.name || "", b.name || "") || cmp(a.panel_id, b.panel_id));
  const byId = new Map(panels.map((p) => [p.panel_id, p]));
  const circuitCount = new Map();
  for (const c of d.circuits || []) circuitCount.set(c.panel_id, (circuitCount.get(c.panel_id) || 0) + 1);

  const elev = (sid) => (storeyInfo.has(sid) ? storeyInfo.get(sid).elevation : -Infinity);
  const bandIds = [...new Set(panels.map((p) => p.storey_id))].sort((a, b) => elev(b) - elev(a) || cmp(a, b));
  const feeders = [...(d.feeders || [])]
    .filter((f) => byId.has(f.downstream_panel_id))
    .sort((a, b) => cmp(a.feeder_id, b.feeder_id));
  const colorOf = new Map(feeders.map((f, i) => [f.feeder_id, SLD_COLORS[i % SLD_COLORS.length]]));

  // vị trí x của tủ: cột theo phòng trong từng dải
  const px = new Map();
  const columns = [];
  let width = T.left;
  const bandCols = new Map();
  for (const sid of bandIds) {
    const groups = new Map();
    for (const p of panels.filter((x) => x.storey_id === sid)) {
      const key = (p.location && p.location.space_id) || "";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(p);
    }
    const xOf = (p) => (p.location && p.location.position_m ? p.location.position_m.x : Infinity);
    for (const list of groups.values()) list.sort((a, b) => xOf(a) - xOf(b) || cmp(a.name || "", b.name || ""));
    const cols = [...groups.entries()].sort(
      ([ka, a], [kb, b]) => Math.min(...a.map(xOf)) - Math.min(...b.map(xOf)) || cmp(ka, kb),
    );
    let x = T.left;
    const placed = [];
    for (const [space, list] of cols) {
      const w = list.length * T.pw + (list.length - 1) * T.gap + 2 * T.colPad;
      list.forEach((p, i) => px.set(p.panel_id, x + T.colPad + i * (T.pw + T.gap)));
      placed.push({ space_id: space || null, label: space ? roomName(space) : "Chưa có phòng", x, w, storey_id: sid });
      x += w + T.colGap;
    }
    bandCols.set(sid, placed);
    width = Math.max(width, x);
  }

  // Làn ngang dưới dải tủ. Feeder đi lên tầng trên: ra làn ở dải tủ cấp, sang trục đứng ở lề trái,
  // lên làn của dải tủ nhận rồi vào đáy tủ — không cắt qua hộp tủ. Feeder từ nguồn dùng vùng nguồn ở dưới.
  const bandOf = (pid) => bandIds.indexOf(byId.get(pid).storey_id);
  const kinds = new Map();
  const lanes = new Map(); // band index (-1 = nguồn) → [{f, role}]
  const addLane = (b, f, role) => {
    if (!lanes.has(b)) lanes.set(b, []);
    lanes.get(b).push({ f, role });
  };
  for (const f of feeders) {
    const bd = bandOf(f.downstream_panel_id);
    if (!f.upstream_panel_id || !byId.has(f.upstream_panel_id)) {
      kinds.set(f.feeder_id, "source");
      addLane(-1, f, "exit");
      continue;
    }
    const bu = bandOf(f.upstream_panel_id);
    const kind = bd < bu ? "up" : bd > bu ? "down" : "same";
    kinds.set(f.feeder_id, kind);
    addLane(bu, f, "exit");
    if (kind === "up") addLane(bd, f, "entry");
  }
  for (const list of lanes.values()) {
    list.sort((a, b) => cmp(a.role, b.role) || px.get(a.f.downstream_panel_id) - px.get(b.f.downstream_panel_id) || cmp(a.f.feeder_id, b.f.feeder_id));
  }
  const risers = feeders.filter((f) => kinds.get(f.feeder_id) === "up").map((f) => f.feeder_id);

  const bands = [];
  let y = T.top;
  bandIds.forEach((sid, i) => {
    const n = (lanes.get(i) || []).length;
    const h = T.head + T.ph + 18 + Math.max(n, 1) * T.lane + 14;
    const s = storeyInfo.get(sid);
    bands.push({ storey_id: sid, name: s ? s.name : "Không rõ tầng", elevation: s ? s.elevation : null, y, h, panelY: y + T.head });
    for (const col of bandCols.get(sid)) columns.push({ ...col, y: y + 10, h: T.head + T.ph - 2 });
    y += h;
  });
  const laneY = (b, f, role) => {
    const k = lanes.get(b).findIndex((x) => x.f === f && x.role === role);
    return b < 0 ? null : bands[b].panelY + T.ph + 18 + k * T.lane;
  };

  const boxes = panels.map((p) => {
    const band = bands[bandOf(p.panel_id)];
    return {
      panel_id: p.panel_id, name: p.name, role: p.role, x: px.get(p.panel_id), y: band.panelY, w: T.pw, h: T.ph,
      sub: `${roleLabel(p.role)} · ${(p.phases || []).length}P`,
      circuits: circuitCount.get(p.panel_id) || 0,
    };
  });
  const box = new Map(boxes.map((b) => [b.panel_id, b]));

  // nguồn: dưới dải cuối, thẳng hàng với các tủ nhận
  const roots = (lanes.get(-1) || []).map((x) => x.f);
  let source = null;
  if (roots.length) {
    const xs = roots.map((f) => box.get(f.downstream_panel_id).x + T.pw / 2);
    const cx = xs.reduce((a, b) => a + b, 0) / xs.length;
    const laneTop = y + 8;
    source = { x: cx - T.srcW / 2, y: laneTop + roots.length * T.lane + 6, w: T.srcW, h: T.srcH, laneTop };
    y = source.y + T.srcH + 16;
  }

  // điểm ra: mỗi tủ chia đều theo số feeder đi ra
  const outs = new Map();
  for (const f of feeders) if (f.upstream_panel_id && box.has(f.upstream_panel_id)) {
    if (!outs.has(f.upstream_panel_id)) outs.set(f.upstream_panel_id, []);
    outs.get(f.upstream_panel_id).push(f);
  }
  for (const list of outs.values()) list.sort((a, b) => px.get(a.downstream_panel_id) - px.get(b.downstream_panel_id) || cmp(a.feeder_id, b.feeder_id));

  const lines = feeders.map((f) => {
    const kind = kinds.get(f.feeder_id);
    const dn = box.get(f.downstream_panel_id);
    const dx = dn.x + dn.w / 2;
    let points;
    let labelY;
    if (kind === "source") {
      const k = roots.indexOf(f);
      const sx = source.x + ((k + 1) * source.w) / (roots.length + 1);
      const ly = source.laneTop + k * T.lane;
      points = [[sx, source.y], [sx, ly], [dx, ly], [dx, dn.y + dn.h]];
      labelY = ly - 3;
    } else {
      const up = box.get(f.upstream_panel_id);
      const sibs = outs.get(f.upstream_panel_id);
      const ux = up.x + ((sibs.indexOf(f) + 1) * up.w) / (sibs.length + 1);
      const bu = bandOf(f.upstream_panel_id);
      const ly = laneY(bu, f, "exit");
      if (kind === "up") {
        const gx = T.left - 26 - risers.indexOf(f.feeder_id) * 8;
        const ey = laneY(bandOf(f.downstream_panel_id), f, "entry");
        points = [[ux, up.y + up.h], [ux, ly], [gx, ly], [gx, ey], [dx, ey], [dx, dn.y + dn.h]];
        labelY = ey - 3;
      } else {
        points = [[ux, up.y + up.h], [ux, ly], [dx, ly], [dx, kind === "down" ? dn.y : dn.y + dn.h]];
        labelY = ly - 3;
      }
    }
    return {
      feeder_id: f.feeder_id, color: colorOf.get(f.feeder_id), name: f.name,
      upstream_panel_id: f.upstream_panel_id || null, downstream_panel_id: f.downstream_panel_id,
      points, label: { x: dx + 5, y: labelY },
      info: `${f.name} · ${phasesText(f.phases)} · Ptt ${kw(f.p_demand_w)} kW · Ib ${amps(f.ib_a)} A`,
    };
  });
  return { bands, columns, panels: boxes, feeders: lines, source, width: Math.max(width + 20, 900), height: y + 10, labelX: 16 };
}

// --- SLD một tủ: thanh cái ngang, mạch dọc, thẻ giá trị ----------------------------------------------
const P = { x0: 170, slot: 96, feedY: 24, busY: 104, rcdY: 128, subBusY: 192, cardY: 246, cardHead: 34, row: 15, pad: 6 };
const ROWS = [["phases", "Pha"], ["p_installed", "Pb (kW)"], ["p_demand", "Ptt (kW)"], ["ib", "Ib (A)"]];
const FINAL_ROWS = [
  ["device", "CB"], ["icn", "Icn (kA)"], ["cable", "Cáp (mm²)"], ["length", "L (m)"], ["method", "PP lắp"],
  ["du", "ΔU cộng dồn (%)"], ["ik_max", "Ik max (kA)"], ["ik_min", "Ik min (kA)"],
];

/** Mạch theo số thứ tự; mạch cùng nhóm RCD gom liền nhau tại vị trí mạch đầu của nhóm (như renderer). */
export function circuitBlocks(circuits, groups) {
  const ordered = [...(circuits || [])].sort((a, b) => a.number - b.number || cmp(a.circuit_id, b.circuit_id));
  const byGroup = new Map((groups || []).map((x) => [x.rcd_group_id, x]));
  const members = new Map();
  for (const c of ordered) if (c.rcd_group_id && byGroup.has(c.rcd_group_id)) {
    if (!members.has(c.rcd_group_id)) members.set(c.rcd_group_id, []);
    members.get(c.rcd_group_id).push(c);
  }
  const blocks = [];
  for (const c of ordered) {
    const gid = c.rcd_group_id;
    if (gid && byGroup.has(gid)) {
      if (members.has(gid)) {
        blocks.push({ group: byGroup.get(gid), circuits: members.get(gid) });
        members.delete(gid);
      }
    } else blocks.push({ group: null, circuits: [c] });
  }
  return blocks;
}

function circuitValues(c, sizing) {
  const values = { phases: phasesText(c.phases), p_installed: kw(c.p_installed_w), p_demand: kw(c.p_demand_w), ib: amps(c.ib_a) };
  if (!sizing) return values;
  const line = sizing.lines.get(c.circuit_id);
  if (!line) return { ...values, ...Object.fromEntries(FINAL_ROWS.map(([k]) => [k, "—"])) };
  const p = line.protection;
  return {
    ...values,
    device: `${String(p.kind).toUpperCase()} ${p.curve || ""}${g(p.in_a)} ${p.poles}P`,
    icn: num(p.breaking_capacity_ka) ? g(p.breaking_capacity_ka) : "—",
    cable: cableText(line.cable),
    length: line.length_m.toFixed(1),
    method: line.installation.method,
    du: line.voltage_drop.du_total_pct.toFixed(2),
    ik_max: line.short_circuit.ik_max_origin_ka.toFixed(2),
    ik_min: line.short_circuit.ik_min_end_ka.toFixed(3),
  };
}

function incomingLines(feeder, panels, sizing) {
  if (!feeder) return ["Nguồn: chưa có feeder cấp"];
  const up = feeder.upstream_panel_id;
  const source = up === null || up === undefined ? "Điểm đấu nối nguồn" : (panels.find((p) => p.panel_id === up) || {}).name || up;
  const out = [
    `${feeder.name} — từ ${source}`,
    `Pha ${phasesText(feeder.phases)} · Pb ${kw(feeder.p_installed_w)} kW · Ptt ${kw(feeder.p_demand_w)} kW · Ib ${amps(feeder.ib_a)} A`,
  ];
  if (sizing) {
    const line = sizing.lines.get(feeder.feeder_id);
    out.push(line ? lineSummary(line) : "Feeder chưa có cáp/CB (chưa có route)");
  }
  return out;
}

/**
 * SLD của một tủ: {head, incoming, bus, groups, circuits, rowLabels, width, height}. `sizing` = sizingIndex()
 * (null → SLD sơ bộ). Không chia trang: nhiều mạch thì rộng ra, màn hình cuộn ngang.
 */
export function panelLayout(panelId, data, sizing) {
  const d = data || {};
  const panels = d.panels || [];
  const panel = panels.find((p) => p.panel_id === panelId);
  if (!panel) return null;
  const circuits = (d.circuits || []).filter((c) => c.panel_id === panelId);
  const groups = [...(d.rcd_groups || [])].filter((x) => x.panel_id === panelId).sort((a, b) => cmp(a.rcd_group_id, b.rcd_group_id));
  const feeder = [...(d.feeders || [])].sort((a, b) => cmp(a.feeder_id, b.feeder_id)).find((f) => f.downstream_panel_id === panelId) || null;
  const rows = sizing ? [...ROWS, ...FINAL_ROWS] : ROWS;
  const cardH = P.cardHead + rows.length * P.row + P.pad;
  const selection = sizing ? sizing.panels.get(panelId) : null;

  let subtitle = `${roleLabel(panel.role)} · ${(panel.phases || []).length} pha (${phasesText(panel.phases)})`;
  if (selection) {
    subtitle += ` · Vỏ tủ ${selection.cabinet_catalog_id} · mô đun ${g(selection.modules_used)}/${selection.modules_available} (dự phòng ${g(selection.spare_pct)} %)`;
  }
  let busLabel = `${panel.name} · ${phasesText(panel.phases)} + N`;
  if (selection) busLabel += ` · CB tổng ${deviceText(selection.main_protection)} · Ik max ${selection.busbar_ik_max_ka.toFixed(2)} kA`;

  const blocks = circuitBlocks(circuits, groups);
  const slots = blocks.reduce((n, b) => n + b.circuits.length, 0);
  const busEnd = Math.max(P.x0 + (slots - 1) * P.slot + P.slot / 2, P.x0 + 120);
  const outGroups = [];
  const outCircuits = [];
  let slot = 0;
  for (const block of blocks) {
    const xs = block.circuits.map((_, i) => P.x0 + (slot + i) * P.slot);
    const shared = block.group && block.group.implementation === "shared_rccb";
    if (block.group) {
      const gr = block.group;
      const left = xs[0] - P.slot / 2 + 4;
      const right = xs[xs.length - 1] + P.slot / 2 - 4;
      const sel = sizing ? sizing.rcd.get(gr.rcd_group_id) : null;
      const center = (xs[0] + xs[xs.length - 1]) / 2;
      outGroups.push({
        rcd_group_id: gr.rcd_group_id, name: gr.name, shared,
        x: left, y: P.rcdY - 10, w: right - left, h: P.cardY + cardH + 8 - (P.rcdY - 10),
        info: `${shared ? "RCCB chung" : "RCBO từng mạch"} · IΔn ${gr.required_idn_ma ?? "?"} mA · loại ${gr.required_type ?? "?"}`,
        device: sel && sel.protection ? deviceText(sel.protection) : null,
        rcd: shared ? { x: center - 16, y: P.rcdY + 34, w: 32, h: 20, cx: center } : null,
        subBus: shared ? { x1: Math.min(xs[0], center - 12), x2: Math.max(xs[xs.length - 1], center + 12), y: P.subBusY } : null,
      });
    }
    block.circuits.forEach((c, i) => {
      const values = circuitValues(c, sizing);
      const top = shared ? P.subBusY : P.busY;
      outCircuits.push({
        circuit_id: c.circuit_id, number: c.number, name: c.name, x: xs[i], top,
        cbY: shared ? P.subBusY + 14 : P.rcdY + 26,
        rcbo: Boolean(block.group) && !shared,
        breaker: !(block.group && !shared) && Boolean(sizing && sizing.lines.has(c.circuit_id)),
        cardY: P.cardY, cardW: P.slot - 12, cardH,
        values: rows.map(([k]) => values[k]),
      });
    });
    slot += block.circuits.length;
  }
  return {
    head: {
      title: `${sizing ? "SLD hoàn chỉnh" : "SLD sơ bộ"} — ${panel.name}`,
      subtitle,
      note: sizing ? "SLD hoàn chỉnh — sau tính chọn cáp/thiết bị (Phase 3)" : "SLD sơ bộ — chưa chọn CB/RCD/cáp (Phase 3)",
    },
    panel_id: panelId,
    feeder_id: feeder ? feeder.feeder_id : null,
    incoming: { x: P.x0 - 40, y1: P.feedY, y2: P.busY, lines: incomingLines(feeder, panels, sizing) },
    bus: { x1: P.x0 - 50, x2: busEnd, y: P.busY, label: busLabel },
    groups: outGroups,
    circuits: outCircuits,
    rowLabels: rows.map(([, label], i) => ({ label, y: P.cardY + P.cardHead + i * P.row + 11 })),
    empty: circuits.length === 0,
    width: busEnd + P.slot / 2 + 30,
    height: P.cardY + cardH + 30,
  };
}
