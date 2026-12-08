"""F044 — ứng viên ổ cắm (``engines/devices/outlet_candidates.py``, §10.9)."""

from __future__ import annotations

from contracts.common import BBox3, Point3
from contracts.project import Opening, SpaceGeometry
from database.playbook_store import build_snapshot
from engines.devices.outlet_candidates import (
    MAX_PER_WALL,
    OUTLET_PARAMETERS,
    outlet_candidates,
    outlet_parameters,
)
from engines.devices.slots import parse_wall_ref
from tests.support.playbook_fixture import playbook_tables
from tests.unit.engines.test_device_slots import door, wall

PARAMS = {
    "BO_TRI_CACH_GOC_M": 0.3,
    "BO_TRI_O_CAM_LUOI_M": 0.5,
    "BO_TRI_O_CAM_CACH_MEP_CUA_M": 0.15,
    "BO_TRI_O_CAM_CACH_THIET_BI_M": 0.3,
    "BO_TRI_O_CAM_GAN_M": 1.0,
    "BO_TRI_O_CAM_TOI_DA_MOI_TUONG": 6,
}
TOP_Z = 0.45


def room():
    # Phòng 4×3: W1 (A) dài hơn phòng, W2 (B) bên phải, W3 (C) đối diện W1.
    return SpaceGeometry(
        space_id="S" * 22,
        footprint=[Point3(x=x, y=y, z=0) for x, y in ((0, 0), (4, 0), (4, 3), (0, 3))],
        floor_z_m=0.0,
        ceiling_z_m=3.0,
        slab_above_bottom_z_m=3.0,
        walls=[
            wall("A", (0, -0.1), (8, -0.1)),
            wall("B", (4.1, 0), (4.1, 3)),
            wall("C", (0, 3.1), (4, 3.1)),
        ],
    )


def window(lo, hi, z_min):
    return Opening(
        element_id="N" * 22,
        kind="window",
        host_wall_id="C" * 22,
        bbox=BBox3(min=Point3(x=lo, y=3.0, z=z_min), max=Point3(x=hi, y=3.2, z=z_min + 1.2)),
    )


def by_wall(result):
    out: dict[str, list[float]] = {}
    for c in result.kept:
        label, at = parse_wall_ref(c.wall_ref)
        out.setdefault(label, []).append(at)
    return out


def test_parameters_from_playbook_and_missing():
    values, missing = outlet_parameters(build_snapshot(playbook_tables()).parameters)
    assert values == PARAMS and missing == []
    assert outlet_parameters({})[1] == list(OUTLET_PARAMETERS)


def test_kept_candidates_respect_door_swing_corner_and_room_segment():
    result = outlet_candidates(room(), [door(1.0, 1.9)], PARAMS, TOP_Z)
    w1 = by_wall(result)["W1"]
    # cửa 1,0–1,9 rộng 0,9: chặn khuôn ± 0,15 và vùng cánh cửa hai phía
    assert all(not (-0.05 < at < 2.95) for at in w1)
    assert all(0.3 <= at <= 4.3 for at in w1)  # cách góc, chỉ đoạn giáp phòng
    reasons = {r.reason for r in result.rejected}
    assert {"cua_di", "canh_cua"} <= reasons
    assert [c.label for c in result.kept] == [f"O{i + 1}" for i in range(len(result.kept))]
    assert result == outlet_candidates(room(), [door(1.0, 1.9)], PARAMS, TOP_Z)  # tất định


def test_low_window_blocks_high_window_tags_opposite_wall():
    low = outlet_candidates(room(), [window(3.0, 3.8, 0.3)], PARAMS, TOP_Z)
    assert any(r.reason == "cua_so" for r in low.rejected)
    assert all(not (2.85 < at < 3.95) for at in by_wall(low).get("W3", []))

    high = outlet_candidates(room(), [window(3.0, 3.8, 0.9)], PARAMS, TOP_Z)
    opposite = [c for c in high.kept if c.wall_ref.startswith("W1@") and "doi_N1" in c.tags]
    assert opposite and all(3.0 <= parse_wall_ref(c.wall_ref)[1] <= 3.8 for c in opposite)
    assert all("trong" in c.tags for c in high.kept)  # tường test is_external=False


def test_equipment_blocks_close_points_and_tags_neighbours():
    equipment = [("Máy giặt", Point3(x=4.0, y=1.5, z=0.0))]
    result = outlet_candidates(room(), [], PARAMS, TOP_Z, equipment)
    assert any(r.reason == "gan_thiet_bi" for r in result.rejected)
    w2 = [c for c in result.kept if c.wall_ref.startswith("W2@")]
    assert all(abs(parse_wall_ref(c.wall_ref)[1] - 1.5) >= 0.3 - 1e-9 for c in w2)
    assert any("canh_máy_giặt" in c.tags for c in w2)


def test_cap_per_wall_keeps_anchors_and_reports_extra():
    result = outlet_candidates(room(), [], {**PARAMS, MAX_PER_WALL: 3}, TOP_Z)
    counts = {label: len(ats) for label, ats in by_wall(result).items()}
    assert counts and all(n <= 3 for n in counts.values())
    assert any(r.reason == "vuot_so_luong" for r in result.rejected)
    w1 = by_wall(result)["W1"]
    assert {0.3, 2.0, 3.7} <= set(w1)  # điểm neo: hai góc + giữa đoạn giáp phòng (0–4 m)


def test_point_under_high_window_is_tagged():
    result = outlet_candidates(room(), [window(1.5, 2.5, 0.9)], PARAMS, TOP_Z)
    under = [c for c in result.kept if "duoi_N1" in c.tags]
    assert under and all(c.wall_ref.startswith("W3@") for c in under)


def test_split_collinear_walls_do_not_duplicate_candidates():
    """Tường IFC tách thành hai đoạn chồng nhau (ctr.ifc): ứng viên không trùng vị trí."""
    geometry = room()
    split = geometry.model_copy(
        update={"walls": [*geometry.walls, wall("E", (0, -0.1), (4, -0.1))]}
    )
    result = outlet_candidates(split, [], PARAMS, TOP_Z)
    points = [(c.x_m, c.y_m) for c in result.kept]
    assert all(
        abs(a[0] - b[0]) + abs(a[1] - b[1]) >= 0.5 - 1e-9
        for i, a in enumerate(points)
        for b in points[i + 1 :]
    )
