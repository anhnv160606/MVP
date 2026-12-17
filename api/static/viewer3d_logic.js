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

/** Thiết bị và tủ của bản nháp ở mọi tầng, kèm vị trí trong cảnh 3D. */
export function sceneMarkers(overlay) {
  const items = [...((overlay && overlay.devices) || []), ...((overlay && overlay.panels) || [])];
  const out = [];
  for (const storeyId of new Set(items.map((item) => item.storey_id))) {
    const { devices, panels } = planOverlay(storeyId, overlay);
    for (const m of [...devices, ...panels]) {
      if (![m.x, m.y, m.z].every(Number.isFinite)) continue;
      out.push({ id: m.id, kind: m.kind, name: deviceName(m.item), height: m.z, yaw: m.yaw || 0, at: ifcToThree(m) });
    }
  }
  return out;
}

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
