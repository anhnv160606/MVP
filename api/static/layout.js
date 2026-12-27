// Bố cục 3 cột: kéo thanh chia để đổi độ rộng hai cột bên, thu gọn/mở, phóng to khung chat (M61).
// Độ rộng và trạng thái thu gọn lưu trong localStorage (chỉ là tùy chọn hiển thị, không phải dữ liệu dự án);
// phóng to thì không nhớ. Phóng to và thu gọn chỉ đổi class: không phần tử nào của chat bị vẽ lại.
import { CHAT_LIMITS, SIDEBAR_LIMITS, dragSidebarWidth, fitLayout, parseLayoutState } from "./ui.js";

const KEY = "mvp.layout.v1";
const STEP = 24; // px mỗi lần nhấn phím mũi tên
const LIMITS = { left: SIDEBAR_LIMITS, right: CHAT_LIMITS };

export function initLayout(root = document.querySelector(".layout")) {
  if (!root) return null;
  const $ = (id) => document.getElementById(id);
  let state = parseLayoutState(readStore());
  let max = false; // chat đang phóng to
  let info = false; // khung thông tin phần tử đang có nội dung
  let finalReady = false; // nút Duyệt cuối ở cột trái đang hiện
  let mark = null; // chỗ đang đọc trong chat, giữ lại khi chat bị ẩn
  let pageY = 0;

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

  // --- Giữ chỗ đang đọc: đổi độ rộng làm chữ xuống dòng khác đi nên không giữ được theo px ------------
  const blocks = () => [...$("chat-list").children, ...[...$("chat-scroll").children].filter((n) => n.id !== "chat-list")];
  function markScroll() {
    const view = $("chat-scroll").getBoundingClientRect();
    if (!view.height || !$("chat-list").children.length) return null;
    const end = view.bottom - $("chat-live").getBoundingClientRect().bottom;
    if (Math.abs(end) < 120) return { end }; // đang ở cuối hội thoại
    const list = $("chat-list").children.length;
    const index = blocks().findIndex((n) => {
      const box = n.getBoundingClientRect();
      return box.height > 0 && box.bottom > view.top;
    });
    if (index < 0) return null;
    const box = blocks()[index].getBoundingClientRect();
    return { index, tail: index >= list ? index - list : null, ratio: (view.top - box.top) / box.height };
  }
  function restoreScroll(at) {
    const view = $("chat-scroll").getBoundingClientRect();
    if (!at || !view.height) return;
    if (at.end !== undefined) {
      $("chat-scroll").scrollTop += $("chat-live").getBoundingClientRect().bottom + at.end - view.bottom;
      return;
    }
    const node = blocks()[at.tail === null ? at.index : $("chat-list").children.length + at.tail];
    if (!node) return;
    const box = node.getBoundingClientRect();
    $("chat-scroll").scrollTop += box.top + at.ratio * box.height - view.top;
  }

  function apply() {
    const opening = root.classList.contains("right-collapsed") && !state.rightCollapsed;
    const at = markScroll() || mark || (opening ? { end: 24 } : null); // tải trang lúc chat ẩn: mở ra ở cuối hội thoại
    const shown = fitLayout(state, window.innerWidth, info);
    // Biến inline thắng class CSS → đặt 0 trực tiếp khi thu gọn (độ rộng cũ vẫn giữ trong state).
    root.style.setProperty("--left-w", shown.left + "px");
    root.style.setProperty("--right-w", shown.right + "px");
    root.classList.toggle("left-collapsed", state.leftCollapsed);
    root.classList.toggle("right-collapsed", state.rightCollapsed);
    root.classList.toggle("info-only", shown.infoOnly);
    root.classList.toggle("chat-max", max);
    for (const btn of root.querySelectorAll(".collapse-btn")) {
      const side = btn.dataset.side;
      const collapsed = state[side + "Collapsed"];
      // Mũi tên chỉ hướng cột sẽ đi: thu gọn trái = ‹, mở trái = ›.
      btn.textContent = (side === "left") === collapsed ? "›" : "‹";
      const call = side === "left" && collapsed && finalReady;
      btn.classList.toggle("call", call);
      btn.title = call ? "Mở cột để Duyệt cuối" : collapsed ? "Mở cột" : "Thu gọn cột";
      btn.setAttribute("aria-label", call ? btn.title : `Thu gọn/mở cột ${side === "left" ? "trái" : "phải"}`);
      btn.setAttribute("aria-expanded", String(!collapsed));
    }
    $("btn-chat-max").setAttribute("aria-pressed", String(max));
    $("btn-chat-max").textContent = max ? "⤡" : "⤢";
    $("btn-chat-max").title = max ? "Trở lại cỡ cũ (Esc)" : "Phóng to khung chat";
    $("btn-chat-collapse").setAttribute("aria-expanded", String(!state.rightCollapsed));
    $("btn-chat-open").hidden = !state.rightCollapsed;
    $("btn-chat-open").setAttribute("aria-expanded", String(!state.rightCollapsed));
    restoreScroll(at);
    mark = state.rightCollapsed ? at : null;
  }
  function toggle(side) {
    state = { ...state, [side + "Collapsed"]: !state[side + "Collapsed"] };
    apply();
    save();
  }
  function setMax(on) {
    if (max === on) return;
    if (on) pageY = window.scrollY; // màn hẹp: trang đang cuộn, phóng to thì hết cuộn
    max = on;
    apply();
    if (!on) window.scrollTo(0, pageY);
  }

  $("btn-chat-max").addEventListener("click", () => setMax(!max));
  $("btn-chat-collapse").addEventListener("click", () => {
    setMax(false);
    toggle("right");
    $("btn-chat-open").focus();
  });
  $("btn-chat-open").addEventListener("click", () => {
    toggle("right");
    $("chat").scrollIntoView({ block: "nearest" });
    ($("chat-input").disabled ? $("btn-chat-collapse") : $("chat-input")).focus();
  });
  // Chat phóng to là lớp trên cùng nên nhận Esc trước mặt bằng; hộp thoại và bộ gõ tiếng Việt thì được nhường.
  window.addEventListener(
    "keydown",
    (e) => {
      if (e.key !== "Escape" || !max || e.isComposing || document.querySelector("dialog[open]")) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      setMax(false);
    },
    { capture: true },
  );
  window.addEventListener("resize", apply);

  for (const bar of root.querySelectorAll(".splitter")) {
    const side = bar.dataset.side;
    bar.querySelector(".collapse-btn").addEventListener("click", (e) => {
      e.stopPropagation();
      toggle(side);
    });
    /** Kéo từ độ rộng đang hiện; lưu đúng độ rộng nhìn thấy, không lưu phần bị mặt bằng chặn lại. */
    const resize = (start, dx, limits) => {
      const next = dragSidebarWidth(side, start, dx, window.innerWidth, limits);
      if (next.collapsed) state = { ...state, [side + "Collapsed"]: true };
      else {
        state = { ...state, [side]: next.width, [side + "Collapsed"]: false };
        state[side] = fitLayout(state, window.innerWidth)[side];
      }
      apply();
    };
    bar.addEventListener("dblclick", () => toggle(side));
    bar.addEventListener("keydown", (e) => {
      if (e.target !== bar) return; // Enter trên nút thu gọn đã là một lần bấm
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggle(side);
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        const dx = e.key === "ArrowLeft" ? -STEP : STEP;
        const base = state[side + "Collapsed"] ? LIMITS[side].min : fitLayout(state, window.innerWidth)[side];
        resize(base, dx, { ...LIMITS[side], collapse: 0 });
        save();
      }
    });
    bar.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.target.closest(".collapse-btn")) return;
      e.preventDefault();
      const startX = e.clientX;
      const wasCollapsed = state[side + "Collapsed"];
      const start = fitLayout(state, window.innerWidth, info)[side];
      bar.setPointerCapture(e.pointerId);
      root.classList.add("resizing");
      const move = (ev) => {
        const dx = ev.clientX - startX;
        if (wasCollapsed && Math.abs(dx) < 4) return;
        resize(start, dx);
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
  return {
    toggle,
    state: () => ({ ...state }),
    /** Việc sắp làm cần nhìn mặt bằng. */
    leaveMax: () => setMax(false),
    setInfo(on) {
      if (info === on) return;
      info = on;
      apply();
    },
    setFinalReady(on) {
      if (finalReady === on) return;
      finalReady = on;
      apply();
    },
  };
}
