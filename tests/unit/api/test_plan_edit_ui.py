"""F046/F047 — kỹ sư thêm, sửa, xóa thiết bị bằng form và Hoàn tác/Làm lại (``api/static/``).

F047 thay nút "Thêm ổ cắm" (chỉ ổ cắm, phải bật Kéo thả) bằng "Thêm thiết bị" (mọi loại, form đầy đủ).
"""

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
const attempt = (fn) => { try { return fn(); } catch (e) { return e.message; } };
const num = (key, extra = {}) => ({ key, label: key, kind: "number", unit: "m", ...extra });
const fields = [
  { key: "device_type", label: "Loại", kind: "select", options: [{ value: "outlet" }, { value: "light" }] },
  { key: "space_id", label: "Phòng", kind: "select", options: [{ value: "A" }] },
  num("x_m"), num("y_m"), num("mounting_height_m", { label: "Cao độ", required: true }),
  num("power_factor", { label: "cosφ", unit: null, minimum: 0, maximum: 1 }),
  { key: "host_id", label: "Tường", kind: "select", options: [{ value: "W1" }] },
  { key: "note", label: "Ghi chú", kind: "textarea" },
];
const saved = { device_type: "outlet", space_id: "A", x_m: 1, y_m: 2, mounting_height_m: 0.4, power_factor: 0.8, host_id: "W1", note: null };
const key = (k, extra = {}) => ui.historyKey({ key: k, ctrlKey: true, target: { tagName: "BODY" }, ...extra });
const draft = { history: { undo_version: 3, redo_version: null, undo_count: 2, redo_count: 0 } };
console.log(JSON.stringify({
  inA: ui.spaceAt(storey, 1, 1)?.guid ?? null,
  inB: ui.spaceAt(storey, 7, 2.5)?.guid ?? null,
  hole: ui.spaceAt(storey, 5.5, 1.5)?.guid ?? null,
  outside: ui.spaceAt(storey, 9.5, 1)?.guid ?? null,
  none: ui.spaceAt(null, 1, 1),
  parse: ["1,25", "0.4", "", "abc"].map((v) => attempt(() => ui.parseFieldValue(fields[4], v))),
  parseSelect: [ui.parseFieldValue(fields[0], "1"), ui.parseFieldValue(fields[0], "")],
  errors: ui.fieldErrors(fields, { ...saved, mounting_height_m: null, power_factor: 1.2 }).map((e) => e.message),
  ok: ui.fieldErrors(fields, saved),
  height: ui.formChanges(fields, saved, { ...saved, mounting_height_m: 1.1, note: "" }, new Set()),
  snapped: ui.formChanges(fields, saved, { ...saved, x_m: 5, host_id: "W2" }, new Set(["x_m"])),
  wall: ui.formChanges(fields, saved, { ...saved, host_id: "W2" }, new Set(["host_id"])),
  add: ui.formChanges(fields, null, saved, new Set(["power_factor"])),
  editOp: ui.formOperation("device", "d1", { mounting_height_m: 1.1 }, " "),
  addOp: ui.formOperation("device", null, { space_id: "A" }, "theo yêu cầu"),
  missing: attempt(() => ui.formOperation("device", null, {}, "")),
  removeOp: ui.removeOperation("device", "d1", ""),
  keys: [key("z"), key("y"), key("Z", { shiftKey: true }), key("z", { target: { tagName: "INPUT" } }), key("z", { ctrlKey: false })],
  history: ui.historyState(draft, "in_review"),
  historyApproved: ui.historyState(draft, "approved"),
  blocks: ["in_review", "approved", "stale", "running"].map((s) => ui.editBlock(s)?.text ?? null),
}));
"""


def run_ui(tmp_path) -> dict:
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
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_space_lookup_and_form_logic(tmp_path):
    out = run_ui(tmp_path)
    assert (out["inA"], out["inB"], out["hole"], out["outside"], out["none"]) == (
        "A",
        "B",
        None,  # lỗ trong phòng (giếng, cột) không phải phòng
        None,
        None,
    )
    # Số: nhận dấu phẩy thập phân, ô trống = không có giá trị, chữ → lỗi rõ ràng.
    assert out["parse"] == [1.25, 0.4, None, 'Cao độ: "abc" không phải là số']
    assert out["parseSelect"] == ["light", None]
    assert out["errors"] == ["Cao độ: không được để trống", "cosφ: tối đa 1"] and out["ok"] == []
    # Sửa: chỉ gửi trường thật sự đổi; tường do backend tự bắt vào không bị gửi ngược thành ràng buộc.
    assert out["height"] == {"mounting_height_m": 1.1}
    assert out["snapped"] == {"x_m": 5}
    assert out["wall"] == {"host_id": "W2"}
    # Thêm: loại, phòng, vị trí + trường kỹ sư đã nhập; còn lại backend lấy từ playbook.
    assert out["add"] == {
        "device_type": "outlet",
        "space_id": "A",
        "x_m": 1,
        "y_m": 2,
        "power_factor": 0.8,
    }
    assert out["editOp"] == {
        "op": "set",
        "entity_type": "device",
        "entity_id": "d1",
        "path": "form",
        "value": {"mounting_height_m": 1.1},
        "reason": "Kỹ sư sửa thông tin",
    }
    assert out["addOp"]["op"] == "add" and out["addOp"]["reason"] == "theo yêu cầu"
    assert "bên trong một phòng" in out["missing"]
    assert out["removeOp"]["op"] == "remove" and out["removeOp"]["entity_id"] == "d1"


@pytest.mark.skipif(NODE is None, reason="cần node để chạy logic api/static/ui.js")
def test_undo_redo_buttons_and_shortcuts(tmp_path):
    out = run_ui(tmp_path)
    # Đang gõ trong ô nhập thì Ctrl+Z là của ô nhập.
    assert out["keys"] == ["undo", "redo", "redo", None, None]
    assert out["history"]["undo"] == {"disabled": False, "count": 2}
    assert out["history"]["redo"]["disabled"] is True
    # M38: đã duyệt cuối hay cần cập nhật vẫn sửa và hoàn tác được; chỉ stage đang chạy bị chặn.
    assert out["historyApproved"]["undo"]["disabled"] is False
    assert out["blocks"][:3] == [None, None, None] and "đang chạy" in out["blocks"][3]


def test_pages_wire_form_remove_and_history():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    plan = (STATIC / "plan.js").read_text(encoding="utf-8")
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    form = (STATIC / "entity_form.js").read_text(encoding="utf-8")
    for button in ("plan-add-device", "btn-undo", "btn-redo"):
        assert "disabled" in html.split(f'id="{button}"')[1][:40]
    for snippet in ("openEntityForm(", "/draft/form", "formOperation(", "removeOperation("):
        assert snippet in plan, snippet
    assert "spaceAt(" in plan and "!st.addMode && entry" in plan  # chế độ thêm không kéo thiết bị
    assert "draft/${direction}" in app and "historyKey(" in app
    assert "setPoint(" in form and "formChanges(" in form
