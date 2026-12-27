// Luồng mới của Workbench (M39, docs/agent-flow.md §8): cập nhật, đồng ý đi tiếp, danh sách thay đổi,
// hộp thoại duyệt cuối. Logic thuần nằm ở ui.js; chữ của model chỉ đưa vào bằng textContent.
import {
  CONFIRM_LABELS,
  agreeState,
  changeSetView,
  confirmCodes,
  finalizeBody,
  finalizeRows,
  finalizeState,
  updateState,
} from "./ui.js";

const SHOWN_SETS = 20;
const SHOWN_LINES = 6;

/** `getState` trả {projectId, view, stage, draft}; `goTo(stage)` chọn giai đoạn; `onChanges()` vẽ lại chat. */
export function createFlow({ $, el, api, report, notify, getState, refresh, goTo, onChanges, onAgreed, onFinalReady }) {
  let busy = false;
  let finalizing = false; // đang ghi IFC: nút còn hiện để báo tiến độ
  let changes = [];
  const opened = new Set(); // đợt đang mở hết các dòng

  async function act(button, text, action) {
    if (busy) return;
    busy = true;
    button.textContent = text;
    render();
    try {
      await action();
    } catch (error) {
      report(error);
    } finally {
      busy = false;
      await refresh().catch(report);
      render();
    }
  }

  function render() {
    const { view, stage, draft } = getState();
    const update = updateState(view);
    const updateButton = $("btn-recompute");
    updateButton.hidden = update.hidden;
    updateButton.disabled = busy || update.disabled;
    updateButton.title = update.title;
    if (!busy) updateButton.textContent = update.text;

    const final = finalizeState(view);
    const finalButton = $("btn-approve");
    finalButton.hidden = final.disabled && !finalizing;
    finalButton.disabled = busy || final.disabled;
    if (!busy) finalButton.textContent = final.resume ? "Ghi IFC tiếp" : "Duyệt cuối";
    finalButton.title = final.reason;
    onFinalReady(!finalButton.hidden);

    const agree = agreeState(view, stage, draft);
    $("agree-box").hidden = agree.hidden;
    $("btn-agree").disabled = busy || agree.disabled;
    if (!busy) $("btn-agree").textContent = agree.text;
    $("agree-hint").textContent = agree.hint;
    onChanges();
  }

  /** Các đợt thay đổi, để chat xen vào giữa tin nhắn. */
  function changeEntries() {
    return changes.map((set) => ({ at: set.created_at, node: changeNode(changeSetView(set)) }));
  }

  function changeNode(set) {
    const head = el(
      "div",
      { className: "change-head" },
      el("strong", { textContent: set.title }),
      el("span", { className: "muted", textContent: set.time }),
    );
    if (set.undo) {
      const undo = el("button", { type: "button", textContent: "Hoàn tác", disabled: busy });
      undo.setAttribute("aria-label", `Hoàn tác: ${set.title} ${set.time}`);
      undo.addEventListener("click", () => undoSet(undo, set));
      head.append(undo);
    } else if (set.undone) {
      head.append(el("span", { className: "muted", textContent: "đã hoàn tác" }));
    }
    const shown = opened.has(set.id) ? set.lines : set.lines.slice(0, SHOWN_LINES);
    const lines = el("ul", {}, ...shown.map(changeLine));
    const item = el("li", { className: `chat-change${set.undone ? " undone" : ""}` }, head);
    if (set.quote) item.append(el("p", { className: "sub change-quote", textContent: set.quote }));
    item.append(lines);
    if (set.empty) item.append(el("p", { className: "sub", textContent: set.empty }));
    if (shown.length < set.lines.length) {
      const more = el("button", {
        type: "button",
        className: "link-btn",
        textContent: `Xem thêm ${set.lines.length - shown.length} thay đổi`,
      });
      more.addEventListener("click", () => {
        opened.add(set.id);
        onChanges();
      });
      item.append(more);
    }
    return item;
  }

  function changeLine(line) {
    return el(
      "li",
      { className: line.kept ? "warn-text" : "", title: line.reason },
      el("span", { textContent: line.label }),
      el("span", { className: "muted", textContent: line.text ? ` · ${line.text}` : "" }),
    );
  }

  async function load() {
    const { projectId } = getState();
    const { items } = await api(`/projects/${projectId}/changes?limit=${SHOWN_SETS}`);
    if (getState().projectId !== projectId) return; // đã chuyển project trong lúc chờ
    changes = items;
    render();
  }

  function undoSet(button, set) {
    return act(button, "Đang hoàn tác…", async () => {
      const { projectId } = getState();
      const result = await api(`/projects/${projectId}/changes/${set.id}/undo`, { method: "POST" });
      if (result.kept.length) notify(`Đã sửa tiếp nên giữ nguyên: ${result.kept.join(", ")}`);
    });
  }

  $("btn-recompute").addEventListener("click", () => {
    const { projectId, view } = getState();
    const { target } = updateState(view);
    act($("btn-recompute"), "Đang cập nhật…", async () => {
      if (target === "devices") {
        await api(`/projects/${projectId}/stages/devices/reconcile`, { method: "POST", json: { mode: "partial" } });
        return;
      }
      const result = await api(`/projects/${projectId}/recompute`, { method: "POST" });
      if (result.status === "source_changed") {
        notify("Bản nháp vừa bị sửa trong lúc tính lại. Bấm Cập nhật lần nữa.");
      }
    });
  });

  $("btn-agree").addEventListener("click", () => {
    const { projectId, stage, draft } = getState();
    if (!draft) return;
    let agreed = false;
    act($("btn-agree"), "Đang chuyển…", async () => {
      const view = await api(`/projects/${projectId}/stages/${stage}/agree`, {
        method: "POST",
        json: { version: draft.version },
      });
      if (getState().projectId !== projectId) return;
      goTo(view.current_stage);
      agreed = true;
    }).then(() => agreed && onAgreed());
  });

  // --- Duyệt cuối ------------------------------------------------------------------------------

  const dialog = el("dialog", { className: "finalize-dialog", ariaLabel: "Duyệt cuối" });
  document.body.append(dialog);

  /** Bộ version trong hộp thoại là bộ sẽ gửi đi: có sửa sau khi mở thì server từ chối. */
  function openDialog() {
    const { projectId, view } = getState();
    const { disabled, resume } = finalizeState(view);
    if (disabled || busy) return;
    const codes = confirmCodes(view);
    const requestId = crypto.randomUUID();
    const rows = finalizeRows(view).map((r) =>
      el(
        "tr",
        {},
        ...[r.label, r.version, r.errors, r.warnings].map((text) => el("td", { textContent: String(text) })),
      ),
    );
    const boxes = codes.map((code) => el("input", { type: "checkbox", value: code }));
    const submit = el("button", {
      type: "button",
      className: "primary",
      textContent: resume ? "Ghi IFC tiếp" : "Duyệt cuối và ghi IFC",
      disabled: boxes.length > 0,
    });
    const why = el("p", { className: "sub", textContent: boxes.length ? "Đánh dấu đủ các mục trên để duyệt." : "" });
    for (const box of boxes) {
      box.addEventListener("change", () => {
        submit.disabled = !boxes.every((b) => b.checked);
        why.hidden = !submit.disabled;
      });
    }
    const close = el("button", { type: "button", textContent: "Đóng" });
    close.addEventListener("click", () => dialog.close());
    submit.addEventListener("click", () => {
      dialog.close();
      if (busy) return;
      finalizing = true;
      act($("btn-approve"), "Đang ghi IFC…", () =>
        api(`/projects/${projectId}/finalize`, { method: "POST", json: finalizeBody(view, requestId, codes) }),
      ).finally(() => {
        finalizing = false;
        render();
      });
    });
    dialog.replaceChildren(
      el("h2", { textContent: resume ? "Ghi tiếp bộ đang duyệt" : "Duyệt cuối cả bốn giai đoạn" }),
      el(
        "table",
        {},
        el("thead", {}, el("tr", {}, ...["Giai đoạn", "Bản", "Lỗi", "Cảnh báo"].map((t) => el("th", { textContent: t })))),
        el("tbody", {}, ...rows),
      ),
      ...boxes.map((box) =>
        el("label", { className: "confirm-row" }, box, el("span", { textContent: CONFIRM_LABELS[box.value] || box.value })),
      ),
      why,
      el("p", { className: "sub", textContent: "Sau khi duyệt vẫn sửa được; bộ đã duyệt và file của nó giữ nguyên." }),
      el("div", { className: "actions" }, submit, close),
    );
    dialog.showModal();
  }
  $("btn-approve").addEventListener("click", openDialog);

  return { load, render, changeEntries };
}
