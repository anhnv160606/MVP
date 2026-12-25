"""M29 — logic thuần của màn hình DXF (``api/static/dxf.js``) và chỗ nối vào trang."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import get_args

import pytest

from contracts.building_draft import LayerRole

STATIC = Path(__file__).resolve().parents[3] / "api" / "static"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const m = await import(pathToFileURL(process.argv[2]).href);
const values = [
  { key: "s1.height", storey_key: "s1", label: "Chiều cao tầng", value_m: 3.3, source: "assumed" },
  { key: "s1.slab", storey_key: "s1", label: "Dày sàn", value_m: 0.12, source: "drawing" },
  { key: "s1-r1.ceiling", storey_key: "s1", label: "Trần", value_m: null, source: null },
];
const analysis = { values, draft: { issues: [] } };
const blocked = { values, draft: { issues: [{ severity: "error" }, { severity: "warning" }] } };
let n = 0;
const id = m.requestTracker(() => `id${++n}`);
console.log(JSON.stringify({
  roles: Object.keys(m.ROLE_LABELS),
  fresh: m.valueRows(values, {}),
  kept: m.valueRows(values, { "s1.height": 3300 }),
  typed: m.valueRows(values, { "s1.height": 3600, "s1.slab": 150 }),
  sent: m.confirmationOf({ roles: { X: "wall" }, edits: { "s1.height": 3600 }, names: { a: " BẾP ", b: " " } }),
  gates: [
    m.createState({ analysis: null, edits: {}, name: "a" }),
    m.createState({ analysis: blocked, edits: { "s1.height": 3300 }, name: "a" }),
    m.createState({ analysis, edits: {}, name: "a" }),
    m.createState({ analysis, edits: { "s1.height": 3300 }, name: " " }),
    m.createState({ analysis, edits: { "s1.height": 3300 }, name: "a", busy: true }),
    m.createState({ analysis, edits: { "s1.height": 3300 }, name: "a" }),
  ],
  ids: [id("a"), id("a"), id("b"), id("b")],
  box: m.planBox({ walls: [{ start: [0, 0], end: [4, 3] }], rooms: [], slabs: [] }),
  corners: m.wallCorners({ start: [0, 0], end: [4, 0], thickness_m: 0.2 }),
}));
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    if NODE is None:
        pytest.skip("không có node")
    runner = tmp_path_factory.mktemp("js") / "run.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    done = subprocess.run(
        [NODE, str(runner), str(STATIC / "dxf.js")],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_every_layer_role_has_a_label(result):
    assert set(result["roles"]) == set(get_args(LayerRole))


def test_assumed_values_wait_for_confirmation(result):
    height, slab, ceiling = result["fresh"]
    assert not ceiling["waiting"] and ceiling["mm"] is None
    assert height["waiting"] and height["shown"] == "assumed" and height["mm"] == 3300
    assert not slab["waiting"]
    assert not result["kept"][0]["waiting"] and result["kept"][0]["shown"] == "assumed"
    assert [r["shown"] for r in result["typed"]] == ["engineer", "engineer", None]
    assert result["sent"] == {
        "layer_roles": {"X": "wall"},
        "values": {"s1.height": 3.6},
        "room_names": {"a": "BẾP"},
    }


def test_create_button_gate(result):
    assert [g["disabled"] for g in result["gates"]] == [True] * 5 + [False]
    assert "1 lỗi" in result["gates"][1]["reason"]
    assert "1 giá trị giả định" in result["gates"][2]["reason"]


def test_retry_keeps_the_request_id(result):
    assert result["ids"] == ["id1", "id1", "id2", "id2"]


def test_plan_geometry(result):
    assert result["box"] == pytest.approx([-1.2, -4.2, 6.4, 5.4])
    assert result["corners"] == [[0, -0.1], [4, -0.1], [4, 0.1], [0, 0.1]]


def test_page_wires_the_dialog():
    assert 'id="btn-dxf"' in (STATIC / "index.html").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "createDxfImport" in app and 'showView("view-3d")' in app
