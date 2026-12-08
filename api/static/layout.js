// Bố cục 3 cột: kéo thanh chia để đổi độ rộng hai cột bên, thu gọn/mở để mặt bằng ở giữa to hơn.
// Trạng thái lưu trong localStorage (chỉ là tùy chọn hiển thị, không phải dữ liệu dự án).
import { SIDEBAR_LIMITS, dragSidebarWidth, parseLayoutState } from "./ui.js";

const KEY = "mvp.layout.v1";
const STEP = 24; // px mỗi lần nhấn phím mũi tên

export function initLayout(root = document.querySelector(".layout")) {
  if (!root) return null;
  let state = parseLayoutState(readStore());

  function readStore() {
    try {
      return localStorage.getItem(KEY);
    } catch {
      return null;
    }
  }
  function save() {
    try {
      localStorage.setItem(KEY, JSON.stringify(state));
    } catch {
      /* chế độ riêng tư: bỏ qua */
    }
  }
  function apply() {
    // Biến inline thắng class CSS → đặt 0 trực tiếp khi thu gọn (độ rộng cũ vẫn giữ trong state).
    root.style.setProperty("--left-w", state.leftCollapsed ? "0px" : state.left + "px");
    root.style.setProperty("--right-w", state.rightCollapsed ? "0px" : state.right + "px");
    root.classList.toggle("left-collapsed", state.leftCollapsed);
    root.classList.toggle("right-collapsed", state.rightCollapsed);
    for (const btn of root.querySelectorAll(".collapse-btn")) {
      const side = btn.dataset.side;
      const collapsed = state[side + "Collapsed"];
      // Mũi tên chỉ hướng cột sẽ đi: thu gọn trái = ‹, mở trái = ›.
      btn.textContent = (side === "left") === collapsed ? "›" : "‹";
      btn.title = collapsed ? "Mở cột" : "Thu gọn cột";
      btn.setAttribute("aria-expanded", String(!collapsed));
    }
  }
  function toggle(side) {
    state = { ...state, [side + "Collapsed"]: !state[side + "Collapsed"] };
    apply();
    save();
  }

  for (const bar of root.querySelectorAll(".splitter")) {
    const side = bar.dataset.side;
    bar.querySelector(".collapse-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      toggle(side);
    });
    bar.addEventListener("dblclick", () => toggle(side));
    bar.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggle(side);
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        const dx = e.key === "ArrowLeft" ? -STEP : STEP;
        const base = state[side + "Collapsed"] ? SIDEBAR_LIMITS.min : state[side];
        const next = dragSidebarWidth(side, base, dx, window.innerWidth, { ...SIDEBAR_LIMITS, collapse: 0 });
        state = { ...state, [side]: next.width, [side + "Collapsed"]: false };
        apply();
        save();
      }
    });
    bar.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.target.closest(".collapse-btn")) return;
      e.preventDefault();
      const startX = e.clientX;
      const wasCollapsed = state[side + "Collapsed"];
      const start = wasCollapsed ? 0 : state[side];
      bar.setPointerCapture(e.pointerId);
      root.classList.add("resizing");
      const move = (ev) => {
        const dx = ev.clientX - startX;
        if (wasCollapsed && Math.abs(dx) < 4) return;
        const next = dragSidebarWidth(side, start, dx, window.innerWidth);
        state = next.collapsed
          ? { ...state, [side + "Collapsed"]: true }
          : { ...state, [side]: next.width, [side + "Collapsed"]: false };
        apply();
      };
      const up = () => {
        bar.removeEventListener("pointermove", move);
        bar.removeEventListener("pointerup", up);
        bar.removeEventListener("pointercancel", up);
        root.classList.remove("resizing");
        save();
      };
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", up);
      bar.addEventListener("pointercancel", up);
    });
  }
  apply();
  return { toggle, state: () => ({ ...state }) };
}
