// Tab Dev (M60): đọc prompt và tool mà trợ lý nhận ở từng giai đoạn. Chỉ xem; chữ đưa vào bằng textContent.
import { STAGE_LABELS, devGroups } from "./ui.js";

export function createDev({ $, el, api, getState, report }) {
  let view = null;
  let loads = 0;

  async function load(stage) {
    const turn = (loads += 1);
    $("dev-total").textContent = "Đang tải…";
    try {
      const found = await api(`/dev/prompt?stage=${encodeURIComponent(stage)}`);
      if (turn !== loads) return;
      view = found;
      const options = view.stages.map((s) => el("option", { value: s, textContent: STAGE_LABELS[s] || s }));
      $("dev-stage").replaceChildren(...options);
      $("dev-stage").value = view.stage;
      render();
    } catch (error) {
      if (turn === loads) $("dev-total").textContent = "";
      throw error;
    }
  }

  function item(found, open) {
    const box = el("details", { className: "dev-item", open },
      el("summary", {}, el("strong", { textContent: found.title }), el("span", { className: "muted", textContent: found.size })),
      el("pre", { textContent: found.text }));
    if (found.params) box.append(el("pre", { className: "dev-params", textContent: found.params }));
    return box;
  }

  function render() {
    if (!view) return;
    const query = $("dev-search").value;
    const searching = Boolean(query.trim());
    $("dev-total").textContent = `Phần cố định của mỗi lần gọi: ~${view.tokens_each_call.toLocaleString("en-US")} token`;
    const groups = devGroups(view, query).map((group, n) =>
      el("details", { className: "dev-group", open: searching ? group.items.length > 0 : n === 0 },
        el("summary", {}, el("strong", { textContent: group.title }), el("span", { className: "muted", textContent: group.note })),
        ...group.items.map((found) => item(found, searching))));
    $("dev-list").replaceChildren(...groups);
  }

  $("dev-stage").addEventListener("change", () => load($("dev-stage").value).catch(report));
  $("dev-search").addEventListener("input", render);

  return {
    /** Lần đầu mở tab: theo giai đoạn đang xem. */
    show() {
      const { stage } = getState();
      return view ? Promise.resolve() : load(stage === "export" ? "sizing" : stage);
    },
  };
}
