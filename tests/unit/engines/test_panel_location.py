"""F014 — ``panel_suggest_location`` (docs/architecture.md §11.4).

Hình học tổng hợp (giá trị chỉ dùng trong test): tầng T1 có phòng khách LIV (0..4 × 0..3) và WC
(4.1..6 × 0..3). Tường nam dày 0,25 m; các tường khác dày 0,10 m.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from contracts.common import BBox3, Dimensions, EntityMeta, ErrorCode, Point3
from contracts.placement import Orientation, PlacedDevice
from contracts.playbook import DesignParameter, PanelLocationRule
from contracts.project import Opening, Space, SpaceGeometry, WallFace
from engines.circuits.common import PlaybookBlocked
from engines.location.panel_location import StoreyGeometry, suggest_location
from engines.panels.main_panel import check_main_panel
from tests.unit.engines.panel_context import T1, context

LIV, WC, HALL = "L" * 22, "W" * 22, "H" * 22
SOUTH_LIV, SOUTH_WC, NORTH, WEST, EAST, MID = (c * 22 for c in "ABCDEF")
DOOR, DOOR2 = "G" * 22, "H" * 22
FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"


def p(x: float, y: float, z: float = 0.0) -> Point3:
    return Point3(x=x, y=y, z=z)


def wall(wid: str, a: tuple[float, float], b: tuple[float, float], t: float) -> WallFace:
    return WallFace(
        wall_id=wid,
        start=p(*a),
        end=p(*b),
        thickness_m=t,
        height_m=3.0,
        is_external=None,
        openings=[],
    )


def rect(sid: str, x0: float, x1: float, walls: list[WallFace]) -> SpaceGeometry:
    return SpaceGeometry(
        space_id=sid,
        footprint=[p(x0, 0), p(x1, 0), p(x1, 3), p(x0, 3)],
        floor_z_m=0.0,
        ceiling_z_m=None,
        slab_above_bottom_z_m=None,
        walls=walls,
    )


def space(sid: str, stype: str, x0: float, x1: float) -> Space:
    return Space(
        space_id=sid,
        storey_id=T1,
        name=stype,
        long_name=None,
        space_type=stype,
        area_m2=None,
        bbox=BBox3(min=p(x0, 0), max=p(x1, 3, 3)),
    )


def door(did: str, wall_id: str, x0: float, x1: float, y0: float, y1: float) -> Opening:
    return Opening(
        element_id=did,
        kind="door",
        host_wall_id=wall_id,
        bbox=BBox3(min=p(x0, y0, 0.0), max=p(x1, y1, 2.1)),
    )


def geometry(openings=None, devices=(), south_t: float = 0.25) -> StoreyGeometry:
    liv_walls = [
        wall(SOUTH_LIV, (-0.05, -south_t / 2), (4.05, -south_t / 2), south_t),
        wall(NORTH, (-0.05, 3.05), (6.05, 3.05), 0.1),
        wall(WEST, (-0.05, -0.05), (-0.05, 3.05), 0.1),
        wall(MID, (4.05, -0.05), (4.05, 3.05), 0.1),
    ]
    wc_walls = [
        wall(SOUTH_WC, (4.05, -south_t / 2), (6.05, -south_t / 2), south_t),
        wall(NORTH, (-0.05, 3.05), (6.05, 3.05), 0.1),
        wall(MID, (4.05, -0.05), (4.05, 3.05), 0.1),
        wall(EAST, (6.05, -0.05), (6.05, 3.05), 0.1),
    ]
    return StoreyGeometry(
        spaces=[space(LIV, "phong_khach", 0, 4), space(WC, "wc", 4.1, 6)],
        geometries={LIV: rect(LIV, 0, 4, liv_walls), WC: rect(WC, 4.1, 6, wc_walls)},
        openings=openings or {},
        devices=list(devices),
    )


def param(code: str, value: float) -> DesignParameter:
    return DesignParameter(
        code=code,
        group="vi_tri_tu",
        value_num=value,
        value_text=None,
        unit="m",
        description=code,
        standard_ref=None,
        verification_status="Cần xác minh",
    )


PARAMS = [
    param("CAO_DO_DAY_TU_M", 1.5),
    param("BUOC_QUET_VI_TRI_TU_M", 0.1),
    param("LOP_TRAT_TOI_THIEU_M", 0.03),
]


def loc_rule(rid: str, stype: str, allowed: bool, penalty=0.0, clearance=None, role="all"):
    return PanelLocationRule(
        rule_id=rid,
        panel_role=role,
        space_type=stype,
        allowed=allowed,
        penalty=penalty,
        min_door_clearance_m=clearance,
        verification_status="Cần xác minh",
    )


def ctx(rules=None, params=None):
    base = context()
    return base.model_copy(
        update={
            "parameters": PARAMS if params is None else params,
            "panel_location_rules": [loc_rule("VT-WC", "wc", False)] if rules is None else rules,
        }
    )


def request(**extra):
    from contracts.panels import SuggestLocationInput

    data = {
        "panel_id": "panel-t1",
        "panel_role": "storey",
        "storey_id": T1,
        "load_center_m": p(5.0, 0.0),  # sát WC: không có quy tắc cấm thì WC thắng
        "envelope_m": Dimensions(width_m=0.4, height_m=0.5, depth_m=0.12),
        **extra,
    }
    return SuggestLocationInput(**data)


def test_forbidden_space_never_returned():
    output, issues, _ = suggest_location(ctx(), request(max_candidates=20), geometry())
    assert output.candidates
    assert all(c.location.space_id == LIV for c in output.candidates)
    assert not issues
    # Không có quy tắc cấm thì WC (gần tâm tải hơn) đứng đầu → quy tắc cấm thực sự lọc.
    free, _, _ = suggest_location(ctx(rules=[]), request(), geometry())
    assert free.candidates[0].location.space_id == WC


def test_panel_stays_outside_shaft_but_close_to_it():
    """Hộp kỹ thuật bị cấm (VTT-HKT) vẫn là điểm trục: tủ ở phòng bên cạnh, về phía hộp."""
    base = geometry()
    shaft = space(WC, "hop_ky_thuat", 4.1, 6)
    with_shaft = replace(base, spaces=[base.spaces[0], shaft], riser_points_m=[p(5.0, 1.5)])
    rules = [loc_rule("VTT-HKT", "hop_ky_thuat", False)]
    output, _, _ = suggest_location(
        ctx(rules=rules), request(load_center_m=p(5.0, 1.5), max_candidates=20), with_shaft
    )
    assert output.candidates
    assert {c.location.space_id for c in output.candidates} == {LIV}
    assert output.candidates[0].location.position_m.x > 3.0


def beside_shaft_geometry():
    """Hộp kỹ thuật giữa x = 4,1 và 6; hành lang không có IfcSpace ở phía đông, phòng khách ở phía tây."""
    base = geometry()
    shaft = space(WC, "hop_ky_thuat", 4.1, 6)
    hall = space(HALL, "hanh_lang", 6.1, 8).model_copy(update={"space_type": None})
    walls = [w for w in base.geometries[WC].walls if w.wall_id == EAST]
    return replace(
        base,
        spaces=[base.spaces[0], shaft, hall],
        geometries={**base.geometries, HALL: rect(HALL, 6.1, 8, walls)},
        riser_points_m=[p(5.0, 1.5)],
        shaft_wall_ids=frozenset({MID, EAST}),
        inferred_space_ids=frozenset({HALL}),
    )


SHAFT_RULES = [
    ("VTT-HKT", "hop_ky_thuat", False, 0.0),
    ("VTT-PK", "phong_khach", True, 1.0),
]


def test_corridor_without_ifc_space_takes_panel_on_shaft_wall_only():
    rules = [loc_rule(*r) for r in SHAFT_RULES]
    req = request(load_center_m=p(5.0, 1.5), mounting="surface", max_candidates=20)
    beside, _, _ = suggest_location(
        ctx(rules=rules), req, beside_shaft_geometry(), beside_shaft=True
    )
    assert beside.candidates
    assert {(c.location.space_id, c.location.host_id) for c in beside.candidates} == {(HALL, EAST)}
    # Tìm chỗ thông thường không dùng hành lang suy ra (có thể là cầu thang).
    usual, _, _ = suggest_location(ctx(rules=rules), req, beside_shaft_geometry())
    assert {c.location.space_id for c in usual.candidates} == {LIV}


def test_blocked_shaft_wall_gives_no_place_beside_shaft():
    blocked = replace(
        beside_shaft_geometry(), openings={HALL: [door("D" * 22, EAST, 6.0, 6.1, 0.1, 2.9)]}
    )
    req = request(load_center_m=p(5.0, 1.5), mounting="surface")
    output, issues, _ = suggest_location(
        ctx(rules=[loc_rule(*r) for r in SHAFT_RULES]), req, blocked, beside_shaft=True
    )
    assert output.candidates == [] and issues


def test_click_on_wall_shared_with_shaft_picks_the_room_in_front():
    """Tường bắc chạy dài qua hộp kỹ thuật và hành lang: bấm ở hành lang không bị coi là trong hộp."""
    base = beside_shaft_geometry()
    shapes = dict(base.geometries)
    north = wall(NORTH, (-0.05, 3.05), (8.05, 3.05), 0.1)
    for sid in (WC, HALL):
        shapes[sid] = shapes[sid].model_copy(update={"walls": [north]})
    both = replace(base, geometries=shapes)
    context = ctx(rules=[loc_rule(*r) for r in SHAFT_RULES])
    size = Dimensions(width_m=0.4, height_m=0.5, depth_m=0.12)
    hall = check_main_panel(context, T1, 7.0, 3.0, "surface", both, size=size)
    assert hall.location.space_id == HALL and hall.fits
    shaft = check_main_panel(context, T1, 5.0, 3.0, "surface", both, size=size)
    assert shaft.location.space_id == WC
    assert shaft.problem.reason == "forbidden_space"


def test_column_hidden_in_wall_is_not_a_place_for_a_panel():
    """Cột nằm trong tường: không lắp âm vào cột; cột phẳng mặt tường thì lắp nổi được."""
    column = BBox3(min=p(1.8, -0.25), max=p(2.2, 0.0, 3.0))
    base = replace(geometry(), structure=[column])
    for x, reason in ((2.3, "structure_collision"), (2.5, None)):
        size = Dimensions(width_m=0.4, height_m=0.5, depth_m=0.12)
        check = check_main_panel(ctx(), T1, x, 0.0, "recessed", base, size=size)
        assert (check.problem.reason if check.problem else None) == reason
    assert check_main_panel(ctx(), T1, 2.0, 0.0, "surface", base, size=size).fits
    output, _, _ = suggest_location(ctx(), request(max_candidates=20), base)
    assert all(
        abs(c.location.position_m.x - 2.0) >= 0.4 - 1e-6
        for c in output.candidates
        if c.location.host_id == SOUTH_LIV
    )


def test_forbidden_rule_for_other_role_does_not_apply():
    rules = [loc_rule("VT-WC-MAIN", "wc", False, role="main")]
    output, _, _ = suggest_location(ctx(rules=rules), request(), geometry())
    assert output.candidates[0].location.space_id == WC


def test_recessed_rejected_when_wall_thinner_than_depth_plus_plaster():
    output, _, _ = suggest_location(ctx(), request(max_candidates=20), geometry())
    # Chỉ tường nam (0,25 ≥ 0,12 + 0,03) chứa được tủ âm; tường 0,10 m bị loại.
    assert {c.location.host_id for c in output.candidates} == {SOUTH_LIV}
    for c in output.candidates:
        assert c.location.mounting == "recessed"
        # Tâm mặt sau tủ lùi vào tường đúng chiều sâu tủ; mặt trước ngang mặt tường (y = 0).
        assert c.location.position_m.y == pytest.approx(0.0 - 0.12)
        assert c.location.position_m.z == pytest.approx(1.5 + 0.25)
        assert c.location.orientation.yaw_deg == pytest.approx(90.0)  # quay vào phòng (+y)


def test_all_walls_too_thin_gives_no_candidate_and_error():
    output, issues, _ = suggest_location(ctx(), request(), geometry(south_t=0.14))
    assert output.candidates == []
    assert issues[0].code == ErrorCode.PANEL_LOCATION_INVALID
    assert issues[0].data["rejected"]["wall_too_thin"] > 0


def test_surface_mounting_accepts_thin_walls():
    output, _, _ = suggest_location(
        ctx(), request(mounting="surface", max_candidates=20), geometry(south_t=0.14)
    )
    hosts = {c.location.host_id for c in output.candidates}
    assert NORTH in hosts or WEST in hosts or MID in hosts
    south = [c for c in output.candidates if c.location.host_id == SOUTH_LIV]
    assert all(c.location.position_m.y == pytest.approx(0.0) for c in south)


def test_door_on_host_wall_and_clearance_excluded():
    openings = {LIV: [door(DOOR, SOUTH_LIV, 1.0, 1.9, -0.25, 0.0)]}
    rules = [loc_rule("VT-WC", "wc", False), loc_rule("VT-PK", "phong_khach", True, 0.0, 0.3)]
    output, _, _ = suggest_location(
        ctx(rules=rules), request(max_candidates=20), geometry(openings=openings)
    )
    assert output.candidates
    for c in output.candidates:
        x = c.location.position_m.x
        assert x + 0.2 <= 1.0 - 0.3 + 1e-6 or x - 0.2 >= 1.9 + 0.3 - 1e-6


def test_door_swing_on_adjacent_wall_excluded():
    # Cửa trên tường MID (x = 4.05), sát góc đông-nam phòng khách, rộng 0,9 m theo y.
    openings = {LIV: [door(DOOR2, MID, 4.0, 4.1, 0.05, 0.95)]}
    output, _, _ = suggest_location(ctx(), request(max_candidates=20), geometry(openings=openings))
    centre = (4.05, 0.5)
    for c in output.candidates:
        right_edge = c.location.position_m.x + 0.2
        assert ((right_edge - centre[0]) ** 2 + centre[1] ** 2) ** 0.5 >= 0.9 - 1e-6


def test_placed_device_collision_excluded():
    device = PlacedDevice(
        device_id="dev-1",
        proposed_id="o1",
        ifc_global_id="D" * 22,
        device_type="outlet",
        ifc_class="IfcOutlet",
        space_id=LIV,
        storey_id=T1,
        host_id=SOUTH_LIV,
        position_m=p(3.0, 0.0, 1.7),
        orientation=Orientation(),
        mounting_height_m=1.7,
        requirement_id=None,
        load_class_id=None,
        terminal_class_id=None,
        p_w=None,
        power_factor=None,
        requires_supply=True,
        meta=EntityMeta(origin="agent", inputs_fingerprint="0" * 64, updated_in_version=1),
    )
    output, _, _ = suggest_location(ctx(), request(max_candidates=20), geometry(devices=[device]))
    assert output.candidates
    assert all(abs(c.location.position_m.x - 3.0) > 0.2 for c in output.candidates)


def test_ranking_deterministic_diverse_and_limited():
    a, _, _ = suggest_location(ctx(), request(max_candidates=3), geometry())
    b, _, _ = suggest_location(ctx(), request(max_candidates=3), geometry())
    assert a == b
    assert len(a.candidates) == 3
    scores = [c.score for c in a.candidates]
    assert scores == sorted(scores)
    xs = [c.location.position_m.x for c in a.candidates]
    assert all(abs(x1 - x2) >= 0.4 - 1e-9 for i, x1 in enumerate(xs) for x2 in xs[i + 1 :])
    best = a.candidates[0]
    assert best.location.candidate_id == best.candidate_id
    assert set(best.score_breakdown) == {
        "distance_to_load_center",
        "distance_to_riser",
        "access",
        "rule_penalty",
    }
    assert a.geometry_revision == "m" * 8


def test_rule_penalty_and_preferred_spaces():
    rules = [loc_rule("VT-PK", "phong_khach", True, penalty=10.0)]
    output, _, assumptions = suggest_location(ctx(rules=rules), request(), geometry())
    liv = [c for c in output.candidates if c.location.space_id == LIV]
    assert all(c.score_breakdown["rule_penalty"] == 10.0 for c in liv)
    assert liv and liv[0].issues[0].rule_id == "VT-PK"
    assert any("wc" in a for a in assumptions)  # WC không có quy tắc → coi là được phép
    only, _, _ = suggest_location(ctx(rules=[]), request(preferred_space_ids=[LIV]), geometry())
    assert {c.location.space_id for c in only.candidates} == {LIV}


def test_missing_parameter_blocks():
    params = [x for x in PARAMS if x.code != "CAO_DO_DAY_TU_M"]
    with pytest.raises(PlaybookBlocked) as error:
        suggest_location(ctx(params=params), request(), geometry())
    assert error.value.missing[0].entity_id == "CAO_DO_DAY_TU_M"
    # Tủ nổi không cần lớp trát.
    params = [x for x in PARAMS if x.code != "LOP_TRAT_TOI_THIEU_M"]
    output, _, _ = suggest_location(ctx(params=params), request(mounting="surface"), geometry())
    assert output.candidates


def test_tool_on_fixture_respects_wall_thickness():
    from ifc_engine.reader import BuildingReader
    from tools.phase2.panel_location import PanelLocationTools

    stale = PanelLocationTools(ctx(rules=[]), BuildingReader(FIXTURE, "other-rev"))
    any_storey = stale.reader.storeys()[0].storey_id
    dims = Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1)
    assert stale.panel_suggest_location("x", "main", any_storey, p(0, 0), dims).status == "error"
    reader = BuildingReader(FIXTURE, "m" * 8)
    storey = next(s for s in reader.storeys() if reader.spaces(s.storey_id))
    tools = PanelLocationTools(ctx(rules=[]), reader)
    centre = p(0.0, 0.0, storey.elevation_m)
    thick = tools.panel_suggest_location(
        "panel-x",
        "main",
        storey.storey_id,
        centre,
        Dimensions(width_m=0.4, height_m=0.5, depth_m=5.0),
    )
    assert thick.status == "partial" and thick.data is not None and thick.data.candidates == []
    assert thick.issues[-1].code == ErrorCode.PANEL_LOCATION_INVALID
    result = tools.panel_suggest_location(
        "panel-x",
        "main",
        storey.storey_id,
        centre,
        Dimensions(width_m=0.4, height_m=0.5, depth_m=0.08),
        mounting="surface",
    )
    assert result.status == "ok" and result.data is not None and result.data.candidates
    assert result.data.geometry_revision == "m" * 8
    blocked = PanelLocationTools(ctx(params=[]), reader).panel_suggest_location(
        "panel-x",
        "main",
        storey.storey_id,
        centre,
        Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1),
    )
    assert blocked.status == "blocked" and blocked.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
