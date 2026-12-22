"""M16 — trình xem 3D: logic thuần ``viewer3d_logic.js``, file thư viện đóng gói và route IFC gốc."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.errors import install_error_handlers
from api.frontend import attach_frontend, create_preview_app

ROOT = Path(__file__).resolve().parents[3]
STATIC = ROOT / "api" / "static"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const m = await import(pathToFileURL(process.argv[2]).href);
const box = { min: { y: -4.0245 }, max: { y: 4.7038 } };
const range = m.heightRange(box, -3.4545);
const storeys = [
  { guid: "T2", name: "TẦNG 2", elevation: 3.3, cut_z: 4.5 },
  { guid: "M", name: "MÓNG", elevation: -0.45, cut_z: -0.2 },
  { guid: "T1", name: null, elevation: 0, cut_z: 1.2 },
  { guid: "X", name: "CAO", elevation: 20, cut_z: 21.2 },
];
const device = (id, storey, type, z) => ({ device_id: id, device_type: type, storey_id: storey,
  position_m: { x: 1, y: 2, z }, meta: { locked_fields: [] } });
const overlay = {
  devices: [device("d1", "T1", "outlet", 0.4), { ...device("d2", "T2", "light", 6), name: "Đ-01" },
            { ...device("d3", "T1", "switch", 1), position_m: null }],
  panels: [{ panel_id: "p1", name: "TĐ-T1", storey_id: "T1", meta: { locked_fields: [] },
             location: { position_m: { x: 5, y: 6, z: 1.5 }, orientation: { yaw_deg: 90 } } }],
};
const ran = [];
const errors = [];
let release;
const gate = new Promise((resolve) => (release = resolve));
const run = m.latestOnly(async (value) => {
  ran.push(value);
  if (value === 1) await gate;
  if (value === 5) throw new Error("hỏng");
}, (error) => errors.push(error.message));
run(1); run(2); run(3); const done = run(5);
release();
await done;
await run(6);
console.log(JSON.stringify({
  three: m.ifcToThree({ x: 1, y: 2, z: 3 }),
  back: m.threeToIfc(m.ifcToThree({ x: 1, y: 2, z: 3 })),
  origin: Object.is(m.ifcToThree({ x: 0, y: 0, z: 0 }).z, 0),
  range,
  clamp: [m.clampHeight("1,234", range), m.clampHeight(99, range), m.clampHeight(-99, range),
          m.clampHeight("", range), m.clampHeight("abc", range), m.clampHeight(0, range)],
  marks: m.storeyMarks(storeys, range).map((s) => [s.guid, s.name, s.height]),
  no_marks: m.storeyMarks(undefined, range),
  markers: m.sceneMarkers(overlay).map((d) => [d.id, d.kind, d.name, d.height, d.yaw, d.at]),
  no_markers: [m.sceneMarkers(null), m.sceneMarkers({})],
  shaped: m.sceneMarkers(overlay, { shapes: { "outlet-1": {} }, items: {
    d1: { shape: "outlet-1", rotation_deg: 90, shift_m: [0.5, 0.25] },
    d2: { shape: "chua-tai", rotation_deg: 10, shift_m: [0, 0] },
  } }).map((d) => [d.id, d.shape ?? null, d.yaw, d.at, d.height]),
  nested: m.sceneMarkers(overlay, { shapes: { lon: {}, nho: {} }, items: {
    d1: { shape: "lon", rotation_deg: 0, shift_m: [0, 0], ceiling: true,
          inner: [{ shape: "nho", at_m: [1, 2, 3] }, { shape: "chua-tai", at_m: [0, 0, 0] }] },
  } }).filter((d) => d.shape).map((d) => [d.ceiling, d.inner]),
  positions: [...m.threePositions([1, 2, 3, 4, 5, 6])],
  px: [
    m.metersPerPixel({ isOrthographicCamera: true, top: 5, bottom: -5, zoom: 2 }, 99, 500),
    m.metersPerPixel({ fov: 90, zoom: 1 }, 10, 500),
  ],
  badges: [m.badgeSize(0.086, 0.04), m.badgeSize(0.086, 0.001)],
  heights: [m.formatHeight(1.2), m.formatHeight(-0.45)],
  keys: [m.cacheKey("rev a"), m.cacheKey("b")],
  ran, errors,
}));
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory) -> dict:
    if NODE is None:
        pytest.skip("cần node để kiểm logic frontend")
    runner = tmp_path_factory.mktemp("viewer3d") / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(STATIC / "viewer3d_logic.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_devices_inside_a_cabinet_and_ceiling_flag(out):
    """Vị trí trong tủ đổi sang trục three.js; hình chưa tải thì bỏ qua."""
    assert out["nested"] == [[True, [{"shape": "nho", "at": {"x": 1, "y": 3, "z": -2}}]]]


def test_coordinates_round_trip(out):
    assert out["three"] == {"x": 1, "y": 3, "z": -2}
    assert out["back"] == {"x": 1, "y": 2, "z": 3}
    assert out["origin"] is True


def test_height_range_and_clamp_use_ifc_elevation(out):
    """Bộ chuyển IFC dời model theo phương đứng; thanh trượt phải hiện cao độ IFC."""
    assert out["range"] == {"min": -0.62, "max": 8.21}
    assert out["clamp"] == [1.23, 8.21, -0.62, None, None, 0]


def test_storey_marks_sorted_with_negative_level(out):
    assert out["marks"] == [
        ["M", "MÓNG", -0.2],
        ["T1", "+0.00 m", 1.2],
        ["T2", "TẦNG 2", 4.5],
        ["X", "CAO", 8.21],
    ]
    assert out["no_marks"] == []
    assert out["heights"] == ["+1.20 m", "−0.45 m"]


def test_markers_cover_every_storey_and_skip_missing_position(out):
    assert out["markers"] == [
        ["d1", "outlet", "Ổ cắm", 0.4, 0, {"x": 1, "y": 0.4, "z": -2}],
        ["p1", "panel", "TĐ-T1", 1.5, 90, {"x": 5, "y": 1.5, "z": -6}],
        ["d2", "light", "Đ-01", 6, 0, {"x": 1, "y": 6, "z": -2}],
    ]
    assert out["no_markers"] == [[], []]


def test_markers_take_shape_and_pose_from_backend(out):
    """Hình, góc và độ dời từ ``/device-shapes``; hình chưa tải hoặc không có → ký hiệu như cũ."""
    assert out["shaped"] == [
        ["d1", "outlet-1", 90, {"x": 1.5, "y": 0.4, "z": -2.25}, 0.4],
        ["p1", None, 90, {"x": 5, "y": 1.5, "z": -6}, 1.5],
        ["d2", None, 0, {"x": 1, "y": 6, "z": -2}, 6],
    ]
    assert out["positions"] == [1, 3, -2, 4, 6, -5]


def test_small_devices_get_a_badge_of_constant_screen_size(out):
    assert out["px"] == pytest.approx([0.01, 0.04])
    assert out["badges"] == pytest.approx([7 * 0.04, 0])


def test_latest_only_drops_stale_heights_and_survives_errors(out):
    assert out["ran"] == [1, 5, 6]
    assert out["errors"] == ["hỏng"]


def test_cache_key_depends_on_model_revision(out):
    assert out["keys"][0] != out["keys"][1]
    assert out["keys"][0].endswith("/rev%20a")


@pytest.mark.parametrize(
    ("name", "mime"),
    [
        ("viewer.js", "javascript"),
        ("convert.worker.js", "javascript"),
        ("fragments.worker.js", "javascript"),
        ("web-ifc.wasm", "application/wasm"),
        ("LICENSES.txt", "text/plain"),
    ],
)
def test_vendor_files_are_served_locally(name, mime):
    response = TestClient(create_preview_app()).get(f"/static/vendor/thatopen/{name}")
    assert response.status_code == 200
    assert mime in response.headers["content-type"]
    assert response.content


def test_viewer_does_not_use_cdn_helpers():
    """Workbench không tải mã từ Internet: hai hàm này của thư viện mặc định lấy file từ unpkg."""
    source = (STATIC / "viewer3d.js").read_text(encoding="utf-8")
    assert "IfcLoader" not in source
    assert "getWorker(" not in source.replace("FragmentsManager.getWorker()", "")
    assert "https://" not in source


def test_architecture_ifc_returns_base_model_not_working_model(tmp_path):
    base, working = tmp_path / "base.ifc", tmp_path / "working.ifc"
    base.write_bytes(b"BASE")
    working.write_bytes(b"WORKING")

    def runtime_state(project_id: str) -> dict:
        if project_id != "p1":
            raise KeyError(project_id)
        return {"architecture_path": str(base), "ifc_path": str(working)}

    app = FastAPI()
    app.state.backend = SimpleNamespace(runtime_state=runtime_state)
    install_error_handlers(app)
    attach_frontend(app)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/projects/p1/architecture-ifc").content == b"BASE"
    assert client.get("/projects/unknown/architecture-ifc").status_code == 404


def test_device_shapes_route_reads_the_draft():
    def get_state(project_id: str) -> None:
        if project_id != "p1":
            raise KeyError(project_id)

    app = FastAPI()
    app.state.projects = SimpleNamespace(get_state=get_state)
    app.state.orchestrator = SimpleNamespace(device_shapes=lambda project_id: {"of": project_id})
    install_error_handlers(app)
    attach_frontend(app)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/projects/p1/device-shapes").json() == {"of": "p1"}
    assert client.get("/projects/unknown/device-shapes").status_code == 404


def test_architecture_ifc_requires_token():
    from api.app import create_app
    from config.settings import Settings
    from database.questionnaire_store import QuestionnaireStore
    from tests.support.playbook_fixture import fake_playbook_client
    from tests.support.stage_api import TESTCLIENT_HOSTS
    from workflow.runtime import PlacementBackend

    client = fake_playbook_client()
    settings = Settings(_env_file=None, api_token="secret", allowed_hosts=TESTCLIENT_HOSTS)
    app = create_app(
        settings, backend=PlacementBackend(settings, client, QuestionnaireStore(client))
    )
    assert TestClient(app).get("/projects/p1/architecture-ifc").status_code == 401
