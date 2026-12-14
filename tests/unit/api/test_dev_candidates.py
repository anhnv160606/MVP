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
    outlet = next(s for s in tools.slots(HALL) if s.startswith("O"))
    tools.save_room(
        HALL, [{"type": "outlet", "slot": outlet}], "r1", auto_outlets=False, allow_outlets=True
    )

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
  space_id: "R1", storey_id: "S2",
  footprint: [[0, 0], [4, 0], [4, 3], [0, 3]],
  walls: [{ label: "W1", start: [0, -0.1], end: [4, -0.1], thickness_m: 0.2, external: true }],
  openings: [{ label: "D1", kind: "door", wall: "W1", span_m: [1, 1.9], min: [1, -0.2, 0], max: [1.9, 0, 2.1] }],
  kept: [{ label: "O1", wall_ref: "W1@0.30", x_m: 0.3, y_m: 0, anchor: true, tags: ["trong", "goc"] }],
  rejected: [{ wall_ref: "W1@1.20", x_m: 1.2, y_m: 0, reason: "cua_di" }],
  devices: [
    { id: "s:O1", type: "outlet", slot: "O1", x_m: 0.3, y_m: 0 },
    { id: "s:S1", type: "switch", slot: "S1", x_m: 0.8, y_m: 0 },
  ],
};
const sq = (x0, y0, x1, y1) => [{ exterior: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], holes: [] }];
const plan = { storeys: [
  { guid: "S1", name: "T1", elevation: 0, elements: [] },
  { guid: "S2", name: "T2", elevation: 3.3, bounds: [-1, -2, 9, 8], elements: [
    { guid: "R1", category: "IfcSpace", layer: "space", long_name: "Ngủ", area_m2: 12, label_point: [2, 1.5], geometry: sq(0, 0, 4, 3) },
    { guid: "R2", category: "IfcSpace", layer: "space", long_name: "WC", label_point: [6, 1.5], geometry: sq(4, 0, 8, 3) },
    { guid: "W", category: "IfcWall", layer: "wall", geometry: sq(0, -0.2, 8, 0) },
    { guid: "N", category: "IfcWindow", layer: "window", geometry: sq(5, -0.2, 6, 0) },
    { guid: "E", category: "IfcOutlet", electrical: true, point: [1, 1], geometry: [] },
    { guid: "X", category: "IfcDoor", layer: "door", geometry: [] },
  ] },
] };
const i = d.storeyIndex(plan, view.storey_id);
const arch = d.archShapes(plan.storeys[i]);
const marks = d.overlayMarks(view);
console.log(JSON.stringify({
  summary: d.summary(view),
  split: Object.fromEntries(Object.entries(d.splitDevices(view.devices)).map(([k, v]) => [k, v.map((x) => x.id)])),
  storey: [i, d.storeyIndex(plan, "nope")],
  shapes: arch.shapes.map((s) => [s.layer, s.guid]),
  path: arch.shapes[0].d,
  labels: arch.labels,
  layers: arch.layers.map((l) => [l.key, l.count]),
  marks: marks.map((m) => [m.layer, m.kind, m.label, m.x, m.y]),
  titles: marks.map((m) => m.title),
  wallLine: marks[0].line, doorBox: marks[1].box,
  room: d.viewBoxOf(view.footprint, 1),
  storeyBox: d.storeyBox(plan.storeys[i], 1),
  storeyBoxNoBounds: d.storeyBox({ elements: plan.storeys[1].elements.slice(0, 2) }, 0),
  empty: d.viewBoxOf([], 1),
}));
"""


def test_dev_candidates_js_draws_full_storey_with_overlay(tmp_path):
    """Tab dev vẽ cả mặt bằng tầng chứa phòng (dữ liệu floor-plan như viewer.html, bỏ thiết bị điện IFC
    và phần tử không có hình) và chồng lớp phủ engine theo tọa độ thế giới."""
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
    assert out["storey"] == [1, -1]
    assert out["shapes"] == [["space", "R1"], ["space", "R2"], ["wall", "W"], ["window", "N"]]
    assert out["path"] == "M0 0L4 0L4 -3L0 -3Z"  # trục y lật như viewer.html
    assert out["labels"][0] == {"x": 2, "y": 1.5, "text": "Ngủ", "area": 12}
    assert out["layers"] == [["space", 2], ["wall", 1], ["window", 1]]
    assert out["marks"] == [
        ["engine", "wall-ext", "W1", 2, -0.1],
        ["engine", "door", "D1", 1.45, -0.1],
        ["rejected", "rejected", "", 1.2, 0],
        ["kept", "kept-anchor", "O1", 0.3, 0],
        ["others", "switch", "S1", 0.8, 0],
        ["chosen", "chosen", "O1", 0.3, 0],
    ]
    assert "cua_di" in out["titles"][2] and "trong|goc" in out["titles"][3]
    assert out["wallLine"] == [[0, -0.1], [4, -0.1]] and out["doorBox"] == [1, -0.2, 1.9, 0]
    assert out["room"] == {"x": -1, "y": -4, "w": 6, "h": 5}
    assert out["storeyBox"] == {"x": -2, "y": -9, "w": 12, "h": 12}
    assert out["storeyBoxNoBounds"] == {"x": 0, "y": -3, "w": 8, "h": 3}
    assert out["empty"] is None


def test_dev_html_has_plan_stage_and_layer_toggles():
    html = (ROOT / "api" / "static" / "dev.html").read_text(encoding="utf-8")
    for element_id in (
        "c-plan",
        "c-side",
        "c-fit-room",
        "c-fit-storey",
        "c-arch-layers",
        *(f"c-layer-{k}" for k in ("engine", "rejected", "kept", "others", "chosen")),
    ):
        assert f'id="{element_id}"' in html


def test_static_assets_are_revalidated_and_hide_inactive_dev_views(tmp_path):
    """Trình duyệt luôn hỏi lại file tĩnh (sửa CSS/JS có hiệu lực khi tải lại); tab không chọn bị ẩn
    dù ``.dev-layout`` đặt ``display: grid``."""
    app = app_with(Settings(_env_file=None, workspace_dir=str(tmp_path / "ws")))
    with TestClient(app) as api:
        response = api.get("/static/dev.css")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert ".dev-view[hidden] { display: none; }" in response.text
