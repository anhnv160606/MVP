// Logic thuần của trình xem 3D (§16.2), không chạm DOM và không cần thư viện 3D: kiểm bằng node.
import { deviceName, planOverlay } from "./ui.js";

/** Tăng khi đổi cách chuyển IFC → .frag (frontend/viewer3d/src/convert.worker.js) để bỏ cache cũ. */
export const CONVERTER_VERSION = 1;
export const CACHE_NAME = "viewer3d-frag";
export const cacheKey = (modelRevision) =>
  `/viewer3d-cache/v${CONVERTER_VERSION}/${encodeURIComponent(modelRevision)}`;

/** IFC: z hướng lên. three.js: y hướng lên. Cả hai đều theo mét. */
export const ifcToThree = ({ x, y, z }) => ({ x, y: z, z: y === 0 ? 0 : -y });
export const threeToIfc = ({ x, y, z }) => ({ x, y: z === 0 ? 0 : -z, z: y });

const round2 = (v) => Math.round(v * 100) / 100;
const PAD_M = 0.05; // chừa hai đầu để mốc cao nhất không cắt vào mái

/**
 * Khoảng cao độ IFC của thanh trượt, từ hộp bao three.js của model. `lift` là độ dời theo phương đứng mà
 * bộ chuyển IFC áp vào model (y trong cảnh = cao độ IFC + lift).
 */
export function heightRange(box, lift = 0) {
  return {
    min: Math.floor((box.min.y - lift - PAD_M) * 100) / 100,
    max: Math.ceil((box.max.y - lift + PAD_M) * 100) / 100,
  };
}

/** Cao độ hợp lệ trong khoảng (nhận cả dấu phẩy thập phân); không phải số → null. */
export function clampHeight(value, range) {
  const text = String(value ?? "").trim().replace(",", ".");
  const number = text === "" ? NaN : Number(text);
  if (!Number.isFinite(number)) return null;
  return round2(Math.min(range.max, Math.max(range.min, number)));
}

export const formatHeight = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)} m`;

/** Mốc cắt theo tầng, cùng cao độ cắt với mặt bằng 2D (`cut_z`), từ thấp lên cao. */
export function storeyMarks(storeys, range) {
  return [...(storeys || [])]
    .sort((a, b) => a.elevation - b.elevation)
    .map((s) => ({ guid: s.guid, name: s.name || formatHeight(s.elevation), height: clampHeight(s.cut_z, range) }))
    .filter((m) => m.height !== null);
}

/**
 * Thiết bị và tủ của bản nháp ở mọi tầng, kèm vị trí trong cảnh 3D. `shapes`: kết quả `device-shapes` (§6.5);
 * thiết bị có trong đó mang `shape` (khóa hình) và phép đặt giống file IFC, còn lại vẽ bằng ký hiệu.
 */
export function sceneMarkers(overlay, shapes) {
  const items3d = (shapes && shapes.items) || {};
  const items = [...((overlay && overlay.devices) || []), ...((overlay && overlay.panels) || [])];
  const out = [];
  for (const storeyId of new Set(items.map((item) => item.storey_id))) {
    const { devices, panels } = planOverlay(storeyId, overlay);
    for (const m of [...devices, ...panels]) {
      if (![m.x, m.y, m.z].every(Number.isFinite)) continue;
      const marker = { id: m.id, kind: m.kind, name: deviceName(m.item), height: m.z, yaw: m.yaw || 0, at: ifcToThree(m) };
      const placed = items3d[m.id];
      if (placed && shapes.shapes[placed.shape]) {
        const [dx, dy] = placed.shift_m;
        marker.shape = placed.shape;
        marker.yaw = placed.rotation_deg;
        marker.ceiling = Boolean(placed.ceiling);
        marker.inner = (placed.inner || [])
          .filter((part) => shapes.shapes[part.shape])
          .map((part) => ({ shape: part.shape, at: ifcToThree({ x: part.at_m[0], y: part.at_m[1], z: part.at_m[2] }) }));
        marker.at = ifcToThree({ x: m.x + dx, y: m.y + dy, z: m.z });
      }
      out.push(marker);
    }
  }
  return out;
}

/** Bề dày vẽ cáp trong cảnh 3D (mét) — chỉ để nhìn, không phải tiết diện thật. */
/** Khoảng hạ cáp dưới mặt cắt khi nhìn từ trên (chỉ để vẽ, không phải giá trị kỹ thuật). */
export const CABLE_BELOW_CUT_M = 0.05;
export const CABLE_DRAW_M = { feeder: 0.05, circuit: 0.028 };

/**
 * Hộp vẽ cho từng đoạn tuyến cáp (M23): mỗi đoạn song song một trục nên là một hộp dài theo trục đó.
 * `overlay.lines` (sizing) có thì gắn tên cáp và thiết bị bảo vệ để hiện khi bấm.
 */
export function cableBoxes(overlay, flatten = null) {
  const lines = new Map(((overlay && overlay.lines) || []).map((l) => [l.route_id, l]));
  const lower = (p) => (flatten && p.z > flatten.cut_z && p.z <= flatten.up_to_z ? { ...p, z: flatten.draw_z } : p);
  const out = [];
  for (const route of (overlay && overlay.routes) || []) {
    const line = lines.get(route.route_id);
    const d = CABLE_DRAW_M[route.owner_type] || CABLE_DRAW_M.circuit;
    for (const seg of route.segments || []) {
      const a = ifcToThree(lower(seg.start));
      const b = ifcToThree(lower(seg.end));
      const span = [Math.abs(a.x - b.x), Math.abs(a.y - b.y), Math.abs(a.z - b.z)];
      if (span.every((v) => v < 1e-6)) continue;
      out.push({
        route_id: route.route_id,
        owner_type: route.owner_type,
        owner_id: route.owner_id,
        center: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, z: (a.z + b.z) / 2 },
        size: span.map((v) => (v < 1e-6 ? d : v + d)),
        height: Math.min(seg.start.z, seg.end.z),
        designation: line ? line.cable.designation : null,
        protection: line && line.protection ? `${line.protection.kind.toUpperCase()} ${line.protection.in_a} A` : null,
      });
    }
  }
  return out;
}

/**
 * Nhìn từ trên với mặt cắt `height` (cao độ IFC): cáp đi trên trần của tầng đang cắt bị mặt cắt che, nên hạ
 * chúng xuống ngay dưới mặt cắt để thấy như mặt bằng 2D. Chỉ hạ phần nằm giữa mặt cắt và sàn tầng trên
 * (`up_to_z`); cáp tầng trên vẫn bị cắt. Không cắt hoặc không nhìn từ trên → null (vẽ đúng cao độ).
 */
export function cableFlatten(storeys, height, range, topView) {
  if (!topView || !range || height === null || height === undefined || height >= range.max) return null;
  const above = [...(storeys || [])].map((s) => s.elevation).filter((z) => Number.isFinite(z) && z > height);
  return { cut_z: height, up_to_z: above.length ? Math.min(...above) : Infinity, draw_z: height - CABLE_BELOW_CUT_M };
}

/** Dòng chữ khi bấm một đoạn cáp trong 3D. `name`: tên mạch/feeder. */
export function cableText(box, name) {
  const kind = box.owner_type === "feeder" ? "Cáp trục" : "Mạch nhánh";
  const spec = box.designation ? ` · ${box.designation}${box.protection ? " · " + box.protection : ""}` : " · chưa tính sizing";
  return `${kind} ${name || box.owner_id}${spec}`;
}

/** Đỉnh của lưới IFC (x, y, z liền nhau) sang trục three.js. */
export function threePositions(positions) {
  const out = new Float32Array(positions.length);
  for (let i = 0; i < positions.length; i += 3) {
    const p = ifcToThree({ x: positions[i], y: positions[i + 1], z: positions[i + 2] });
    out.set([p.x, p.y, p.z], i);
  }
  return out;
}

export const BADGE_BELOW_PX = 8; // thiết bị nhỏ hơn mức này trên màn hình thì hiện chấm màu
export const BADGE_PX = 7;

/** Số mét ứng với một pixel ở khoảng cách `distance` tới camera. */
export function metersPerPixel(camera, distance, viewHeight) {
  const span = camera.isOrthographicCamera
    ? camera.top - camera.bottom
    : 2 * distance * Math.tan((camera.fov * Math.PI) / 360);
  return span / (camera.zoom || 1) / Math.max(viewHeight, 1);
}

/** Đường kính chấm màu (mét) của thiết bị cỡ `size` mét; 0 = thiết bị đủ lớn, không cần chấm. */
export const badgeSize = (size, perPixel) => (size / perPixel < BADGE_BELOW_PX ? BADGE_PX * perPixel : 0);

/**
 * Bọc một việc bất đồng bộ: mỗi lúc chạy một lượt, các lời gọi dồn lại chỉ giữ giá trị cuối.
 * Kéo mặt cắt sinh hàng chục cao độ mỗi giây; tính lại mặt tô cho từng cao độ thì không kịp.
 */
export function latestOnly(task, onError = () => {}) {
  let running = null;
  let next = null;
  async function drain() {
    while (next) {
      const { value } = next;
      next = null;
      try {
        await task(value);
      } catch (error) {
        onError(error);
      }
    }
    running = null;
  }
  return (value) => {
    next = { value };
    if (!running) running = drain();
    return running;
  };
}
