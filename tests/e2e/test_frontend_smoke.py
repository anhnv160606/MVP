"""F031 — smoke test frontend tối giản (§16.2) phục vụ từ ``api/static/``.

1. Trang ``/`` và tài nguyên tĩnh được phục vụ (không cần token), có đủ 4 khu vực; M07: dải phiên,
   dải link review, hướng dẫn nối chat, không còn ô feedback của vòng lặp Agent cũ.
2. Chạy luồng thật qua API (IFC mẫu, fake Supabase, engine đặt thiết bị) tới draft ``devices``, sửa,
   rồi nộp lại bảng hỏi → ``devices`` stale.
3. Logic hiển thị của ``api/static/ui.js`` (chạy bằng node trên dữ liệu thật của API): nút Duyệt cuối
   tắt kèm lý do; hiển thị "cần cập nhật" và ``lock_conflict``; thay đổi + khóa.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.integration.api.test_stage_routes import (
    HALL,
    create_project,
    make_app,
    stage_of,
    submit_questionnaire,
)
from tools.phase1.placement_drafts import device_id_for

STATIC = Path(__file__).resolve().parents[2] / "api" / "static"
NODE = shutil.which("node")

RUNNER = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [uiPath, inputPath] = process.argv.slice(2);
const ui = await import(pathToFileURL(uiPath).href);
const input = JSON.parse(readFileSync(inputPath, "utf8"));
const draft = input.draft;
const invalid = {
  ...draft,
  validation: { ...draft.validation, valid: false,
    issues: [{ code: "PLACEMENT_INVALID", severity: "error", message: "x" }] },
};
const conflicted = {
  ...draft,
  validation: { ...draft.validation, valid: false, issues: [
    { code: "LOCK_CONFLICT", severity: "error", message: "khóa", entity_type: "device",
      entity_id: input.conflict_id }] },
};
const rows = (d) => {
  const changes = ui.changeStatusMap(d);
  return input.items.map((item) => ui.rowView("devices", item, changes));
};
console.log(JSON.stringify({
  finalize_ready: ui.finalizeState(input.ready),
  finalize_blocked: ui.finalizeState({ bundle: { stages: input.ready.bundle.stages.map((s) => ({ ...s, errors: 2 })),
    blockers: [{ stage: "devices", reason: "needs_update" }, { stage: "sizing", reason: "validation_invalid" }] } }),
  finalize_resume: ui.finalizeState({ ...input.ready, approval: { status: "applying" } }),
  finalize_done: ui.finalizeState({ ...input.ready, approval: { status: "applied",
    bundle: Object.fromEntries(input.ready.bundle.stages.map((s) => [s.stage, s])) } }),
  finalize_none: ui.finalizeState(null),
  finalize_body: ui.finalizeBody(input.ready, "r1", ui.confirmCodes(input.ready)),
  stale: input.stages.map((s) => ui.staleNotice(s)),
  stale_class: ui.statusClass("stale"),
  rows: rows(draft),
  conflict_rows: rows(conflicted),
  fields: ui.contentFields("devices", input.items[0]).map(([key]) => key),
  event: ui.describeEvent({ type: "tool_result", payload: { name: "t", result: { status: "ok", issues: 0 } } }),
}));
"""


def run_ui(tmp_path: Path, data: dict) -> dict:
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    source = tmp_path / "input.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(STATIC / "ui.js"), str(source)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def wait_status(api, project_id: str, stage: str, timeout_s: float = 60) -> str:
    deadline = time.monotonic() + timeout_s
    while (status := stage_of(api, project_id, stage)["status"]) == "running":
        assert time.monotonic() < deadline, "run không kết thúc"
        time.sleep(0.05)
    return status


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_frontend_smoke(tmp_path):
    application, _client, _settings = make_app(tmp_path, api_token="tok-f031")
    auth = {"Authorization": "Bearer tok-f031"}
    with TestClient(application) as api:
        # 1. Trang và tài nguyên tĩnh: công khai, đủ 4 khu vực §16.2.
        page = api.get("/")
        assert page.status_code == 200 and "text/html" in page.headers["content-type"]
        for marker in (
            'id="project-list"',
            'id="create-form"',
            'id="stage-bar"',
            'id="btn-run"',
            'id="btn-recompute"',  # M39: "Cập nhật" thay nút Đối soát từng giai đoạn
            'id="chat-answers"',  # M63: nút trả lời do model đưa ra
            'id="chat-list"',  # M46: thay đổi nằm xen trong chat
            'id="survey-card"',
            'id="chat-input"',
            'id="dev-view"',  # M60
            'id="btn-stop"',
            'id="btn-export"',
            'id="event-log"',
            'id="session-banner"',  # M07: phiên đang mở + Hủy phiên
            'id="link-banner"',  # M07: bản nháp của review_url
            'id="connect-help"',  # M07: nối Claude/ChatGPT
            'id="draft-table"',
            'id="issue-list"',
            'id="sld-canvas"',  # tab Sơ đồ SLD (M21)
            'id="draft-add"',
            'id="btn-approve"',
            'id="proposal-list"',
            'id="btn-find-proposals"',  # M43
            'id="artifact-list"',
            'id="stale-banner"',
            'id="plan"',  # mặt bằng 2D theo tầng
            'id="storey-tabs"',
            'id="edit-mode"',
            'id="info"',
        ):
            assert marker in page.text, marker
        # M07: không còn ô feedback/nút "Yêu cầu sửa" và chữ của vòng lặp Agent cũ.
        assert 'id="feedback-form"' not in page.text and "Agent" not in page.text
        for name in (
            "app.js",
            "flow.js",
            "chat.js",
            "events.js",
            "dev.js",
            "survey.js",
            "proposals.js",
            "ui.js",
            "plan.js",
            "layout.js",
            "questionnaire.js",
            "styles.css",
        ):
            asset = api.get(f"/static/{name}")
            assert asset.status_code == 200, name
        assert "javascript" in api.get("/static/ui.js").headers["content-type"]
        app_js = api.get("/static/app.js").text + api.get("/static/flow.js").text
        # app.js nối các endpoint §16.1 và dùng logic đã kiểm ở ui.js.
        for snippet in (
            "/stages/",
            "/draft`",
            "/operations`",
            "/finalize`",
            "/events",
            "finalizeState(",
        ):
            assert snippet in app_js, snippet
        plan_js = api.get("/static/plan.js").text
        for snippet in ("/floor-plan", "/draft/operations", "dragOperation(", "planOverlay("):
            assert snippet in plan_js, snippet
        assert api.get("/projects").status_code == 401  # dữ liệu vẫn cần token

        # 2. Luồng thật tới draft devices.
        api.headers.update(auth)
        project_id = create_project(api)
        # Nhãn bảng hỏi theo phòng: mỗi space_id của template có tên phòng + tầng.
        rooms = {r["space_id"]: r for r in api.get(f"/projects/{project_id}/rooms").json()}
        template = api.get(f"/projects/{project_id}/questionnaire/template").json()["data"]
        for group in template["room_groups"]:
            for space_id in group["space_ids"]:
                assert rooms[space_id]["name"] and rooms[space_id]["storey_name"]
        assert api.get("/projects/khong-co/rooms").status_code == 404
        submit_questionnaire(api, project_id)
        run = api.post(f"/projects/{project_id}/stages/devices/run", json={})
        assert run.status_code == 202, run.text
        assert wait_status(api, project_id, "devices") == "in_review"
        base = f"/projects/{project_id}/stages/devices"
        op = {
            "op": "set",
            "entity_type": "device",
            "entity_id": device_id_for(project_id, f"{HALL}:A1"),
            "path": "form",
            "value": {"mounting_height_m": 1.0},
            "reason": "Nâng ổ cắm",
        }
        edited = api.post(
            f"{base}/draft/operations", json={"expected_version": 1, "operations": [op]}
        )
        assert edited.status_code == 200, edited.text
        draft = api.get(f"{base}/draft").json()
        items = api.get(f"{base}/draft", params={"section": "devices"}).json()["items"]

        # Nộp lại bảng hỏi → devices cần cập nhật (stale_reason thật từ stage_states).
        # M07: review_url của bản nháp v2 mở trang Workbench; trạng thái project có danh sách phiên.
        assert api.get(f"/?project={project_id}&stage=devices&version=2").status_code == 200
        assert api.get(f"/projects/{project_id}").json()["sessions"] == []
        template = api.get(f"/projects/{project_id}/questionnaire/template").json()["data"]
        again = api.post(
            f"/projects/{project_id}/questionnaire/submit",
            json={
                "model_revision": template["model_revision"],
                "expected_revision": template["current_revision"],
                "answers": [
                    {"question_id": "supply.phases", "value": "1"},
                    {"question_id": "supply.earthing_system", "value": "TT"},
                ],
            },
        )
        assert again.status_code == 200, again.text
        stages = api.get(f"/projects/{project_id}").json()["stages"]
        assert stage_of(api, project_id, "devices")["status"] == "stale"

    # 3. Logic hiển thị trên dữ liệu thật.
    ready = [
        {"stage": s, "plan_id": "p", "version": n, "payload_hash": "h", "confirm": [], "errors": 0}
        for n, s in enumerate(("devices", "panels", "routing", "sizing"), start=1)
    ]
    ready[2]["confirm"] = ["RISER_UNCONFIRMED"]
    out = run_ui(
        tmp_path,
        {
            "draft": draft,
            "items": items,
            "stages": stages,
            "conflict_id": op["entity_id"],
            "ready": {"bundle": {"stages": ready, "blockers": []}},
        },
    )
    assert draft["validation"]["valid"] is True
    assert out["finalize_ready"] == {"disabled": False, "resume": False, "reason": ""}
    blocked = out["finalize_blocked"]
    assert blocked["disabled"] and "Thiết bị cần cập nhật" in blocked["reason"]
    assert "Tiết diện còn 2 lỗi" in blocked["reason"]
    assert out["finalize_resume"]["resume"] and not out["finalize_resume"]["disabled"]
    assert out["finalize_done"]["disabled"] and out["finalize_none"]["disabled"]
    assert out["finalize_body"]["acknowledged"] == ["RISER_UNCONFIRMED"]
    assert out["finalize_body"]["bundle"]["sizing"] == {
        "plan_id": "p",
        "version": 4,
        "payload_hash": "h",
    }
    notices = [n for n in out["stale"] if n]
    assert len(notices) == 1 and "cần cập nhật" in notices[0] and "Bảng hỏi" in notices[0]
    assert out["stale_class"] == "status-stale"
    by_id = {r["entity_id"]: r for r in out["rows"]}
    edited_row = by_id[op["entity_id"]]
    assert edited_row["status"] == "affected"  # diff v1→v2 của kỹ sư
    assert edited_row["locked"] and edited_row["lockedFields"] == ["position_m"]
    conflict = {r["entity_id"]: r for r in out["conflict_rows"]}
    assert conflict[op["entity_id"]]["status"] == "lock_conflict"
    assert "position_m" in out["fields"] and "meta" not in out["fields"]
    assert out["event"] == "← t: ok (0 issue)"
