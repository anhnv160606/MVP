"""F022 — tuyến mạch nhánh (``engines/routing/router.py`` ``route_circuits``) và gán ống/máng
(``engines/routing/containment_paths.py``), docs/architecture.md §12.4.

Mô hình giả lập một tầng: phòng R (0..8 × 0..6, trần 2,7) và phòng X (8.1..10 × 0..6) sau tường
ngoài (không nối). Tham số/quy tắc tuyến chỉ là giá trị test.
"""

from __future__ import annotations

import pytest

from contracts.common import Dimensions, ErrorCode
from contracts.panels import Circuit, Panel, PanelLocation
from contracts.placement import Orientation, PlacedDevice
from contracts.playbook import DesignParameter
from contracts.project import Space, SpaceGeometry, Storey
from engines.circuits.common import PlaybookBlocked
from engines.routing.containment_paths import compact
from engines.routing.graph import RoutingModel, axis_parallel, build_routing_graph
from engines.routing.router import route_circuits, route_id
from tests.unit.engines.test_routing_graph import META, RULES, box, p, params, rect, wall

T1 = "T1" + "0" * 20
R, X = "R" + "s" * 21, "X" + "s" * 21
WN, WS, WW, WE, CEIL, WX = ("W" + k + "w" * 20 for k in "NSWECX")
VALUES = {
    "DU_PHONG_DAU_TU_M": 0.5,
    "DU_PHONG_DAU_THIET_BI_M": 0.3,
    "DU_PHONG_CHIEU_DAI_PCT": 5.0,
    "SO_MACH_TOI_THIEU_DUNG_MANG": 4,
}
Z_ROUTE = 2.8  # trần 2,7 + KHOANG_HO_TRAN_M 0,1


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
        for code, value in {**VALUES, **override}.items()
        if value is not None
    ]
    return [*params(), *extra]


def device(device_id: str, kind: str, x: float, y: float, z: float, **kw) -> PlacedDevice:
    host = kw.pop("host", WS if y == 0.1 else (WN if y == 5.9 else CEIL))
    return PlacedDevice(
        device_id=device_id,
        proposed_id=device_id,
        ifc_global_id=device_id.replace("-", "_").ljust(22, "g")[:22],
        device_type=kind,  # type: ignore[arg-type]
        ifc_class={"light": "IfcLightFixture", "switch": "IfcSwitchingDevice"}.get(
            kind, "IfcOutlet"
        ),
        space_id=kw.pop("space", R),
        storey_id=T1,
        host_id=host,
        position_m=p(x, y, z),
        orientation=Orientation(),
        mounting_height_m=z,
        requirement_id=None,
        load_class_id=None,
        terminal_class_id=None,
        p_w=None if kind == "switch" else 100.0,
        power_factor=None,
        requires_supply=kind != "switch",
        meta=META,
        **kw,
    )


PANEL = Panel(
    panel_id="panel-t1",
    name="TĐ-T1",
    role="main",
    storey_id=T1,
    served_storey_ids=[T1],
    phases=["L1"],
    envelope_m=Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1),
    location=PanelLocation(
        space_id=R,
        host_id=WW,
        position_m=p(0.1, 3.1, 1.5),
        orientation=Orientation(),
        mounting="recessed",
    ),
    meta=META,
)

# đèn trần + công tắc tường; ổ cắm tường nam (y=0,1) và tường bắc (y=5,9)
SWITCH = device("sw-1", "switch", 7.6, 5.9, 1.3, controls_device_ids=["light-a", "light-b"])
LIGHTS = [
    device("light-a", "light", 6.1, 3.1, 2.7),
    device("light-b", "light", 4.0, 3.1, 2.7),
    device("light-c", "light", 1.0, 1.0, 2.7),  # không do sw-1 điều khiển, gần tủ
]
OUTLETS = [device(f"out-{i}", "outlet", x, 0.1, 0.3) for i, x in enumerate((1.6, 3.1, 4.6, 6.1))]
FAR = [device(f"far-{i}", "outlet", 7.0, 5.9, 0.3 + 0.1 * i) for i in range(5)]
ISOLATED = device("out-x", "outlet", 12.5, 0.1, 0.3, space=X, host=WX)
DEVICES = [SWITCH, *LIGHTS, *OUTLETS, *FAR, ISOLATED]


def circuit(circuit_id: str, device_ids: list[str], kind: str = "socket") -> Circuit:
    return Circuit(
        circuit_id=circuit_id,
        panel_id=PANEL.panel_id,
        name=circuit_id,
        number=1,
        kind=kind,  # type: ignore[arg-type]
        circuit_group=kind,
        device_ids=device_ids,
        phases=["L1"],
        p_installed_w=None,
        demand_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        rcd_group_id=None,
        dedicated=kind == "dedicated",
        meta=META,
    )


def model(devices=None) -> RoutingModel:
    walls = {
        WN: wall(WN, (0, 6.05), (8, 6.05), True),
        WS: wall(WS, (0, -0.05), (10, -0.05), True),
        WW: wall(WW, (-0.05, 0), (-0.05, 6), True),
        WE: wall(WE, (8.05, 0), (8.05, 6), True),
        WX: wall(WX, (11.45, 0), (11.45, 6), True),
    }
    # X cô lập: cách R 3,5 m (> UNMODELED_GAP_M), tường riêng — M23 nối phòng qua tường chung,
    # tường kép và khe hành lang không có IfcSpace, nên phòng cô lập phải thật sự tách rời
    spec = {R: (rect(0, 0, 8, 6), [WN, WS, WW, WE]), X: (rect(11.5, 0, 13.4, 6), [WX])}
    return RoutingModel(
        model_revision="m" * 64,
        storeys=[Storey(storey_id=T1, name="T1", elevation_m=0.0, height_m=3.0)],
        spaces=[
            Space(
                space_id=sid,
                storey_id=T1,
                name=sid[0],
                long_name=None,
                space_type=None,
                area_m2=None,
                bbox=box((0, 0, 0), (1, 1, 3)),
            )
            for sid in spec
        ],
        geometries={
            sid: SpaceGeometry(
                space_id=sid,
                footprint=footprint,
                floor_z_m=0.0,
                ceiling_z_m=2.7,
                slab_above_bottom_z_m=3.0,
                walls=[walls[w] for w in wall_ids],
            )
            for sid, (footprint, wall_ids) in spec.items()
        },
        devices=DEVICES if devices is None else devices,
        panels=[PANEL],
        layer_hashes={"devices": "d" * 64, "panels": "p" * 64},
    )


GRAPH = build_routing_graph(model(), params(), RULES)


def run(circuits, **override):
    return route_circuits(GRAPH, circuits, DEVICES, all_params(**override))


def node(point) -> tuple[float, float, float]:
    return (point.x, point.y, point.z)


def check_route(route) -> None:
    segs = route.segments
    assert all(a.end == b.start for a, b in zip(segs, segs[1:], strict=False))
    assert all(axis_parallel(node(s.start), node(s.end)) for s in segs)
    assert all(s.containment_id for s in segs)
    assert segs[0].zone == "panel_entry"
    assert node(segs[0].start) == GRAPH.panel_nodes[PANEL.panel_id]
    assert node(segs[-1].end) == GRAPH.device_nodes[route.stops[-1]]


# --- thứ tự stops ----------------------------------------------------------------------------


def test_switch_precedes_the_lights_it_controls():
    lighting = circuit("c-light", ["light-c", "light-b", "sw-1", "light-a"], "lighting")
    (route,), _containments, issues = run([lighting])
    assert issues == []
    assert sorted(route.stops) == sorted(lighting.device_ids)
    i = route.stops.index("sw-1")
    assert set(route.stops[i + 1 : i + 3]) == {"light-a", "light-b"}
    # đèn gần công tắc hơn đi trước; đèn không do công tắc điều khiển (gần tủ) đi đầu
    assert route.stops == ["light-c", "sw-1", "light-a", "light-b"]
    check_route(route)


def test_nearest_neighbour_order_and_length_allowance():
    sockets = circuit("c-sock", ["out-3", "out-1", "out-0", "out-2"])
    (route,), _containments, issues = run([sockets])
    assert issues == []
    assert route.stops == ["out-0", "out-1", "out-2", "out-3"]
    check_route(route)
    geo = sum(s.length_m for s in route.segments)
    assert route.length_geometric_m == pytest.approx(geo, abs=1e-3)
    assert route.length_allowance_m == pytest.approx(0.5 + 4 * 0.3 + geo * 0.05, abs=1e-3)
    assert route.length_total_m == pytest.approx(geo + route.length_allowance_m, abs=1e-3)
    # thiết bị giữa tuyến trên tường: xuống rồi lên trong cùng rãnh tường → tính hai lần
    chase = [s for s in route.segments if s.zone == "wall_chase" and WS in s.host_ids]
    assert sum(s.length_m for s in chase) == pytest.approx(4 * (Z_ROUTE - 0.3) * 2 - 2.5)
    assert route.route_id == route_id("circuit", "c-sock")


def test_dedicated_circuit_has_one_stop_and_own_conduit():
    (route,), containments, _issues = run([circuit("c-ded", ["out-2"], "dedicated")])
    assert route.stops == ["out-2"]
    check_route(route)
    assert {c.kind for c in containments} == {"conduit"}
    assert all(c.route_ids == [route.route_id] for c in containments)


# --- ống / máng ------------------------------------------------------------------------------


def far_circuits(n: int) -> list[Circuit]:
    return [circuit(f"c-far-{i}", [f"far-{i}"]) for i in range(n)]


def test_ceiling_shared_by_enough_circuits_becomes_tray():
    routes, containments, issues = run(far_circuits(4))
    assert issues == []
    by_id = {c.containment_id: c for c in containments}
    trays = [c for c in containments if c.kind == "tray"]
    assert trays and all(c.install == "above_ceiling" for c in trays)
    route_ids = sorted(r.route_id for r in routes)
    assert any(c.route_ids == route_ids for c in trays)
    for route in routes:
        check_route(route)
        kinds = [by_id[s.containment_id].kind for s in route.segments]
        assert "tray" in kinds and "conduit" in kinds  # ống riêng ở phần tách khỏi máng
        assert all(
            s.zone == "ceiling" for s in route.segments if by_id[s.containment_id].kind == "tray"
        )
    # mỗi containment chứa đúng các route đi qua nó
    for c in containments:
        passing = sorted(
            r.route_id
            for r in routes
            if any(s.containment_id == c.containment_id for s in r.segments)
        )
        assert passing == c.route_ids
        assert all(
            axis_parallel(node(a), node(b)) for a, b in zip(c.path, c.path[1:], strict=False)
        )
    # chiều dài máng = chiều dài đoạn tray của một route đi suốt máng
    tray = next(c for c in trays if c.route_ids == route_ids)
    length = sum(
        abs(a.x - b.x) + abs(a.y - b.y) + abs(a.z - b.z)
        for a, b in zip(tray.path, tray.path[1:], strict=False)
    )
    assert length == pytest.approx(
        sum(s.length_m for s in routes[0].segments if s.containment_id == tray.containment_id),
        abs=1e-3,
    )


def test_below_threshold_keeps_separate_conduits():
    routes, containments, _issues = run(far_circuits(3))
    assert {c.kind for c in containments} == {"conduit"}
    _routes, containments5, _ = run(far_circuits(4), SO_MACH_TOI_THIEU_DUNG_MANG=5)
    assert {c.kind for c in containments5} == {"conduit"}
    for route in routes:
        installs = {c.install for c in containments if c.route_ids == [route.route_id]}
        assert installs == {"above_ceiling", "embedded_wall"}


def test_run_is_deterministic():
    circuits = [*far_circuits(4), circuit("c-sock", ["out-0", "out-1"])]
    first = run(circuits)
    again = run(list(reversed(circuits)))
    assert [r.model_dump() for r in again[0]] == [r.model_dump() for r in first[0]]
    assert [c.model_dump() for c in again[1]] == [c.model_dump() for c in first[1]]


def test_compact_drops_collinear_points_but_keeps_turnback():
    assert compact([(0, 0, 0), (1, 0, 0), (2, 0, 0), (2, 1, 0)]) == [
        (0, 0, 0),
        (2, 0, 0),
        (2, 1, 0),
    ]
    assert compact([(0, 0, 2), (0, 0, 1), (0, 0, 2)]) == [(0, 0, 2), (0, 0, 1), (0, 0, 2)]


# --- biên ------------------------------------------------------------------------------------


def test_unreachable_device_gives_no_route_and_others_still_routed():
    routes, _containments, issues = run(
        [circuit("c-iso", ["out-0", "out-x"]), circuit("c-ok", ["out-1"]), circuit("c-?", ["nope"])]
    )
    assert [r.owner_id for r in routes] == ["c-ok"]
    assert {(i.entity_id, i.code, i.severity) for i in issues} == {
        ("c-iso", ErrorCode.NO_ROUTE.value, "error"),
        ("c-?", ErrorCode.NO_ROUTE.value, "error"),
    }


@pytest.mark.parametrize("code", ["DU_PHONG_DAU_THIET_BI_M", "SO_MACH_TOI_THIEU_DUNG_MANG"])
def test_missing_parameter_blocks(code):
    with pytest.raises(PlaybookBlocked) as error:
        run([circuit("c-ok", ["out-1"])], **{code: None})
    assert [m.entity_id for m in error.value.missing] == [code]
