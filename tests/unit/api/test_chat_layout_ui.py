"""M61 — khung chat phóng to/thu gọn, bỏ "Cách dùng mặt bằng", nút Duyệt cuối ở cột trái (``api/static/``)."""

from __future__ import annotations

import re

from tests.unit.api.test_flow_ui import STATIC


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def tag(page: str, element_id: str) -> str:
    found = re.search(rf'<[a-z]+ id="{element_id}"[^>]*>', page)
    assert found, element_id
    return found.group()


def test_final_approval_sits_next_to_export_and_starts_hidden():
    page = read("index.html")
    assert "approve-reason" not in page + read("flow.js") + read("styles.css")
    assert page.count('id="btn-approve"') == 1
    bar = page.split('class="flowbar"')[1].split("</nav>")[0]
    assert 'id="stage-bar"' in bar and 'id="btn-recompute"' in bar and "btn-approve" not in bar
    actions = page.split('id="btn-export"')[1].split("</div>")[0]
    assert 'id="btn-approve"' in actions and "hidden" in tag(page, "btn-approve")
    assert "btn-approve" not in page.split('id="chat"')[1]


def test_final_button_follows_finalize_state_and_stays_while_writing():
    flow = read("flow.js")
    assert "finalButton.hidden = final.disabled && !finalizing;" in flow
    assert "onFinalReady(!finalButton.hidden)" in flow
    # hộp thoại vẫn tự kiểm điều kiện, không dựa vào việc nút bị ẩn
    assert "if (disabled || busy) return;" in flow.split("function openDialog()")[1]


def test_plan_help_is_gone_and_inspector_hides_when_empty():
    page, plan = read("index.html"), read("plan.js")
    for text in (page, plan, read("styles.css")):
        assert "Cách dùng mặt bằng" not in text and "plan-help" not in text
    assert "hidden" in tag(page, "inspector") and 'id="info"' in page
    assert "showInspector(info.childElementCount > 0)" in plan
    # form tự vẽ vào #info: phải hiện khung trước khi mở
    assert plan.index("showInspector(true);") < plan.index("pending.form = openEntityForm(")


def test_chat_buttons_tell_their_state_and_reopen_stays_outside_the_chat():
    page, layout = read("index.html"), read("layout.js")
    grow, fold, reopen = (tag(page, f"btn-chat-{name}") for name in ("max", "collapse", "open"))
    assert 'aria-pressed="false"' in grow and 'aria-expanded="true"' in fold
    assert 'aria-expanded="false"' in reopen and "hidden" in reopen
    for button in (grow, fold):
        assert "title=" in button and "aria-label=" in button
    assert page.index('id="btn-chat-open"') < page.index('id="chat"')
    for attribute in ("aria-pressed", "aria-expanded"):
        assert f'setAttribute("{attribute}"' in layout
    assert "requestFullscreen" not in layout


def test_escape_leaves_dialogs_and_vietnamese_typing_alone():
    handler = read("layout.js").split('"keydown",')[1].split("{ capture: true }")[0]
    assert "isComposing" in handler and "dialog[open]" in handler and "!max" in handler
    assert "stopImmediatePropagation" in handler  # một lần Esc chỉ làm một việc


def test_actions_that_need_the_plan_leave_the_large_chat():
    app = read("app.js")
    shown = app.split("showPlan: () => {")[1].split("},")[0]
    assert shown.index("layout.leaveMax()") < shown.index('showView("plan-view")')
