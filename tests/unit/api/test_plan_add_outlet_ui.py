"""F046 — kỹ sư bấm thêm ổ cắm trên mặt bằng (``api/static/ui.js``, ``plan.js``, ``index.html``)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[3] / "api" / "static"
NODE = shutil.which("node")

RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2]).href);
const room = (guid, ring, holes = []) => ({ guid, type: "IfcSpace", layer: "space", name: guid,
  geometry: [{ exterior: ring, holes }] });
const storey = { elements: [
  { guid: "W", type: "IfcWall", layer: "wall", geometry: [{ exterior: [[0, 0], [9, 0], [9, 9], [0, 9]], holes: [] }] },
  room("A", [[0, 0], [4, 0], [4, 3], [0, 3]]),
  room("B", [[4, 0], [8, 0], [8, 3], [4, 3]], [[[5, 1], [6, 1], [6, 2], [5, 2]]]),
] };
let missing = null;
try { ui.addOutletOperation(null, { x: 1, y: 1 }, ""); } catch (e) { missing = e.message; }
console.log(JSON.stringify({
  inA: ui.spaceAt(storey, 1, 1)?.guid ?? null,
  inB: ui.spaceAt(storey, 7, 2.5)?.guid ?? null,
  hole: ui.spaceAt(storey, 5.5, 1.5)?.guid ?? null,
  outside: ui.spaceAt(storey, 9.5, 1)?.guid ?? null,
  none: ui.spaceAt(null, 1, 1),
  op: ui.addOutletOperation("A", { x: 1.234567, y: 0.1 }, "  "),
  missing,
}));
"""


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_space_lookup_and_add_outlet_operation(tmp_path):
    runner = tmp_path / "runner.mjs"
    runner.write_text(RUNNER, encoding="utf-8")
    result = subprocess.run(
        [NODE, str(runner), str(STATIC / "ui.js")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert (out["inA"], out["inB"], out["hole"], out["outside"], out["none"]) == (
        "A",
        "B",
        None,  # lỗ trong phòng (giếng, cột) không phải phòng
        None,
        None,
    )
    assert out["op"] == {
        "op": "add",
        "entity_type": "device",
        "reason": "Kỹ sư thêm ổ cắm trên mặt bằng",
        "value": {"device_type": "outlet", "space_id": "A", "point": {"x": 1.2346, "y": 0.1}},
    }
    assert "bên trong một phòng" in out["missing"]


def test_plan_has_add_outlet_button_wired_to_edit_mode():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    plan = (STATIC / "plan.js").read_text(encoding="utf-8")
    assert (
        'id="plan-add-outlet"' in html and "disabled" in html.split('id="plan-add-outlet"')[1][:40]
    )
    assert "addOutletOperation(" in plan and "spaceAt(" in plan
    assert 'submitOps("devices"' in plan
    assert "!st.addMode && entry" in plan  # chế độ thêm không kéo thiết bị
