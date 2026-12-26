"""M23: chọn/khóa trục trên mặt bằng (``api/static/ui.js``) và cáp trong 3D (``viewer3d_logic.js``)."""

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
const ui = await import(pathToFileURL(process.argv[2] + "/ui.js").href);
const v3 = await import(pathToFileURL(process.argv[2] + "/viewer3d_logic.js").href);
const meta = (locked = []) => ({ locked_fields: locked });
const seg = (storey, a, b) => ({ segment_id: "s", storey_id: storey, zone: "ceiling", length_m: 1,
  start: a, end: b, host_ids: [], containment_id: "c1", space_id: null });
const panels = [{ panel_id: "p1", storey_id: "T1" }, { panel_id: "p2", storey_id: "T2" },
                { panel_id: "p3", storey_id: "T1" }];
const routes = [
  { route_id: "rf", owner_type: "feeder", owner_id: "f1", from_panel_id: "p1", stops: ["p2"],
    riser_id: "R1", meta: meta(), segments: [
      seg("T1", { x: 0, y: 0, z: 2.8 }, { x: 2, y: 0, z: 2.8 }),
      seg("T1", { x: 2, y: 0, z: 2.8 }, { x: 2, y: 0, z: 6.1 })] },
  { route_id: "rs", owner_type: "feeder", owner_id: "f2", from_panel_id: "p1", stops: ["p3"],
    riser_id: null, meta: meta(), segments: [] },
  { route_id: "rc", owner_type: "circuit", owner_id: "c1", meta: meta(), segments: [
      seg("T1", { x: 0, y: 1, z: 2.8 }, { x: 0, y: 4, z: 2.8 }),
      seg("T1", { x: 0, y: 4, z: 2.8 }, { x: 0, y: 4, z: 2.8 })] },
];
const cand = (id, x) => ({ riser_id: id, storey_ids: ["T1", "T2"], axis_point_m: { x, y: 0, z: 0 } });
const data = { routes, panels, risers: [cand("R1", 2)], riser_candidates: [cand("R1", 2), cand("R2", 5), cand("R3", 7)] };
const t1 = ui.planOverlay("T1", data);
const lockedRoutes = routes.map((r) => r.route_id === "rf" ? { ...r, meta: meta(["riser_id"]) } : r);
const storeys = [{ elevation: 0, cut_z: 1.2 }, { elevation: 3.3, cut_z: 4.5 }, { elevation: 6.6, cut_z: 7.8 }];
const range = { min: -0.5, max: 8.2 };
const boxes = v3.cableBoxes({ routes, lines: [{ route_id: "rf", cable: { designation: "Cu/XLPE 4×10" },
  protection: { kind: "mcb", in_a: 40 } }] });
console.log(JSON.stringify({
  ops: ui.riserLockOps(routes, panels, "R2"),
  opsCircuit: ui.riserLockOps([...routes, { route_id: "ru", owner_type: "circuit", riser_id: "R1" }], panels, "R2").map((o) => o.entity_id),
  candidates: t1.riserCandidates.map((r) => [r.id, r.rank]),
  chosenLocked: [t1.risers[0].locked, ui.planOverlay("T1", { ...data, routes: lockedRoutes }).risers[0].locked],
  boxes: boxes.map((b) => [b.route_id, b.center, b.size, b.height, b.designation, b.protection]),
  text: [v3.cableText(boxes[0], "TĐT → TĐ2"), v3.cableText(boxes[2], null)],
  flatten: [
    v3.cableFlatten(storeys, 1.2, range, true),
    v3.cableFlatten(storeys, 1.2, range, false),
    v3.cableFlatten(storeys, 8.2, range, true),
    v3.cableFlatten(storeys, 4.5, range, true),
  ],
  flat: v3.cableBoxes({ routes }, v3.cableFlatten(storeys, 1.2, range, true))
    .map((b) => [b.route_id, b.center, b.size, b.height]),
}));
"""


@pytest.fixture(scope="module")
def result() -> dict:
    if NODE is None:
        pytest.skip("cần Node.js để chạy logic JS")
    out = subprocess.run(
        [NODE, "--input-type=module", "-", str(STATIC)],
        input=RUNNER,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(out.stdout)


def test_lock_ops_set_riser_on_every_cross_storey_feeder_only(result):
    assert result["ops"] == [
        {
            "op": "set",
            "entity_type": "route",
            "entity_id": "rf",
            "path": "riser_id",
            "value": "R2",
            "reason": "Kỹ sư chọn và khóa trục đứng trên mặt bằng",
        }
    ]  # feeder cùng tầng (rs) và mạch nhánh cùng tầng không đổi
    assert result["opsCircuit"] == ["rf", "ru"]  # mạch qua tầng (nhà một tủ) đổi theo


def test_overlay_lists_unchosen_candidates_with_rank_and_lock_state(result):
    assert result["candidates"] == [["R2", 2], ["R3", 3]]  # R1 đã chọn: không vẽ trùng
    assert result["chosenLocked"] == [False, True]


def test_cable_boxes_follow_segment_axis_in_three_coordinates(result):
    boxes = result["boxes"]
    assert [b[0] for b in boxes] == ["rf", "rf", "rc"]  # đoạn dài 0 bị bỏ
    # IFC (x, y, z) → three (x, z, -y); hộp dài theo trục đoạn, hai trục kia = bề dày vẽ
    assert boxes[0][1] == {"x": 1, "y": 2.8, "z": 0}
    assert boxes[0][2] == pytest.approx([2.05, 0.05, 0.05])
    assert boxes[1][2] == pytest.approx([0.05, 3.35, 0.05])  # đoạn đứng lên trục
    assert boxes[2][1] == {"x": 0, "y": 2.8, "z": -2.5}
    assert boxes[2][2] == pytest.approx([0.028, 0.028, 3.028])
    assert boxes[0][4:] == ["Cu/XLPE 4×10", "MCB 40 A"]
    assert boxes[2][4:] == [None, None]


def test_cable_text_shows_sizing_or_says_not_sized(result):
    assert result["text"] == [
        "Cáp trục TĐT → TĐ2 · Cu/XLPE 4×10 · MCB 40 A",
        "Mạch nhánh c1 · chưa tính sizing",
    ]


def test_top_view_cut_lowers_only_cables_of_the_cut_storey(result):
    up_to_t1, plain, uncut, top_floor = result["flatten"]
    assert up_to_t1 == {"cut_z": 1.2, "up_to_z": 3.3, "draw_z": pytest.approx(1.15)}
    assert plain is None and uncut is None  # phối cảnh / không cắt: vẽ đúng cao độ
    assert top_floor["up_to_z"] == 6.6
    flat = result["flat"]
    # đoạn trần 2,8 m của TẦNG 1 hạ xuống 1,15 m; đoạn lên trục chỉ còn phần từ 1,15 tới 6,1 (bị cắt khi vẽ)
    assert flat[0][1]["y"] == pytest.approx(1.15)
    assert flat[1][2] == pytest.approx([0.05, 6.1 - 1.15 + 0.05, 0.05])
    assert flat[2][1]["y"] == pytest.approx(1.15)


RISER_RUNNER = """
import { pathToFileURL } from "node:url";
const ui = await import(pathToFileURL(process.argv[2] + "/ui.js").href);
const at = (x, y, z) => ({ location: { position_m: { x, y, z } } });
const panels = [{ panel_id: "p1", name: "TĐT", ...at(0, 0, 0) }, { panel_id: "p2", name: "TĐ2", ...at(3, 0, 4) }];
const routes = [{ owner_type: "feeder", from_panel_id: "p1", stops: ["p2"], riser_id: "R1", length_total_m: 41.52 }];
const ok = { fits: true, moved_m: 0.12, warnings: ["TẦNG 2: trục nằm trong nhà vệ sinh"], feeder_length_m: 11.5, current_feeder_length_m: 41.5 };
console.log(JSON.stringify({
  request: ui.riserRequest({ x: 1.234567, y: -2 }, 3, true),
  ok: ui.riserVerdict(ok),
  longer: ui.riserVerdict({ ...ok, moved_m: 0, warnings: [], feeder_length_m: 50 }).text,
  first: ui.riserVerdict({ ...ok, moved_m: 0, current_feeder_length_m: null }).text,
  bad: ui.riserVerdict({ fits: false, problem: { reason: "blocked", message: "vướng tường, dầm hoặc cột ở ít nhất một tầng" } }),
  cables: ui.riserCables(routes, panels, "R1"),
  none: ui.riserCables(routes, panels, "R2"),
  circuit: ui.riserCables([{ owner_type: "circuit", owner_id: "c1", riser_id: "R1", length_total_m: 12.34 }], panels, "R1", () => "Đèn T2"),
  placed: [ui.placedRiserOf([{ riser_id: "a", kind: "wall_chase" }]), ui.placedRiserOf([{ riser_id: "b", kind: "engineer" }]).riser_id],
}));
"""


def test_place_riser_request_verdict_and_cable_facts():
    if NODE is None:
        pytest.skip("cần Node.js để chạy logic JS")
    run = subprocess.run(
        [NODE, "--input-type=module", "-", str(STATIC)],
        input=RISER_RUNNER,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    out = json.loads(run.stdout)
    assert out["request"] == {"x_m": 1.2346, "y_m": -2, "expected_version": 3, "dry_run": True}
    assert out["circuit"] == [{"label": "Mạch Đèn T2", "text": "12,3 m"}]
    assert out["ok"]["ok"] and "11,5 m, ngắn hơn hiện tại 30,0 m" in out["ok"]["text"]
    assert "dời 12 cm" in out["ok"]["text"]
    assert out["ok"]["warnings"] == ["Lưu ý: TẦNG 2: trục nằm trong nhà vệ sinh."]
    assert "dài hơn hiện tại 8,5 m" in out["longer"] and "chưa có tuyến" in out["first"]
    assert out["bad"] == {
        "ok": False,
        "text": "Không đặt được: vướng tường, dầm hoặc cột ở ít nhất một tầng.",
        "warnings": [],
    }
    assert out["cables"] == [
        {"label": "Cáp TĐT → TĐ2", "text": "41,5 m (hai tủ cách nhau 5,0 m đường thẳng)"}
    ]
    assert out["none"] == [] and out["placed"] == [None, "b"]


def test_risers_are_drawn_above_devices_and_button_exists():
    plan = (STATIC / "plan.js").read_text(encoding="utf-8")
    order = plan[plan.index("const DRAW_ORDER") : plan.index("const CHANGE_LABELS")]
    assert order.index('"devices"') < order.index('"risers"') < order.index('"ghost"')
    assert 'marker(g.routes, "riser"' not in plan
    assert 'id="plan-riser"' in (STATIC / "index.html").read_text(encoding="utf-8")
