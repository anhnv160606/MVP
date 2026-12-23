"""F021 — ứng viên trục đứng (``engines/routing/risers.py``) và tuyến feeder
(``engines/routing/router.py``), docs/architecture.md §12.4.

Mô hình giả lập 2 tầng chồng thẳng; tham số/quy tắc tuyến chỉ là giá trị test.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from contracts.common import Dimensions, ErrorCode
from contracts.panels import Feeder, Panel, PanelLocation
from contracts.placement import Orientation
from contracts.playbook import DesignParameter
from contracts.project import CeilingZone, ElementRef, Space, SpaceGeometry, Storey
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import RoutingModel, axis_parallel, build_routing_graph
from engines.routing.risers import check_riser_point, list_riser_candidates, riser_zone
from engines.routing.router import (
    riser_containment_id,
    route_feeders,
    shared_containments,
)
from tests.unit.engines.test_routing_graph import META, RULES, box, p, params, rect, wall

T1, T2 = "T1" + "0" * 20, "T2" + "0" * 20
ALLOWANCE = {"DU_PHONG_DAU_TU_M": 0.5, "DU_PHONG_CHIEU_DAI_PCT": 5.0}


def sid(name: str, storey: str) -> str:
    return (name + storey[:2]).ljust(22, "s")


def wid(name: str, storey: str) -> str:
    return (name + storey[:2]).ljust(22, "w")


def all_params(**override: float | None) -> list[DesignParameter]:
    extra = [
        DesignParameter(
            code=code,
            group="du_phong",
            value_num=value,
            value_text=None,
            unit=None,
            description=code,
            standard_ref=None,
            verification_status="Cần xác minh",
        )
        for code, value in {**ALLOWANCE, **override}.items()
        if value is not None
    ]
    return [*params(), *extra]


def panel(panel_id: str, storey: str, x: float, y: float, role: str = "storey") -> Panel:
    z = 1.5 if storey == T1 else 4.5
    return Panel(
        panel_id=panel_id,
        name=panel_id,
        role=role,  # type: ignore[arg-type]
        storey_id=storey,
        served_storey_ids=[storey],
        phases=["L1"],
        envelope_m=Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1),
        location=PanelLocation(
            space_id=sid("R1" if x < 4 else ("R3" if x > 7.1 else "R2"), storey),
            host_id=wid("WX", storey),
            position_m=p(x, y, z),
            orientation=Orientation(),
            mounting="recessed",
        ),
        meta=META,
    )


def feeder(feeder_id: str, up: str | None, down: str) -> Feeder:
    return Feeder(
        feeder_id=feeder_id,
        name=feeder_id,
        upstream_panel_id=up,
        downstream_panel_id=down,
        phases=["L1"],
        p_installed_w=1000.0,
        simultaneity_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        meta=META,
    )


MAIN = panel("panel-main", T1, 0.0, 2.0, role="main")
T2A = panel("panel-t2a", T2, 0.0, 2.0)
T2B = panel("panel-t2b", T2, 7.0, 2.0)
SUB1 = panel("panel-sub1", T1, 7.0, 2.0)
ISOLATED = panel("panel-r3", T1, 12.0, 2.0)


def model(storeys: tuple[str, ...] = (T1, T2), panels=None, **kw) -> RoutingModel:
    """Mỗi tầng: R1 (0..4 × 0..4), R2 (4.1..7 × 0..4) cách bởi tường trong WM; hộp kỹ thuật S
    (0..1 × 4.1..5) và cầu thang ST (1.1..4 × 4.1..6) phía trên R1 (tường trong WS, WT);
    R3 (10.5..12 × 0..4) cách R2 3,5 m (> UNMODELED_GAP_M), tường riêng WE3 (không nối)."""
    rows = [
        Storey(storey_id=T1, name="T1", elevation_m=0.0, height_m=3.0),
        Storey(storey_id=T2, name="T2", elevation_m=3.0, height_m=3.0),
    ]
    spaces: list[Space] = []
    geometries: dict[str, SpaceGeometry] = {}
    for storey in storeys:
        z = 0.0 if storey == T1 else 3.0
        walls = {
            "WM": wall(wid("WM", storey), (4.05, 0), (4.05, 4), False, z),
            "WS": wall(wid("WS", storey), (0, 4.05), (1, 4.05), False, z),
            "WT": wall(wid("WT", storey), (1.1, 4.05), (4, 4.05), False, z),
            "WE": wall(wid("WE", storey), (7.15, 0), (7.15, 4), True, z),
            "WE3": wall(wid("WE3", storey), (10.45, 0), (10.45, 4), True, z),
        }
        spec = {
            "R1": (rect(0, 0, 4, 4, z), None, ["WM", "WS", "WT"]),
            "R2": (rect(4.1, 0, 7, 4, z), None, ["WM", "WE"]),
            "R3": (rect(10.5, 0, 12, 4, z), None, ["WE3"]),
            "S": (rect(0, 4.1, 1, 5, z), "hop_ky_thuat", ["WS"]),
            "ST": (rect(1.1, 4.1, 4, 6, z), "cau_thang", ["WT"]),
        }
        for name, (footprint, space_type, wall_names) in spec.items():
            space_id = sid(name, storey)
            spaces.append(
                Space(
                    space_id=space_id,
                    storey_id=storey,
                    name=name,
                    long_name=None,
                    space_type=space_type,
                    area_m2=None,
                    bbox=box((0, 0, z), (1, 1, z + 3)),
                )
            )
            geometries[space_id] = SpaceGeometry(
                space_id=space_id,
                footprint=footprint,
                floor_z_m=z,
                ceiling_z_m=z + 2.7,
                slab_above_bottom_z_m=z + 3.0,
                walls=[walls[w] for w in wall_names],
            )
    base = {
        "model_revision": "m" * 64,
        "storeys": [s for s in rows if s.storey_id in storeys],
        "spaces": spaces,
        "geometries": geometries,
        "panels": [MAIN, T2A, T2B, SUB1, ISOLATED] if panels is None else panels,
        "layer_hashes": {"panels": "p" * 64},
    }
    base.update(kw)
    return RoutingModel(**base)


def candidates(m: RoutingModel | None = None, rules=None, max_candidates=None):
    return list_riser_candidates(
        m or model(), all_params(), RULES if rules is None else rules, max_candidates
    )


def shaft():
    found, _issues = candidates()
    return next(c for c in found if c.kind == "shaft_space")


def graph_with(riser, m: RoutingModel | None = None):
    m = m or model()
    m.risers = [riser]
    return build_routing_graph(m, all_params(), RULES)


# --- ứng viên trục ---------------------------------------------------------------------------


def test_candidates_cover_shaft_stair_wall_and_stacked_walls():
    found, issues = candidates()
    assert issues == []
    kinds = {(c.kind, c.host_id or c.space_id) for c in found}
    assert ("shaft_space", sid("S", T1)) in kinds
    assert ("stair_wall", wid("WT", T1)) in kinds
    assert {h for k, h in kinds if k == "wall_chase"} == {wid(w, T1) for w in ("WM", "WS", "WT")}
    assert all(c.storey_ids == [T1, T2] for c in found)
    # một trục cho hộp kỹ thuật chồng hai tầng (không lặp cho S của T2)
    assert sum(c.kind == "shaft_space" for c in found) == 1
    s = shaft()
    assert (s.axis_point_m.x, s.axis_point_m.y) == (0.5, 4.55)
    scores = [c.score for c in found]
    assert scores == sorted(scores)
    again, _ = candidates()
    assert [c.riser_id for c in again] == [c.riser_id for c in found]  # id tất định
    assert len(candidates(max_candidates=2)[0]) == 2


def test_wall_candidate_axis_sits_inside_routable_room_beside_wall():
    found, _ = candidates()
    stair = next(c for c in found if c.kind == "stair_wall")
    # tường WT y=4.05 dày 0,1: trục lệch 0,05 + CACH_TUONG_M + 1 mm vào phía cầu thang
    assert stair.axis_point_m.y == pytest.approx(4.05 + 0.05 + 0.1 + 0.001, abs=1e-3)
    assert stair.axis_point_m.x == pytest.approx(2.55)
    graph = graph_with(stair)
    nodes = graph.riser_nodes[stair.riser_id]
    assert set(nodes) == {T1, T2}
    assert graph.graph.has_edge(nodes[T1], nodes[T2])
    assert graph.graph.edges[nodes[T1], nodes[T2]]["zone"] == riser_zone("stair_wall")


def test_score_is_panel_distance_plus_rule_penalty():
    s = shaft()
    expected = sum(
        abs(pn.location.position_m.x - 0.5) + abs(pn.location.position_m.y - 4.55)
        for pn in (MAIN, T2A, T2B, SUB1, ISOLATED)
    )
    shaft_cost = next(r["he_so_chi_phi"] for r in RULES if r["vung"] == "shaft")
    assert s.score_breakdown["panel_distance_m"] == pytest.approx(expected, abs=1e-3)
    assert s.score_breakdown["rule_penalty"] == pytest.approx(3.0 * shaft_cost)
    assert s.score == pytest.approx(expected + 3.0 * shaft_cost, abs=1e-3)
    assert s.score_breakdown["uncovered_panel_storeys"] == 0


def test_single_storey_has_no_candidate_and_missing_zone_cost_blocks():
    found, issues = candidates(model(storeys=(T1,), panels=[MAIN, SUB1]))
    assert found == []
    assert [i.code for i in issues] == [ErrorCode.NO_ROUTE.value]
    with pytest.raises(PlaybookBlocked) as error:
        candidates(rules=[r for r in RULES if r["vung"] != "shaft"])
    assert {(m.entity_type, m.entity_id) for m in error.value.missing} == {
        ("routing_rule", "shaft")
    }


# --- tuyến feeder ----------------------------------------------------------------------------


def continuous(route) -> bool:
    segs = route.segments
    return all(a.end == b.start for a, b in zip(segs, segs[1:], strict=False))


def test_feeders_through_same_riser_share_one_containment():
    s = shaft()
    graph = graph_with(s)
    feeders = [
        feeder("f-t2a", MAIN.panel_id, T2A.panel_id),
        feeder("f-t2b", MAIN.panel_id, T2B.panel_id),
    ]
    routes, runs, issues = route_feeders(graph, s, feeders, all_params())
    assert issues == []
    assert [r.owner_id for r in routes] == ["f-t2a", "f-t2b"]
    by_id = {c.containment_id: c for c in runs}
    shared = riser_containment_id(s.riser_id)
    for route in routes:
        assert route.riser_id == s.riser_id
        assert route.from_panel_id == MAIN.panel_id and route.stops == [
            route.owner_id.replace("f-", "panel-")
        ]
        assert continuous(route)
        assert all(
            axis_parallel(tuple(x.start.model_dump().values()), tuple(x.end.model_dump().values()))
            for x in route.segments
        )
        shaft_segments = [x for x in route.segments if x.zone == "shaft"]
        assert shaft_segments and all(x.containment_id == shared for x in shaft_segments)
        assert shaft_segments[0].length_m == pytest.approx(3.0)  # z_route T1 2,8 → T2 5,8
        # F023: phần ngoài trục là ống riêng (conduit) của đúng feeder này, có ContainmentRun
        others = {x.containment_id for x in route.segments if x.zone != "shaft"}
        assert others and all(
            by_id[c].kind == "conduit" and by_id[c].route_ids == [route.route_id] for c in others
        )
        geo = sum(x.length_m for x in route.segments)
        assert route.length_geometric_m == pytest.approx(geo, abs=1e-3)
        assert route.length_allowance_m == pytest.approx(2 * 0.5 + geo * 0.05, abs=1e-3)
        assert route.length_total_m == pytest.approx(geo + route.length_allowance_m, abs=1e-3)
        assert route.segments[0].zone == "panel_entry"
        assert route.segments[-1].zone == "panel_entry"
    assert shared_containments(routes)[shared] == [r.route_id for r in routes]
    assert by_id[shared].kind == "trunking" and by_id[shared].route_ids == sorted(
        r.route_id for r in routes
    )
    assert set(by_id) == {x.containment_id for r in routes for x in r.segments}
    # chạy lại tất định
    again, _, _ = route_feeders(graph, s, list(reversed(feeders)), all_params())
    assert [r.model_dump() for r in again] == [r.model_dump() for r in routes]


def test_same_storey_feeder_goes_direct_without_riser():
    s = shaft()
    routes, _runs, issues = route_feeders(
        graph_with(s), s, [feeder("f-sub", MAIN.panel_id, SUB1.panel_id)], all_params()
    )
    assert issues == []
    (route,) = routes
    assert route.riser_id is None
    assert all(x.zone != "shaft" for x in route.segments)
    assert any(wid("WM", T1) in x.host_ids for x in route.segments)  # xuyên tường trong WM


def test_unreachable_panel_gives_no_route_and_others_still_routed():
    s = shaft()
    graph = graph_with(s)
    feeders = [
        feeder("f-iso", MAIN.panel_id, ISOLATED.panel_id),  # sau tường ngoài
        feeder("f-t2a", MAIN.panel_id, T2A.panel_id),
        feeder("f-src", None, MAIN.panel_id),  # từ điểm đấu nối nguồn
    ]
    routes, _runs, issues = route_feeders(graph, s, feeders, all_params())
    assert [r.owner_id for r in routes] == ["f-t2a"]
    by_id = {i.entity_id: i for i in issues}
    assert by_id["f-iso"].code == ErrorCode.NO_ROUTE.value
    assert by_id["f-iso"].severity == "error"
    assert by_id["f-src"].code == ErrorCode.NO_ROUTE.value
    assert by_id["f-src"].severity == "warning"


def test_riser_not_reaching_storey_or_no_riser_gives_no_route():
    s = shaft()
    graph = graph_with(s)
    short = s.model_copy(update={"riser_id": "other"})  # không có nút trục trong đồ thị
    f = feeder("f-t2a", MAIN.panel_id, T2A.panel_id)
    for riser in (short, None):
        routes, _runs, issues = route_feeders(graph, riser, [f], all_params())
        assert routes == []
        assert [i.code for i in issues] == [ErrorCode.NO_ROUTE.value]


def test_missing_allowance_parameter_blocks():
    s = shaft()
    graph = graph_with(s)
    with pytest.raises(PlaybookBlocked) as error:
        route_feeders(
            graph,
            s,
            [feeder("f-t2a", MAIN.panel_id, T2A.panel_id)],
            all_params(DU_PHONG_CHIEU_DAI_PCT=None),
        )
    assert [m.entity_id for m in error.value.missing] == ["DU_PHONG_CHIEU_DAI_PCT"]


def test_wall_candidate_axis_moves_out_of_beam_footprint():
    """M23: dầm chạy dọc tường WM → điểm trục sát tường nằm dưới dầm; trục dời ra khỏi hình chiếu
    dầm (cộng khoảng cách vật cản) để đoạn đứng giữa hai tầng không xuyên dầm."""
    plain = next(c for c in candidates()[0] if c.host_id == wid("WM", T1))
    beam = ElementRef(
        element_id="BMwm" + "b" * 18,
        ifc_class="IfcBeam",
        name="Dầm",
        storey_id=T1,
        bbox=box((3.85, -0.1, 2.85), (4.25, 4.1, 3.0)),
    )
    found, _ = candidates(model(obstacles=[beam]))
    moved = next(c for c in found if c.host_id == wid("WM", T1))
    clearance = 0.05
    x = moved.axis_point_m.x
    assert 3.85 - clearance <= plain.axis_point_m.x <= 4.25 + clearance  # trước: dưới dầm
    assert not 3.85 - clearance <= x <= 4.25 + clearance
    graph = graph_with(moved, model(obstacles=[beam]))
    nodes = graph.riser_nodes[moved.riser_id]
    assert graph.graph.has_edge(nodes[T1], nodes[T2])  # đoạn đứng không bị dầm chặn


# --- M24 ---------------------------------------------------------------------------------------


def check(x: float, y: float, m: RoutingModel | None = None):
    return check_riser_point(m or model(), all_params(), RULES, x, y)


def without_space(m: RoutingModel, *space_ids: str) -> RoutingModel:
    m.spaces = [s for s in m.spaces if s.space_id not in space_ids]
    m.geometries = {k: v for k, v in m.geometries.items() if k not in space_ids}
    return m


def test_candidate_found_beside_wall_when_upper_room_has_no_ifcspace():
    """Phòng R1 tầng trên thiếu IfcSpace nhưng có sàn (phòng tầng dưới): tường WM vẫn là ứng viên,
    dù IFC ghi nhầm là tường ngoài."""
    m = without_space(model(), sid("R1", T2))
    for space_id, geometry in list(m.geometries.items()):
        walls = [
            w.model_copy(update={"is_external": True}) if w.wall_id == wid("WM", T2) else w
            for w in geometry.walls
        ]
        m.geometries[space_id] = geometry.model_copy(update={"walls": walls})
    found, _ = candidates(m)
    hosts = {c.host_id for c in found}
    assert wid("WM", T1) in hosts
    assert check(3.0, 2.0, m).fits  # trong vùng suy ra của tầng trên


def test_no_candidate_beside_external_wall_but_engineer_may_place_there():
    found, _ = candidates()
    assert wid("WE", T1) not in {c.host_id for c in found}
    result = check(6.95, 2.0)
    assert result.fits and result.riser is not None
    assert result.riser.kind == "engineer" and result.riser.host_id == wid("WE", T1)
    assert result.riser.storey_ids == [T1, T2] and result.warnings == []


def test_engineer_point_in_wall_is_moved_beside_it_and_routes():
    result = check(4.05, 2.0)  # giữa tường WM
    assert result.fits and result.riser is not None and 0 < result.moved_m <= 0.6
    x = result.riser.axis_point_m.x
    assert x < 4.0 or x > 4.1
    graph = graph_with(result.riser)
    routes, _runs, issues = route_feeders(
        graph, result.riser, [feeder("f-a", MAIN.panel_id, T2A.panel_id)], all_params()
    )
    assert issues == [] and routes[0].riser_id == result.riser.riser_id and continuous(routes[0])


def test_engineer_point_in_shaft_uses_shaft_zone():
    result = check(0.5, 4.5)
    assert result.riser is not None and result.riser.space_id == sid("S", T1)
    nodes = (graph := graph_with(result.riser)).riser_nodes[result.riser.riser_id]
    assert graph.graph.edges[nodes[T1], nodes[T2]]["zone"] == "shaft"


def test_engineer_point_rejected_without_floor_beam_or_second_storey():
    outside = check(8.8, 2.0)
    assert not outside.fits and outside.riser is None
    assert outside.problem is not None and outside.problem.reason == "no_floor"
    assert outside.problem.storey_id == T1
    slab_beam = ElementRef(
        element_id="BMbig" + "b" * 17,
        ifc_class="IfcBeam",
        name="Dầm",
        storey_id=T1,
        bbox=box((-1, -1, 2.8), (13, 7, 3.0)),
    )
    blocked = check(2.0, 2.0, model(obstacles=[slab_beam]))
    assert blocked.problem is not None and blocked.problem.reason == "blocked"
    single = check(2.0, 2.0, model(panels=[MAIN, SUB1]))
    assert single.problem is not None and single.problem.reason == "single_storey"


def test_engineer_point_warns_in_toilet_and_away_from_walls():
    m = model()
    m.spaces = [
        s.model_copy(update={"space_type": "nha_ve_sinh"}) if s.space_id == sid("R1", T2) else s
        for s in m.spaces
    ]
    result = check(2.0, 2.0, m)
    assert result.fits and len(result.warnings) == 2
    assert "nhà vệ sinh" in result.warnings[0] and "hộp che" in result.warnings[1]


def test_engineer_point_and_candidates_avoid_the_void():
    """R1 tầng 1 thông lên tầng 2: phòng R1 tầng 2 dù có vẽ trong IFC cũng không có sàn ở đó."""
    m = model()
    r1 = sid("R1", T1)
    zone = CeilingZone(
        kind="thong_tang", outline=rect(0, 0, 4, 4, 5.7), area_m2=16.0, bottom_z_m=5.7, host_id=None
    )
    m.geometries[r1] = m.geometries[r1].model_copy(update={"ceiling_zones": [zone]})
    result = check(2.0, 2.0, m)
    assert not result.fits and result.problem is not None
    assert result.problem.reason == "no_floor" and "thông tầng" in result.problem.message
    assert all(c.axis_point_m.x > 4 or c.axis_point_m.y > 4 for c in candidates(m)[0])


@pytest.mark.parametrize("owner", ["shaft", "room"])
def test_shaft_with_slab_opening_is_not_a_void(owner):
    """Lỗ sàn trong hộp kỹ thuật: ghi ở chính hộp, hoặc ở phòng bao quanh hộp."""
    m = model()
    r1 = [sid("R1", T1), sid("R1", T2)]
    hole = CeilingZone(
        kind="thong_tang", outline=rect(0, 0, 4, 4, 5.7), area_m2=16.0, bottom_z_m=5.7, host_id=None
    )
    m.spaces = [
        s.model_copy(update={"space_type": "hop_ky_thuat"}) if s.space_id in r1 else s
        for s in m.spaces
    ]
    key = r1[0] if owner == "shaft" else sid("R2", T1)
    m.geometries[key] = m.geometries[key].model_copy(update={"ceiling_zones": [hole]})
    found = next(c for c in candidates(m)[0] if c.kind == "shaft_space")
    result = check(found.axis_point_m.x, found.axis_point_m.y, m)
    assert result.fits and result.riser is not None
    graph = build_routing_graph(replace(m, risers=[found]), all_params(), RULES)
    nodes = graph.riser_nodes[found.riser_id]
    assert graph.voids == []
    assert graph.graph.edges[nodes[T1], nodes[T2]]["zone"] == "shaft"
