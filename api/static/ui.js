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

// Màu theo §16.2: chưa bắt đầu, đang chạy, chờ duyệt, đã duyệt, stale, lỗi.
export const STATUS_LABELS = {
  not_started: "Chưa bắt đầu",
  running: "Đang chạy",
  in_review: "Chờ duyệt",
  applying: "Đang áp dụng",
  approved: "Đã duyệt",
  stale: "Lỗi thời (stale)",
  failed: "Lỗi",
};

export function statusClass(status) {
  if (status === "applying") return "status-running";
  return STATUS_LABELS[status] ? `status-${status.replace("_", "-")}` : "status-not-started";
}

/** Nút Duyệt: chỉ bật khi stage chờ duyệt và validation.valid === true. */
export function approveState(draft, stageStatus) {
  if (!draft) return { disabled: true, reason: "Chưa có bản nháp" };
  if (stageStatus !== "in_review") {
    return { disabled: true, reason: `Stage đang ${STATUS_LABELS[stageStatus] || stageStatus}` };
  }
  const validation = draft.validation || {};
  if (validation.valid !== true) {
    const errors = (validation.issues || []).filter((i) => i.severity === "error").length;
    return { disabled: true, reason: `Bản nháp chưa hợp lệ (${errors} lỗi)` };
  }
  return { disabled: false, reason: "" };
}

/** Thông báo stale của một stage (stale_reason từ stage_states), null nếu không stale. */
export function staleNotice(stage) {
  if (!stage || stage.status !== "stale") return null;
  const reason = stage.stale_reason || {};
  const source = reason.changed_stage ? ` do stage ${STAGE_LABELS[reason.changed_stage] || reason.changed_stage} thay đổi` : "";
  return `${STAGE_LABELS[stage.stage] || stage.stage}: lỗi thời (stale)${source}. Bấm Đối soát để cập nhật.`;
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

/** Trường cho chọn trong form sửa: khóa của thực thể trừ meta và id (backend kiểm tra quyền sửa). */
export function editableFields(section, item) {
  if (!item) return [];
  const { entity_id } = entityOf(section, item);
  return Object.keys(item || {}).filter(
    (k) => k !== "meta" && !(k.endsWith("_id") && String(item[k]) === entity_id),
  );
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
      return `Agent: ${p.text || ""}`;
    case "tool_start":
      return `→ gọi tool ${p.name}`;
    case "tool_result":
      return `← ${p.name}: ${(p.result && p.result.status) || "?"} (${(p.result && p.result.issues) || 0} issue)`;
    case "stage_status":
      return `Stage ${p.stage || ""} → ${STATUS_LABELS[p.status] || p.status}`;
    case "error":
      return `Lỗi: ${p.code || "?"}`;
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
