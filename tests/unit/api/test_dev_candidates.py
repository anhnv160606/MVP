"""F044 — chế độ dev xem ứng viên ổ cắm (§10.9): ``/dev/devices/*`` chỉ có khi DEV_TOOLS_ENABLED,
dữ liệu đúng engine của brief, ổ cắm LLM đặt theo slot được đánh dấu; logic vẽ ``dev_candidates.js``."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.dev_candidates import DevCandidates
from agent.runtime import PlacementBackend
from api.app import create_app
from api.routes.dev_devices import create_dev_devices_router
from config.settings import Settings
from database.questionnaire_store import QuestionnaireStore
from tests.support.playbook_fixture import fake_playbook_client
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tools.phase1.room_tools import RoomTools

ROOT = Path(__file__).resolve().parents[3]
NODE = shutil.which("node")


def app_with(settings: Settings) -> FastAPI:
    client = fake_playbook_client()
    return create_app(
        settings, backend=PlacementBackend(settings, client, QuestionnaireStore(client))
    )


def test_router_only_mounted_when_dev_tools_enabled(tmp_path):
    off = Settings(_env_file=None, workspace_dir=str(tmp_path / "a"))
    on = Settings(_env_file=None, workspace_dir=str(tmp_path / "b"), dev_tools_enabled=True)
    assert off.dev_tools_enabled is False
    assert "/dev/devices/candidates" not in app_with(off).openapi()["paths"]
    assert {"/dev/devices/candidates", "/dev/devices/rooms"} <= set(app_with(on).openapi()["paths"])


class FakeBackend:
    """Đủ cho DevCandidates: draft mới nhất + service ghim."""

    def __init__(self, service):
        self._service = service
        self.revisions = service.revisions

    def state_for_revision(self, project_id, revision):
        return {"project_id": project_id, "playbook_revision": "x"}

    def service(self, state):
        return self._service


def test_candidates_view_marks_llm_chosen_slots(reader):  # noqa: F811
    service = make_service(reader)
    tools = RoomTools(service)
    outlet = next(s for s in tools.brief(HALL).slots if s.startswith("O"))
    tools.placement_upsert_room(HALL, [{"type": "outlet", "slot": outlet}], "r1")

    app = FastAPI()
    app.state.dev_candidates = DevCandidates(FakeBackend(service))
    app.include_router(create_dev_devices_router())
    api = TestClient(app)
    project = service.project_id
    view = api.get(
        "/dev/devices/candidates", params={"project_id": project, "space_id": HALL}
    ).json()
    assert [c["label"] for c in view["kept"]] == [
        c.label for c in tools.outlet_candidates(HALL).kept
    ]
    assert all(r["reason"] for r in view["rejected"])
    assert [d["slot"] for d in view["devices"] if d["type"] == "outlet"] == [outlet]
    assert view["draft"]["version"] == 1 and view["walls"] and view["footprint"]
    rooms = api.get("/dev/devices/rooms", params={"project_id": project}).json()["items"]
    assert HALL in {r["space_id"] for r in rooms}
    missing = api.get("/dev/devices/candidates", params={"project_id": project, "space_id": "x"})
    assert missing.status_code == 404


RUNNER = """
import { pathToFileURL } from "node:url";
const d = await import(pathToFileURL(process.argv[2]).href);
const view = {
  footprint: [[0, 0], [4, 0], [4, 3], [0, 3]],
  walls: [{ label: "W1", start: [0, -0.1], end: [4, -0.1], thickness_m: 0.2, external: false }],
  openings: [{ label: "D1", kind: "door", wall: "W1", span_m: [1, 1.9], min: [1, -0.2, 0], max: [1.9, 0, 2.1] }],
  kept: [{ label: "O1", wall_ref: "W1@0.30", x_m: 0.3, y_m: 0, tags: ["trong", "goc"] }],
  rejected: [{ wall_ref: "W1@1.20", x_m: 1.2, y_m: 0, reason: "cua_di" }],
  devices: [
    { id: "s:O1", type: "outlet", slot: "O1", x_m: 0.3, y_m: 0 },
    { id: "s:S1", type: "switch", slot: "S1", x_m: 0.8, y_m: 0 },
  ],
};
const full = d.candidateSvg(view);
const noRejected = d.candidateSvg(view, { rejected: false });
console.log(JSON.stringify({
  summary: d.summary(view),
  split: Object.fromEntries(Object.entries(d.splitDevices(view.devices)).map(([k, v]) => [k, v.map((x) => x.id)])),
  counts: ["kept", "rejected", "chosen", "other"].map((c) => full.split(`class="${c}"`).length - 1),
  hidden: noRejected.includes('class="rejected"'),
  tag: full.includes("trong|goc"),
}));
"""


def test_dev_candidates_js_draws_layers(tmp_path):
    if NODE is None:
        pytest.skip("cần node để chạy logic api/static/dev_candidates.js")
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(runner), str(ROOT / "api" / "static" / "dev_candidates.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out = json.loads(done.stdout)
    assert out["summary"] == {"kept": 1, "rejected": 1, "chosen": 1, "reasons": {"cua_di": 1}}
    assert out["split"] == {"chosen": ["s:O1"], "others": ["s:S1"]}
    assert out["counts"] == [1, 1, 1, 1]
    assert out["hidden"] is False and out["tag"] is True


def test_static_assets_are_revalidated_and_hide_inactive_dev_views(tmp_path):
    """Trình duyệt luôn hỏi lại file tĩnh (sửa CSS/JS có hiệu lực khi tải lại); tab không chọn bị ẩn
    dù ``.dev-layout`` đặt ``display: grid``."""
    app = app_with(Settings(_env_file=None, workspace_dir=str(tmp_path / "ws")))
    with TestClient(app) as api:
        response = api.get("/static/dev.css")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert ".dev-view[hidden] { display: none; }" in response.text
