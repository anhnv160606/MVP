"""F020 — đồ thị đi tuyến trực giao ``engines/routing/graph.py`` (docs/architecture.md §12.3).

Mô hình giả lập 2 tầng; tham số/quy tắc tuyến chỉ là giá trị test (không phải giá trị playbook).
"""

from __future__ import annotations

from dataclasses import replace

import networkx as nx
import pytest

from contracts.common import BBox3, Dimensions, EntityMeta, ErrorCode, Point3
from contracts.panels import Panel, PanelLocation
from contracts.placement import Orientation, PlacedDevice
from contracts.playbook import DesignParameter
from contracts.project import (
    CeilingZone,
    ElementRef,
    Opening,
    Space,
    SpaceGeometry,
    Storey,
    WallFace,
)
from contracts.routing import RiserCandidate
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import (
    ROUTING_PARAMETERS,
    GraphCache,
    RoutingModel,
    axis_parallel,
    build_routing_graph,
    infer_internal_walls,
    inferred_areas,
    segment_hits_box,
)

T1, T2 = "T1" + "0" * 20, "T2" + "0" * 20
A, B, C, D = (f"{k}" + "s" * 21 for k in "ABCD")
W_AB, W_AC, W_S, W_W = "WAB" + "w" * 19, "WAC" + "w" * 19, "WS" + "w" * 20, "WW" + "w" * 20
DOOR, BEAM, COLUMN, CEIL = "DR" + "d" * 20, "BM" + "b" * 20, "CL" + "c" * 20, "CE" + "e" * 20
META = EntityMeta(origin="rule", inputs_fingerprint="0" * 64, updated_in_version=1)

VALUES = {
    "KHOANG_HO_TRAN_M": 0.1,
    "CACH_DAY_SAN_M": 0.15,
    "BUOC_LUOI_TUYEN_M": 0.3,
    "CACH_TUONG_M": 0.1,
    "KHOANG_CACH_VAT_CAN_M": 0.05,
}
RULES = [
    {"vung": "ceiling", "cho_phep": True, "he_so_chi_phi": 1},
    {"vung": "wall_chase", "cho_phep": True, "he_so_chi_phi": 1.5},
    {"vung": "device_entry", "cho_phep": True, "he_so_chi_phi": 1},
    {"vung": "panel_entry", "cho_phep": True, "he_so_chi_phi": 1},
    {"vung": "shaft", "cho_phep": True, "he_so_chi_phi": 1.2},
    {"vung": "space:wc", "cho_phep": True, "he_so_chi_phi": 2},
]


def params(**override: float | None) -> list[DesignParameter]:
    values = {**VALUES, **override}
    return [
        DesignParameter(
            code=code,
            group="tuyen_day",
            value_num=value,
            value_text=None,
            unit="m",
            description=code,
            standard_ref=None,
            verification_status="Cần xác minh",
        )
        for code, value in values.items()
        if value is not None
    ]


def p(x: float, y: float, z: float = 0.0) -> Point3:
    return Point3(x=x, y=y, z=z)


def box(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> BBox3:
    return BBox3(min=p(*lo), max=p(*hi))


def wall(wall_id, start, end, external, z=0.0, thickness=0.1) -> WallFace:
    return WallFace(
        wall_id=wall_id,
        start=p(*start, z),
        end=p(*end, z),
        thickness_m=thickness,
        height_m=3.0,
        is_external=external,
        openings=[],
    )


def rect(x0, y0, x1, y1, z=0.0) -> list[Point3]:
    return [p(x0, y0, z), p(x1, y0, z), p(x1, y1, z), p(x0, y1, z)]


def model(space_types: dict[str, str] | None = None, **kw) -> RoutingModel:
    types = space_types or {}
    storeys = [
        Storey(storey_id=T2, name="T2", elevation_m=3.0, height_m=3.0),
        Storey(storey_id=T1, name="T1", elevation_m=0.0, height_m=3.0),
    ]
    spec = {
        A: (T1, rect(0, 0, 4, 3), 2.7, 3.0, [W_AB, W_AC, W_S]),
        B: (T1, rect(0, 3.1, 4, 6), 2.7, 3.0, [W_AB, W_W]),
        C: (T1, rect(4.1, 0, 7, 3), 2.7, 3.0, [W_AC]),
        D: (T2, rect(0, 0, 4, 6, 3.0), None, 5.8, []),  # không có trần → dự phòng
    }
    walls = {
        W_AB: wall(W_AB, (0, 3.05), (4, 3.05), False),
        W_AC: wall(W_AC, (4.05, 0), (4.05, 3), True),  # cờ ngoài nhưng có phòng hai phía (M23)
        W_S: wall(W_S, (0, -0.05), (4, -0.05), True),
        W_W: wall(W_W, (-0.05, 3.1), (-0.05, 6), True),
    }
    spaces = [
        Space(
            space_id=sid,
            storey_id=storey,
            name=sid[0],
            long_name=None,
            space_type=types.get(sid),
            area_m2=None,
            bbox=box((0, 0, 0), (1, 1, 1)),
        )
        for sid, (storey, *_rest) in spec.items()
    ]
    geometries = {
        sid: SpaceGeometry(
            space_id=sid,
            footprint=footprint,
            floor_z_m=footprint[0].z,
            ceiling_z_m=ceiling,
            slab_above_bottom_z_m=slab,
            walls=[walls[w] for w in wall_ids],
        )
        for sid, (_storey, footprint, ceiling, slab, wall_ids) in spec.items()
    }
    door = Opening(
        element_id=DOOR, kind="door", host_wall_id=W_AB, bbox=box((1.0, 3.0, 0), (1.9, 3.1, 2.1))
    )
    outlet = PlacedDevice(
        device_id="dev-outlet",
        proposed_id="o1",
        ifc_global_id="O" * 22,
        device_type="outlet",
        ifc_class="IfcOutlet",
        space_id=A,
        storey_id=T1,
        host_id=W_S,
        position_m=p(3.0, 0.0, 0.3),
        orientation=Orientation(),
        mounting_height_m=0.3,
        requirement_id=None,
        load_class_id=None,
        terminal_class_id=None,
        p_w=200.0,
        power_factor=0.9,
        requires_supply=True,
        meta=META,
    )
    light = outlet.model_copy(
        update={
            "device_id": "dev-light",
            "device_type": "light",
            "ifc_class": "IfcLightFixture",
            "space_id": B,
            "host_id": CEIL,
            "position_m": p(2.0, 4.5, 2.7),
        }
    )
    panel = Panel(
        panel_id="panel-main",
        name="TĐ-T1",
        role="main",
        storey_id=T1,
        served_storey_ids=[T1, T2],
        phases=["L1"],
        envelope_m=Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1),
        location=PanelLocation(
            space_id=B,
            host_id=W_W,
            position_m=p(0.0, 5.0, 1.5),
            orientation=Orientation(),
            mounting="recessed",
        ),
        meta=META,
    )
    riser = RiserCandidate(
        riser_id="riser-1",
        kind="wall_chase",
        space_id=None,
        host_id=None,
        axis_point_m=p(3.5, 5.5),
        storey_ids=[T1, T2],
        capacity_hint=None,
        score=1.0,
        score_breakdown={},
    )
    base = {
        "model_revision": "m" * 64,
        "storeys": storeys,
        "spaces": spaces,
        "geometries": geometries,
        "openings": {A: [door], B: [door]},
        "devices": [outlet, light],
        "panels": [panel],
        "risers": [riser],
        "layer_hashes": {"devices": "d" * 64, "panels": "p" * 64},
    }
    base.update(kw)
    return RoutingModel(**base)


def build(m: RoutingModel | None = None, rules=None, **param_override):
    return build_routing_graph(
        m or model(), params(**param_override), RULES if rules is None else rules
    )


def space_of(graph: nx.Graph, node) -> str | None:
    return graph.nodes[node].get("space_id")


def test_every_edge_is_axis_parallel_and_panel_reaches_devices():
    result = build()
    graph = result.graph
    assert graph.number_of_edges() > 100
    assert all(axis_parallel(a, b) for a, b in graph.edges)
    assert {z for _a, _b, z in graph.edges(data="zone")} == {
        "ceiling",
        "wall_chase",
        "device_entry",
        "panel_entry",
    }
    panel = result.panel_nodes["panel-main"]
    assert panel == (0.0, 5.0, 1.75)  # đỉnh tủ
    for device_id in ("dev-outlet", "dev-light"):
        assert nx.has_path(graph, panel, result.device_nodes[device_id])
    # thiết bị trên tường đi đứng âm tường; đèn trần nối thẳng tại z_route
    outlet = result.device_nodes["dev-outlet"]
    assert graph.edges[outlet, (3.0, 0.0, 2.8)]["zone"] == "wall_chase"
    light = result.device_nodes["dev-light"]
    assert graph.edges[light, (2.0, 4.5, 2.8)]["zone"] == "device_entry"
    assert graph.edges[panel, (0.0, 5.0, 2.8)]["zone"] == "panel_entry"


def test_crossing_above_door_and_through_shared_wall_flagged_external():
    graph = build().graph
    crossings = sorted(
        (d["host_ids"][0], a, b)
        for a, b, d in graph.edges(data=True)
        if d["kind"] == "wall_crossing"
    )
    assert [c[0] for c in crossings] == sorted([W_AB, W_AC])
    by_wall = {wall_id: (a, b) for wall_id, a, b in crossings}
    a, b = by_wall[W_AB]
    assert a[0] == b[0] == 1.45  # tâm cửa đi
    assert {space_of(graph, a), space_of(graph, b)} == {A, B}
    # M23: W_AC mang IsExternal=True nhưng có phòng A, C hai phía → tường trong, xuyên giữa đoạn
    a, b = by_wall[W_AC]
    assert a[1] == b[1] == 1.5
    assert {space_of(graph, a), space_of(graph, b)} == {A, C}


def test_wall_with_space_on_one_side_keeps_external_flag():
    m = infer_internal_walls(model())
    flags = {w.wall_id: w.is_external for g in m.geometries.values() for w in g.walls}
    assert flags[W_AC] is False and flags[W_AB] is False
    assert flags[W_S] is True and flags[W_W] is True  # chỉ một phía có phòng


def test_unmodeled_gap_and_open_boundary_become_routable():
    """C dời ra x=5..7, không tường: khe 1 m giữa A và C (hành lang không có IfcSpace) được suy ra;
    C nối khe qua biên mở, A nối khe qua tường W_AC."""
    base = model()
    geometries = dict(base.geometries)
    geometries[C] = geometries[C].model_copy(update={"footprint": rect(5.0, 0, 7, 3), "walls": []})
    result = build(replace(base, geometries=geometries))
    graph = result.graph
    inferred = [
        n for n, d in graph.nodes(data=True) if d["kind"] == "grid" and d["space_id"] is None
    ]
    assert inferred and all(4.05 < n[0] < 5.0 for n in inferred)
    kinds = {d["kind"] for _a, _b, d in graph.edges(data=True)}
    assert {"wall_crossing", "open_boundary"} <= kinds
    a_node = next(n for n in graph.nodes if space_of(graph, n) == A)
    c_node = next(n for n in graph.nodes if space_of(graph, n) == C)
    assert nx.has_path(graph, a_node, c_node)
    assert any("không có IfcSpace" in i.message for i in result.issues)


def test_panel_in_corridor_without_ifc_space_is_connected():
    """Tủ sát hộp kỹ thuật ở hành lang mang mã vùng suy ra: nối vào đồ thị theo tọa độ."""
    base = model()
    geometries = dict(base.geometries)
    geometries[C] = geometries[C].model_copy(update={"footprint": rect(5.0, 0, 7, 3), "walls": []})
    main = base.panels[0]
    location = main.location.model_copy(
        update={"space_id": "0" * 22, "position_m": p(4.6, 1.5, 1.5)}
    )
    panels = [main.model_copy(update={"location": location})]
    result = build(replace(base, geometries=geometries, panels=panels))
    outlet = result.device_nodes["dev-outlet"]
    assert nx.has_path(result.graph, result.panel_nodes["panel-main"], outlet)


def test_route_plane_drops_under_beam_when_ceiling_allows():
    beam = ElementRef(
        element_id=BEAM,
        ifc_class="IfcBeam",
        name="Dầm",
        storey_id=T1,
        bbox=box((2.0, -0.1, 2.78), (2.2, 6.1, 2.95)),
    )
    result = build(model(obstacles=[beam]))
    assert result.z_route_m[T1] == pytest.approx(2.73)  # đáy dầm 2,78 − 0,05; trần 2,7
    assert nx.has_path(
        result.graph, result.panel_nodes["panel-main"], result.device_nodes["dev-outlet"]
    )
    assert any("dưới đáy dầm" in i.message for i in result.issues)


def test_no_edge_through_beam_or_column():
    beam = ElementRef(
        element_id=BEAM,
        ifc_class="IfcBeam",
        name="Dầm",
        storey_id=T1,
        bbox=box((2.5, -0.1, 2.65), (2.7, 6.1, 2.95)),  # đáy dầm thấp hơn trần: không đi dưới được
    )
    column = ElementRef(
        element_id=COLUMN,
        ifc_class="IfcColumn",
        name="Cột",
        storey_id=T1,
        bbox=box((0.5, 0.5, 0.0), (0.8, 0.8, 6.0)),
    )
    free = build().graph
    result = build(model(obstacles=[beam, column]))
    graph = result.graph
    clearance = VALUES["KHOANG_CACH_VAT_CAN_M"]
    for ref in (beam, column):
        assert ref.bbox is not None
        lo = (ref.bbox.min.x - clearance, ref.bbox.min.y - clearance, ref.bbox.min.z - clearance)
        hi = (ref.bbox.max.x + clearance, ref.bbox.max.y + clearance, ref.bbox.max.z + clearance)
        assert not any(segment_hits_box(a, b, lo, hi) for a, b in graph.edges)
        assert not any(segment_hits_box(n, n, lo, hi) for n in graph.nodes)
        assert any(segment_hits_box(a, b, lo, hi) for a, b in free.edges)
    assert graph.number_of_edges() < free.number_of_edges()
    # dầm cắt đôi phòng A: ổ cắm phía bên kia dầm không còn tuyến tới tủ
    assert not nx.has_path(
        graph, result.panel_nodes["panel-main"], result.device_nodes["dev-outlet"]
    )


def test_missing_ceiling_falls_back_to_slab_with_geometry_missing():
    result = build()
    assert result.z_route_m[T1] == pytest.approx(2.7 + 0.1)
    assert result.z_route_m[T2] == pytest.approx(5.8 - 0.15)
    missing = [i for i in result.issues if i.code == ErrorCode.GEOMETRY_MISSING.value]
    assert [(i.entity_id, i.severity.value) for i in missing] == [(D, "warning")]
    # tầng không có trần vẫn có lưới đi ngang ở cao độ dự phòng
    assert any(n[2] == 5.65 and space_of(result.graph, n) == D for n in result.graph.nodes)


def test_riser_connects_route_planes_of_consecutive_storeys():
    result = build()
    nodes = result.riser_nodes["riser-1"]
    assert nodes == {T1: (3.5, 5.5, 2.8), T2: (3.5, 5.5, 5.65)}
    edge = result.graph.edges[nodes[T1], nodes[T2]]
    assert edge["zone"] == "wall_chase" and edge["length_m"] == pytest.approx(2.85)
    assert nx.has_path(result.graph, result.panel_nodes["panel-main"], nodes[T2])


def test_weight_is_length_times_zone_and_space_cost():
    graph = build(model(space_types={B: "wc"})).graph
    for a, b, data in graph.edges(data=True):
        zone_cost = {r["vung"]: r["he_so_chi_phi"] for r in RULES}[data["zone"]]
        in_wc = data["space_id"] == B or (
            data["kind"] == "wall_crossing" and B in {space_of(graph, a), space_of(graph, b)}
        )
        expected = data["length_m"] * zone_cost * (2 if in_wc else 1)
        assert data["weight"] == pytest.approx(expected)


def test_forbidden_space_type_has_no_nodes():
    rules = [*RULES, {"vung": "space:kho", "cho_phep": False, "he_so_chi_phi": 1}]
    result = build(model(space_types={C: "kho"}), rules=rules)
    assert not any(space_of(result.graph, n) == C for n in result.graph.nodes)
    assert any(space_of(result.graph, n) == A for n in result.graph.nodes)


def test_revision_is_deterministic():
    first, second = build(), build()
    assert first.revision == second.revision
    assert len(first.revision) == 64
    assert sorted(first.graph.edges) == sorted(second.graph.edges)
    m = model()
    shuffled = model(
        spaces=list(reversed(m.spaces)),
        devices=list(reversed(m.devices)),
        storeys=list(reversed(m.storeys)),
    )
    again = build(shuffled)
    assert again.revision == first.revision
    assert sorted(again.graph.edges(data="weight")) == sorted(first.graph.edges(data="weight"))
    assert build(BUOC_LUOI_TUYEN_M=0.25).revision != first.revision
    assert build(model(layer_hashes={"devices": "e" * 64})).revision != first.revision
    assert build(model(model_revision="n" * 64)).revision != first.revision


def test_cache_reuses_graph_by_revision():
    cache = GraphCache(max_entries=1)
    first = build_routing_graph(model(), params(), RULES, cache=cache)
    assert build_routing_graph(model(), params(), RULES, cache=cache) is first
    other = build_routing_graph(model(), params(BUOC_LUOI_TUYEN_M=0.5), RULES, cache=cache)
    assert other is not first and len(cache) == 1


def test_missing_parameter_blocks_with_playbook_missing_data():
    with pytest.raises(PlaybookBlocked) as error:
        build(CACH_TUONG_M=None, BUOC_LUOI_TUYEN_M=0)
    assert {m.entity_id for m in error.value.missing} == {"CACH_TUONG_M", "BUOC_LUOI_TUYEN_M"}
    assert set(ROUTING_PARAMETERS) >= {m.entity_id for m in error.value.missing}


def test_missing_zone_cost_blocks():
    rules = [r for r in RULES if r["vung"] != "wall_chase"]
    with pytest.raises(PlaybookBlocked) as error:
        build(rules=rules)
    assert [(m.entity_id, m.field) for m in error.value.missing] == [
        ("wall_chase", "he_so_chi_phi")
    ]


def test_device_under_window_detours_along_its_wall():
    """M23: ổ cắm dưới cửa sổ — đoạn đứng lên mặt phẳng xuyên cửa sổ → đi ngang âm tường tới đường
    lưới gần nhất còn thông rồi mới lên."""
    window = Opening(
        element_id="WN" + "n" * 20,
        kind="window",
        host_wall_id=W_S,
        bbox=box((2.5, -0.1, 0.9), (3.5, 0.0, 2.1)),
    )
    result = build(model(openings={A: [window], B: []}))
    graph = result.graph
    outlet = result.device_nodes["dev-outlet"]
    assert not graph.has_edge(outlet, (3.0, 0.0, 2.8))  # đi thẳng lên bị cửa sổ chặn
    detours = [(a, b) for a, b, d in graph.edges(data=True) if d["kind"] == "device_detour"]
    assert detours and all(outlet in (a, b) for a, b in detours)
    for a, b in detours:
        side = b if a == outlet else a
        assert not 2.5 - 0.05 < side[0] < 3.5 + 0.05 and side[2] == outlet[2]
    assert nx.has_path(graph, result.panel_nodes["panel-main"], outlet)


def test_device_beside_column_exports_exempt_spans():
    """Ổ cắm nằm trong khoảng cách an toàn của cột: cạnh nối thiết bị được miễn và đồ thị nêu đúng
    các cạnh đó để ``routing_validate`` không báo nhầm; cột ở nơi khác không có miễn trừ."""
    near = ElementRef(
        element_id=COLUMN,
        ifc_class="IfcColumn",
        name="Cột",
        storey_id=T1,
        bbox=box((2.9, -0.235, 0.0), (3.1, -0.015, 6.0)),  # mặt cột cách ổ cắm (3; 0) 15 mm
    )
    far = ElementRef(
        element_id="CL2" + "c" * 19,
        ifc_class="IfcColumn",
        name="Cột",
        storey_id=T1,
        bbox=box((0.5, 0.5, 0.0), (0.8, 0.8, 6.0)),
    )
    result = build(model(obstacles=[near, far]))
    outlet = result.device_nodes["dev-outlet"]
    boxes = {oid: (lo, hi) for lo, hi, oid in result.obstacles}
    hit = {
        (min(a, b), max(a, b), oid)
        for a, b in result.graph.edges
        for oid, (lo, hi) in boxes.items()
        if segment_hits_box(a, b, lo, hi)
    }
    assert hit and set(result.exempt_spans) == hit
    assert {oid for _a, _b, oid in hit} == {COLUMN}
    assert all(outlet in (a, b) for a, b, _oid in hit)
    assert build(model(obstacles=[far])).exempt_spans == []


def test_double_wall_between_rooms_is_crossed_through_both_walls():
    """M23: mỗi phòng một tường riêng, hai tường song song sát nhau (tường kép) → cạnh xuyên qua cả
    hai, host_ids ghi đủ hai tường."""
    own = "WC2" + "w" * 19
    base = model()
    geometries = dict(base.geometries)
    geometries[C] = geometries[C].model_copy(
        update={"footprint": rect(4.2, 0, 7, 3), "walls": [wall(own, (4.15, 0), (4.15, 3), True)]}
    )
    graph = build(replace(base, geometries=geometries)).graph
    crossing = [
        (a, b, d)
        for a, b, d in graph.edges(data=True)
        if d["kind"] == "wall_crossing" and {space_of(graph, a), space_of(graph, b)} == {A, C}
    ]
    assert len(crossing) == 1
    a, b, data = crossing[0]
    assert sorted(data["host_ids"]) == sorted([W_AC, own])
    assert a[1] == b[1] and abs(a[0] - b[0]) > 0.2  # xuyên cả bề dày tường kép


# --- M24: thông tầng ---------------------------------------------------------------------------


def with_void(m: RoutingModel, space_id: str, x0, y0, x1, y1, bottom=5.8) -> RoutingModel:
    """Phần (x0..x1 × y0..y1) của phòng tầng 1 thông lên tầng 2."""
    zone = CeilingZone(
        kind="thong_tang",
        outline=rect(x0, y0, x1, y1, bottom),
        area_m2=(x1 - x0) * (y1 - y0),
        bottom_z_m=bottom,
        host_id=None,
    )
    geometries = dict(m.geometries)
    geometries[space_id] = geometries[space_id].model_copy(update={"ceiling_zones": [zone]})
    return replace(m, geometries=geometries)


WALL_RULE = {"vung": "wall_horizontal", "cho_phep": True, "he_so_chi_phi": 2}


def test_no_edge_crosses_the_void_but_wall_run_is_embedded():
    m = with_void(model(), A, 0, 0, 2.6, 3)
    result = build(m, rules=[*RULES, WALL_RULE])
    graph = result.graph
    assert result.voids and result.voids[0].space_id == A
    inside_wall_runs = 0
    for a, b, data in graph.edges(data=True):
        assert all(v.crossed_m(a, b) <= 0.001 for v in result.voids)
        if a[2] == b[2] and max(a[0], b[0]) < 2.6 and max(a[1], b[1]) < 3:
            assert data["zone"] in ("wall_horizontal", "device_entry", "panel_entry")
            if data["zone"] == "wall_horizontal":
                inside_wall_runs += 1
                assert data["host_ids"]
    assert inside_wall_runs
    # tủ ở phòng B vẫn tới được ổ cắm phòng A bằng đường vòng
    assert nx.has_path(graph, result.panel_nodes["panel-main"], result.device_nodes["dev-outlet"])


def test_narrow_passage_beside_the_void_stays_connected():
    """Lối 11 cm giữa mép thông tầng và tường: chỉ cách phía tường, không cắt đôi hành lang."""
    m = with_void(model(), A, 0, 1.2, 3.89, 3)
    outline = [(0, 0), (4, 0), (4, 6), (0, 6), (0, 3), (3.89, 3), (3.89, 1.2), (0, 1.2)]
    m.geometries[D] = m.geometries[D].model_copy(  # type: ignore[index]
        update={"footprint": [p(x, y, 3.0) for x, y in outline]}
    )
    result = build(m, rules=[*RULES, WALL_RULE])
    graph, z = result.graph, result.z_route_m[T2]
    plane = [n for n in graph if n[2] == z]
    south = min(plane, key=lambda n: (n[0] + n[1], n))
    north = max(plane, key=lambda n: (n[1] - n[0], n))
    assert south[1] < 1.2 and north[1] > 3
    path = nx.shortest_path(graph.subgraph(plane), south, north, weight="weight")
    assert any(1.2 < n[1] < 3 or n[0] >= 3.89 for n in path)
    assert all(v.crossed_m(a, b) <= 0.001 for v in result.voids for a, b in graph.edges)
    assert all(n[0] <= 3.9 for n in plane)  # vẫn cách tường CACH_TUONG_M


def test_void_wall_run_needs_playbook_cost():
    with pytest.raises(PlaybookBlocked) as error:
        build(with_void(model(), A, 0, 0, 2.6, 3))
    assert [x.entity_id for x in error.value.missing] == ["wall_horizontal"]


def test_void_is_not_floor_of_the_storey_above():
    base = model()
    geometries = {k: v for k, v in base.geometries.items() if k != D}
    d2 = D[:-1] + "2"
    # tầng 2 chỉ có phòng x=2..4; phần còn lại nằm trên phòng A, B nên được suy ra là có sàn
    geometries[d2] = base.geometries[D].model_copy(
        update={
            "space_id": d2,
            "footprint": [
                p(0, 3.1, 3),
                p(4, 3.1, 3),
                p(4, 0, 3),
                p(3, 0, 3),
                p(3, 2, 3),
                p(0, 2, 3),
            ],
        }  # fmt: skip
    )
    spaces = [s if s.space_id != D else s.model_copy(update={"space_id": d2}) for s in base.spaces]
    m = replace(base, geometries=geometries, spaces=spaces, risers=[])
    upper = next(s for s in m.storeys if s.storey_id == T2)

    def area(which: RoutingModel) -> float:
        above = [s for s in which.spaces if s.storey_id == T2]
        below = [s for s in which.spaces if s.storey_id == T1]
        found = inferred_areas(which.geometries, upper, above, below, 3.0)
        return sum(a.polygon.area for a in found)

    assert area(m) > 1.0
    assert area(with_void(m, A, 0, 0, 3, 3)) == 0
