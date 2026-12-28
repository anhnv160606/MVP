// Thẻ đề xuất (M43, docs/agent-flow.md §5.4, §8): số trước/sau, ba nút của kỹ sư, vị trí cũ/mới trên mặt bằng.
// Logic thuần nằm ở ui.js; chữ của model chỉ đưa vào bằng textContent.
import { decisionNotice, proposalGate, proposalView } from "./ui.js";

/** `plan`: setProposals, focusProposal, pickPoint. `showPlan()` mở tab Mặt bằng. */
export function createProposals({ $, el, api, getState, refresh, plan, showPlan }) {
  let items = [];
  let busy = "";
  let selected = null;

  const base = () => `/projects/${getState().projectId}/proposals`;

  function say(text, tone = "") {
    const status = $("proposal-status");
    status.textContent = text;
    status.className = `sub ${tone === "warn" ? "warn-text" : tone === "ok" ? "ok-text" : ""}`;
    status.hidden = !text;
  }

  async function act(text, action) {
    if (busy) return;
    busy = text;
    say(text);
    render();
    try {
      const notice = await action();
      if (notice) say(notice.text, notice.tone);
    } catch (error) {
      say(error.message, "warn");
    } finally {
      busy = "";
      await refresh().catch((error) => say(error.message, "warn"));
      render();
    }
  }

  function render() {
    const gate = proposalGate(getState().view);
    const find = $("btn-find-proposals");
    find.disabled = Boolean(busy || gate);
    find.title = gate || "Tìm tuyến đi vòng, sụt áp gần giới hạn, mạch quá tải, tủ xa tải và tính thử cách sửa";
    $("proposal-empty").hidden = items.length > 0 || Boolean(busy);
    $("proposal-empty").textContent = gate || "Không có đề xuất nào đang chờ.";
    const see = $("btn-see-proposals");
    see.hidden = items.length === 0;
    see.textContent = `Xem ${items.length} đề xuất đang chờ ↓`;
    $("proposal-list").replaceChildren(...items.map((item, i) => card(proposalView(item, i), gate)));
  }

  function card(view, gate) {
    const button = (text, onClick, { primary = false, blocked = "" } = {}) => {
      const node = el("button", { type: "button", textContent: text, disabled: Boolean(busy || blocked), title: blocked });
      if (primary) node.className = "primary";
      node.setAttribute("aria-label", `${text}: đề xuất ${view.number}`);
      node.addEventListener("click", onClick);
      return node;
    };
    const actions = el("div", { className: "actions" });
    actions.append(
      button("Đồng ý", () => decide(view.id, "accept", "Đang áp dụng và tính lại…"), { primary: true, blocked: gate }),
      button("Giữ nguyên", () => decide(view.id, "keep", "Đang lưu…")),
    );
    if (view.pick) actions.append(button("Chọn vị trí khác", () => pick(view), { blocked: gate }));
    const node = el(
      "li",
      { className: `proposal${view.id === selected ? " on" : ""}` },
      el(
        "div",
        { className: "change-head" },
        el("span", { className: "badge", textContent: String(view.number) }),
        el("strong", { textContent: view.summary }),
      ),
      el("p", { className: view.severity === "error" ? "error-text" : "warn-text", textContent: view.problem }),
    );
    if (view.explanation) node.append(el("p", { className: "proposal-why", textContent: view.explanation }));
    if (view.metrics.length) {
      const cells = view.metrics.map((m) =>
        el(
          "tr",
          {},
          el("th", { scope: "row", textContent: m.label }),
          el("td", { textContent: m.before }),
          el("td", { className: m.trend, textContent: m.after }),
        ),
      );
      node.append(
        el(
          "table",
          { className: "proposal-numbers" },
          el("thead", {}, el("tr", {}, ...["", "Hiện tại", "Sau khi đổi"].map((t) => el("th", { textContent: t })))),
          el("tbody", {}, ...cells),
        ),
      );
    }
    if (view.resolved) node.append(el("p", { className: "sub ok-text", textContent: `Hết ${view.resolved} lỗi hoặc cảnh báo` }));
    for (const text of view.warnings) node.append(el("p", { className: "sub warn-text", textContent: `Cảnh báo mới: ${text}` }));
    if (view.others) node.append(el("p", { className: "sub", textContent: view.others }));
    if (view.move) {
      const locate = el("button", { type: "button", className: "link-btn", textContent: "Xem vị trí cũ và mới trên mặt bằng" });
      locate.addEventListener("click", () => locateOnPlan(view.id));
      node.append(locate);
    }
    node.append(actions);
    return node;
  }

  function locateOnPlan(id) {
    selected = id;
    showPlan();
    plan.focusProposal(id);
    render();
  }

  function decide(id, action, text, json) {
    return act(text, async () => {
      const options = json ? { method: "POST", json } : { method: "POST" };
      const decision = await api(`${base()}/${id}/${action}`, options);
      if (decision.result === "changed") selected = decision.proposal.proposal_id;
      return decisionNotice(action, decision);
    });
  }

  function pick(view) {
    locateOnPlan(view.id);
    say("Bấm sát tường, trong phòng của thiết bị, trên mặt bằng. Esc để thôi.");
    plan.pickPoint({
      onPick: (point) =>
        decide(view.id, "alternative", "Đang tính thử vị trí bạn chọn…", { x_m: point.x, y_m: point.y }),
      onCancel: () => say(""),
    });
  }

  $("btn-see-proposals").addEventListener("click", () => $("btn-find-proposals").scrollIntoView({ block: "start" }));

  $("btn-find-proposals").addEventListener("click", () =>
    act("Đang tìm và tính thử… có thể mất khoảng một phút.", async () => {
      const found = await api(`${base()}/find`, { method: "POST" });
      return found.items.length
        ? { tone: "ok", text: `Tìm thấy ${found.items.length} đề xuất mới.` }
        : { tone: "ok", text: "Không có gì mới đáng đề xuất." };
    }),
  );

  async function load() {
    const { projectId } = getState();
    const found = await api(`/projects/${projectId}/proposals`);
    if (getState().projectId !== projectId) return; // đã chuyển project trong lúc chờ
    items = found.items;
    if (!items.some((p) => p.proposal_id === selected)) selected = null;
    plan.setProposals(items);
    render();
  }

  /** Đổi project: thông báo cũ không còn đúng. */
  function reset() {
    items = [];
    selected = null;
    if (!busy) say("");
    plan.setProposals([]);
  }

  return { load, render, reset };
}
