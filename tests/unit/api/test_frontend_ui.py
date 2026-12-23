"""Logic thuần ``api/static/ui.js`` khi stage chưa có bản nháp (section null, không có item).

Hồi quy: form sửa cũ (bỏ ở M11) gọi ``editableFields(null, undefined)`` → ``entityOf`` chạy
``section.replace`` trên ``null`` và frontend báo "Cannot read properties of null (reading 'replace')".
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[3] / "api" / "static" / "ui.js"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
console.log(JSON.stringify({
  fields: ui.sectionActions(null, null, undefined),
  entity: ui.entityOf(null, undefined),
  known: ui.entityOf("devices", { device_id: "d1" }),
  unknown: ui.entityOf("widgets", { widget_id: "w1" }),
  content: ui.contentFields("devices", {
    p_w: null, host_id: "h1", rule_ids: [], device_id: "d1",
    ifc_class: "IfcLightFixture", meta: { locked_fields: [] },
  }),
  contentEmpty: ui.contentFields(null, undefined),
  message: ui.describeEvent({ type: "message", payload: { text: "Bắt đầu" } }),
}));
"""


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_ui_helpers_tolerate_missing_draft(tmp_path):
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(UI)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    out = json.loads(result.stdout)
    assert out["fields"] == {"edit": False, "remove": False}
    assert out["entity"] == {"entity_type": "", "entity_id": ""}
    assert out["known"] == {"entity_type": "device", "entity_id": "d1"}
    assert out["unknown"] == {"entity_type": "widget", "entity_id": "w1"}
    assert out["contentEmpty"] == []
    assert out["message"] == "Hệ thống: Bắt đầu"  # engine chạy, không phải Agent


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_content_fields_show_ifc_class_first_untruncated(tmp_path):
    """Cột "Nội dung" không cắt JSON: ifc_class lên đầu, bỏ meta và id thực thể."""
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(UI)], capture_output=True, text=True, timeout=60, check=True
    )
    out = json.loads(result.stdout)
    assert out["content"] == [
        ["ifc_class", "IfcLightFixture"],
        ["p_w", "null"],
        ["host_id", "h1"],
        ["rule_ids", "[]"],
    ]


@pytest.mark.parametrize("path", ["/", "/static/app.js"])
def test_pages_and_assets_are_revalidated_together(path):
    """Hồi quy F046: ``/`` thiếu ``Cache-Control`` → trình duyệt ghép HTML cũ với JS mới, ``plan.js``
    lỗi vì thiếu ``#plan-add-outlet`` và danh sách project không được tải."""
    from fastapi.testclient import TestClient

    from api.frontend import create_preview_app

    response = TestClient(create_preview_app()).get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"


DEEP_LINK = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
const pid = "0b9f8c1e-1111-4222-8333-444455556666";
console.log(JSON.stringify({
  ok: ui.deepLink(`?project=${pid}&stage=devices`),
  badStage: ui.deepLink(`?project=${pid}&stage=hack`),
  badProject: ui.deepLink("?project=../../x&stage=devices"),
  none: ui.deepLink(""),
  withVersion: ui.deepLink(`?project=${pid}&stage=devices&version=3`),
  badVersion: ui.deepLink(`?project=${pid}&stage=devices&version=0x1`),
  sameNotice: ui.linkNotice({ project: pid, stage: "devices", version: 3 }, { draft_version: 3 }),
  newerNotice: ui.linkNotice({ project: pid, stage: "devices", version: 3 }, { draft_version: 5 }),
  noVersionNotice: ui.linkNotice({ project: pid, stage: "devices", version: null }, { draft_version: 5 }),
}));
"""


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_review_url_deep_link_opens_project_and_stage(tmp_path):
    """M02: ``review_url`` = ``/?project=<uuid>&stage=<stage>``; giá trị lạ bị bỏ qua."""
    out = run_node(tmp_path, DEEP_LINK)
    pid = "0b9f8c1e-1111-4222-8333-444455556666"
    assert out["ok"] == {"project": pid, "stage": "devices", "version": None}
    assert out["badStage"] == {"project": pid, "stage": None, "version": None}
    assert out["badProject"] is None and out["none"] is None
    app = (UI.parent / "app.js").read_text(encoding="utf-8")
    assert "deepLink(location.search)" in app and "selectProject(link.project)" in app
    # M07: review_url mang version; dải trên thanh tiến trình nói bản nháp của link.
    assert out["withVersion"] == {"project": pid, "stage": "devices", "version": 3}
    assert out["badVersion"]["version"] is None
    assert out["sameNotice"] == "Mở từ chat: Thiết bị · bản nháp v3."
    assert "v3" in out["newerNotice"] and "hiện tại là v5" in out["newerNotice"]
    assert out["noVersionNotice"] is None
    assert "state.link = link" in app and "linkNotice(state.link" in app


M07_UI = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
console.log(JSON.stringify({
  sessions: ui.sessionNotices({ sessions: [
    { stage: "devices", run_id: "r1", opened_at: "2026-12-22T10:05:00" }] }),
  none: ui.sessionNotices({ sessions: [] }),
  missing: ui.sessionNotices(null),
  error: ui.describeEvent({ type: "error", payload: { code: "TOOL_FAILED", message: "hỏng",
    llm: { reason: "timeout", status: 500 } } }),
  phase: ui.describeEvent({ type: "phase", payload: { phase: "llm_call", round: 1 } }),
  changed: ui.describeEvent({ type: "state_changed", payload: {} }),
  overlay: ui.isOverlayEvent({ type: "state_changed", payload: {} }),
}));
"""


def run_node(tmp_path: Path, script: str) -> dict:
    runner = tmp_path / "runner.mjs"
    runner.write_text(script, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(UI)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_open_session_notice_and_no_old_agent_text(tmp_path):
    """M07: dải phiên đang mở; nhật ký không còn chữ của vòng lặp LLM cũ."""
    out = run_node(tmp_path, M07_UI)
    (session,) = out["sessions"]
    assert session["stage"] == "devices"
    assert session["text"].startswith("Phiên Thiết bị đang mở trong chat (từ 10:05).")
    assert "Hủy phiên" in session["text"]
    assert out["none"] == [] and out["missing"] == []
    assert out["error"] == "Lỗi: TOOL_FAILED — hỏng"  # không còn chi tiết lỗi model
    assert "model" not in out["phase"] and "vòng" not in out["phase"]
    assert out["changed"].startswith("Có thay đổi từ chat")
    assert out["overlay"] is True


def test_pages_have_no_old_agent_loop_and_wire_m07_parts():
    """M07: bỏ chữ/nút vòng lặp Agent cũ; có dải phiên + Hủy phiên, link review, hướng dẫn nối chat."""
    static = UI.parent
    html = (static / "index.html").read_text(encoding="utf-8")
    app = (static / "app.js").read_text(encoding="utf-8")
    texts = {
        name: (static / name).read_text(encoding="utf-8")
        for name in ("index.html", "app.js", "ui.js", "plan.js", "styles.css")
    }
    for name, text in texts.items():
        assert "Agent" not in text, name
        assert "feedback-form" not in text and "Yêu cầu sửa" not in text, name
        assert "llm_" not in text and "gọi model" not in text, name
    for marker in ('id="session-banner"', 'id="link-banner"', 'id="connect-help"'):
        assert marker in html, marker
    connect = html.split('id="connect-help"')[1].split("</details>")[0]
    assert "claude mcp add --transport http electrical-design http://127.0.0.1:8001/mcp" in connect
    assert "uv run electrical-mcp serve" in connect and "duyệt" in connect
    # Hủy phiên đi qua route hủy của M02 (cancel_session), không có đường thứ hai.
    sessions = app.split("function renderSessions()")[1].split("\nasync function")[0]
    assert "/stages/${session.stage}/cancel" in sessions and "Hủy phiên" in sessions
    # state_changed (tiến trình MCP lưu draft) → tải lại draft + mặt bằng, không cần F5.
    handler = app.split('event.type === "state_changed"')[1][:300]
    assert "refresh({ remote: true })" in handler and "plan.scheduleReload()" in handler


def test_css_reads_at_900_px():
    """M07: ở ≤ 1000 px thanh trên xuống dòng, cột trái hẹp lại, form sửa còn 2 cột."""
    css = (UI.parent / "styles.css").read_text(encoding="utf-8")
    block = css.split("@media (max-width: 1000px)")[1].split("\n}\n")[0]
    assert ".topbar { flex-wrap: wrap" in block
    assert "min(var(--left-w), 230px) 10px minmax(0, 1fr)" in block
    assert ".edit-form { grid-template-columns: 1fr 1fr; }" in block
    # thứ tự: đè lên quy tắc 1200 px, nhường quy tắc 800 px
    assert (
        css.index("max-width: 1200px")
        < css.index("max-width: 1000px")
        < css.index("max-width: 800px")
    )


def receive_until(ws, kind: str, timeout_s: float = 20.0) -> list[dict]:
    """Đọc sự kiện WebSocket tới khi gặp ``type == kind`` (thread riêng để không treo test)."""
    import threading

    seen: list[dict] = []
    done = threading.Event()

    def pump() -> None:
        try:
            while True:
                event = ws.receive_json()
                seen.append(event)
                if event.get("type") == kind:
                    done.set()
                    return
        except Exception:  # noqa: BLE001 — WebSocket đóng khi test kết thúc
            return

    threading.Thread(target=pump, daemon=True).start()
    assert done.wait(timeout_s), f"không nhận được {kind}: {[e.get('type') for e in seen]}"
    return seen


def test_workbench_sees_mcp_process_draft_and_cancels_open_session(tmp_path):
    """M07: MCP server là tiến trình khác (Orchestrator riêng, chung Supabase). Workbench:
    WebSocket gửi ``state_changed`` khi host mở phiên/lưu draft, ``GET /projects/{id}`` có
    ``sessions``, nút Hủy phiên (``POST .../cancel``) đóng phiên qua ``cancel_session`` của M02."""
    from fastapi.testclient import TestClient

    from api.app import create_app
    from contracts.common import Stage
    from tests.support.mcp_harness import create_project, make_backend
    from tests.unit.mcp_server.test_sessions import host_tools
    from tests.unit.workflow.test_pipeline_transitions import save_revision

    settings, _client, backend = make_backend(tmp_path, workbench_state_poll_s=0.05)
    pid = create_project(settings, backend, name="m07-cross-process")
    backend.revisions.set_stage_status(pid, Stage.QUESTIONNAIRE, "approved", expected="not_started")
    mcp = host_tools(
        backend, settings
    )  # "tiến trình" MCP: Orchestrator riêng, runner giả lưu draft
    with TestClient(create_app(settings, backend=backend)) as api:
        assert api.get(f"/projects/{pid}").json()["sessions"] == []
        with api.websocket_connect(f"/projects/{pid}/events") as ws:
            time.sleep(0.3)  # watcher đã chụp dấu ban đầu
            started = mcp.stage_start(pid, "devices")
            assert started.status == "ok", started.issues
            receive_until(ws, "state_changed")

            view = api.get(f"/projects/{pid}").json()
            (session,) = view["sessions"]
            assert session["stage"] == "devices" and session["opened_at"]
            devices = next(s for s in view["stages"] if s["stage"] == "devices")
            assert devices["status"] == "running" and devices["draft_version"] == 1

            # Host lưu thêm một draft trong phiên (chỉ draft_version đổi) → trang cũng biết.
            save_revision(backend.revisions, pid, Stage.DEVICES)
            receive_until(ws, "state_changed")
            again = api.get(f"/projects/{pid}").json()
            assert next(s for s in again["stages"] if s["stage"] == "devices")["draft_version"] == 2

            # Kỹ sư bấm Hủy phiên: phiên đóng, stage về trạng thái trước, draft giữ nguyên.
            cancelled = api.post(f"/projects/{pid}/stages/devices/cancel")
            assert cancelled.status_code == 200, cancelled.text
            assert cancelled.json()["sessions"] == []
            assert (
                next(s for s in cancelled.json()["stages"] if s["stage"] == "devices")["status"]
                == "not_started"
            )
            assert mcp.orchestrator.open_sessions(pid) == []
            assert backend.revisions.latest(pid, Stage.DEVICES)["version"] == 2
            # Không có phiên mở: Hủy phiên lần nữa không tạo trạng thái lạ.
            assert api.get(f"/projects/{pid}").json()["sessions"] == []


def test_state_poll_can_be_turned_off(tmp_path):
    """``WORKBENCH_STATE_POLL_S=0``: WebSocket không đọc lại trạng thái (chỉ sự kiện cùng tiến trình)."""
    import asyncio

    from api.websocket import _watch_state

    class Socket:
        app = type("App", (), {})()

    Socket.app.state = type("State", (), {})()
    Socket.app.state.settings = type("S", (), {"workbench_state_poll_s": 0})()
    Socket.app.state.orchestrator = None  # không được chạm tới
    assert asyncio.run(_watch_state(Socket(), "p")) is None


def test_ai_questionnaire_draft_reaches_the_open_workbench(tmp_path):
    """Lượt thử 2026-12-23: AI lưu nháp bảng hỏi qua chat mà Workbench không tự tải lại (phải F5).
    Version nháp nay nằm trong dấu thay đổi của WebSocket → ``state_changed``."""
    from fastapi.testclient import TestClient

    from api.app import create_app
    from tests.support.mcp_harness import create_project, make_backend

    settings, _client, backend = make_backend(tmp_path, workbench_state_poll_s=0.05)
    pid = create_project(settings, backend, name="draft-live")
    store = backend.questionnaires
    assert store.draft_version(pid) is None
    with TestClient(create_app(settings, backend=backend)) as api:
        with api.websocket_connect(f"/projects/{pid}/events") as ws:
            time.sleep(0.3)  # watcher đã chụp dấu ban đầu
            store.save_draft(pid, 0, 0, "rev", [])
            receive_until(ws, "state_changed")
    assert store.draft_version(pid) == 1


def test_remote_change_does_not_overwrite_a_form_being_edited():
    """Thay đổi từ chat không dựng lại form bảng hỏi kỹ sư đang sửa; nút Tạo project khóa khi tải lên."""
    app = (UI.parent / "app.js").read_text(encoding="utf-8")
    handler = app.split('event.type === "state_changed"')[1][:300]
    assert "refresh({ remote: true })" in handler
    guard = app.split("async function renderQuestionnaire")[1][:600]
    assert "remote && state.formDirty" in guard
    create = app.split('$("create-form").addEventListener("submit"')[1][:400]
    assert "button.disabled" in create
