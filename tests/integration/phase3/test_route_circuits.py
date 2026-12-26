"""F022 — tuyến mạch nhánh và ống/máng trên IFC mẫu với playbook của Supabase project test.

``ctr.ifc``: tủ đặt ở BẾP + ĂN (TẦNG 1) như test F021; thiết bị đặt **trong ngữ cảnh test** tại các
điểm lưới của phòng (dò một lần để chỉ giữ điểm nối được vào đồ thị). Tham số dự phòng và
``SO_MACH_TOI_THIEU_DUNG_MANG`` đọc thật từ playbook; hệ số vùng thiếu được bổ sung như test F020.
"""

from __future__ import annotations

import networkx as nx
import pytest
from shapely.geometry import Polygon

from contracts.common import ErrorCode, Point3
from contracts.panels import Circuit
from contracts.placement import Orientation, PlacedDevice
from contracts.routing import Route
from engines.routing.graph import axis_parallel
from engines.routing.router import DEVICE_END_ALLOWANCE, LENGTH_ALLOWANCE_PCT, PANEL_END_ALLOWANCE
from tests.integration.phase3.test_graph_on_fixture import value
from tests.integration.phase3.test_route_feeders import META, ctr, rooms, snapshot  # noqa: F401
from tools.phase3.routing_graph import build_graph
from tools.phase3.routing_tools import RoutingTools

pytestmark = pytest.mark.cloud

TRAY_MIN = "SO_MACH_TOI_THIEU_DUNG_MANG"


def device(device_id: str, kind: str, space, point, host_id: str, **kw) -> PlacedDevice:
    return PlacedDevice(
        device_id=device_id,
        proposed_id=device_id,
        ifc_global_id=device_id.replace("-", "_").ljust(22, "g")[:22],
        device_type=kind,
        ifc_class={"light": "IfcLightFixture", "switch": "IfcSwitchingDevice"}.get(
            kind, "IfcOutlet"
        ),
        space_id=space.space_id,
        storey_id=space.storey_id,
        host_id=host_id,
        position_m=point,
        orientation=Orientation(),
        mounting_height_m=1.3,
        requirement_id=None,
        load_class_id=None,
        terminal_class_id=None,
        p_w=None if kind == "switch" else 100.0,
        power_factor=None,
        requires_supply=kind != "switch",
        meta=META,
        **kw,
    )


def circuit(circuit_id: str, panel_id: str, device_ids: list[str], kind: str = "socket"):
    return Circuit(
        circuit_id=circuit_id,
        panel_id=panel_id,
        name=circuit_id,
        number=1,
        kind=kind,
        circuit_group=kind,
        device_ids=device_ids,
        phases=["L1"],
        p_installed_w=None,
        demand_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        rcd_group_id=None,
        dedicated=False,
        meta=META,
    )


@pytest.fixture
def scene(circuit_scene):  # noqa: ANN001, ANN201
    return circuit_scene


def circuit_scene_of(ctr, snapshot, feeder_scene):  # noqa: ANN001, ANN201, F811
    panels, _feeders, _riser = feeder_scene
    main = next(p for p in panels if p.panel_id == "panel-main")
    tank_panel = next(p for p in panels if p.panel_id == "panel-tank")
    _storeys, found = rooms(ctr)
    kitchen, gk = found[("BẾP + ĂN", "TẦNG 1")]
    tank, gt = found[("BỂ", "TẦNG 1")]
    wall_id = main.location.host_id
    # dò lưới điểm 0,25 m trong bếp (lùi 0,4 m khỏi biên); giữ điểm nối được vào đồ thị
    poly = Polygon([(q.x, q.y) for q in gk.footprint]).buffer(-0.4)
    x0, y0, x1, y1 = poly.bounds
    z = gk.floor_z_m + 1.3
    probes = []
    for i in range(int((x1 - x0) / 0.25) + 1):
        for j in range(int((y1 - y0) / 0.25) + 1):
            x, y = round(x0 + i * 0.25, 3), round(y0 + j * 0.25, 3)
            if poly.contains(Polygon([(x, y), (x + 1e-3, y), (x, y + 1e-3)])):
                probes.append(
                    device(f"p-{i}-{j}", "outlet", kitchen, Point3(x=x, y=y, z=z), wall_id)
                )
    graph = build_graph(ctr, snapshot, devices=probes, panels=[main])
    # dầm/cột chia lưới bếp thành nhiều thành phần: chỉ giữ điểm có đường tới tủ
    reach = nx.node_connected_component(graph.graph, graph.panel_nodes[main.panel_id])
    ok = [d for d in probes if graph.device_nodes[d.device_id] in reach]
    panel_xy = (main.location.position_m.x, main.location.position_m.y)
    ok.sort(key=lambda d: -abs(d.position_m.x - panel_xy[0]) - abs(d.position_m.y - panel_xy[1]))
    n = int(value(snapshot, TRAY_MIN))
    assert len(ok) >= n + 3
    # n điểm cạnh nhau ở đầu xa tủ nhất: các mạch này phải đi chung một đoạn dài (máng)
    head = ok[0].position_m
    near = sorted(ok, key=lambda d: abs(d.position_m.x - head.x) + abs(d.position_m.y - head.y))[:n]
    far = [d.model_copy(update={"device_id": f"far-{k}"}) for k, d in enumerate(near)]
    rest = [d for d in ok if d not in near]
    sw_spot, light_spots = rest[0], rest[-2:]
    lights = [
        d.model_copy(
            update={
                "device_id": f"light-{k}",
                "device_type": "light",
                "ifc_class": "IfcLightFixture",
            }
        )
        for k, d in enumerate(light_spots)
    ]
    switch = sw_spot.model_copy(
        update={
            "device_id": "sw-1",
            "device_type": "switch",
            "ifc_class": "IfcSwitchingDevice",
            "requires_supply": False,
            "p_w": None,
            "controls_device_ids": [d.device_id for d in lights],
        }
    )
    centre = Polygon([(q.x, q.y) for q in gt.footprint]).representative_point()
    lonely = device(
        "out-tank", "outlet", tank, Point3(x=centre.x, y=centre.y, z=gt.floor_z_m + 0.3), wall_id
    )
    away = lonely.model_copy(update={"device_id": "out-away", "space_id": "phong-khong-co"})
    devices = [*far, switch, *lights, lonely, away]
    circuits = [
        *(circuit(f"c-far-{k}", main.panel_id, [d.device_id]) for k, d in enumerate(far)),
        circuit(
            "c-light", main.panel_id, [lights[0].device_id, "sw-1", lights[1].device_id], "lighting"
        ),
        circuit("c-tank", main.panel_id, ["out-tank", "far-0"]),
        circuit("c-away", main.panel_id, ["out-away", "far-0"]),
        circuit("c-spare", main.panel_id, [], "spare"),
    ]
    assert tank_panel.panel_id
    return [main], devices, circuits


def contiguous_axis_parallel(route: Route) -> None:
    segs = route.segments
    assert all(a.end == b.start for a, b in zip(segs, segs[1:], strict=False))
    assert all(
        axis_parallel((s.start.x, s.start.y, s.start.z), (s.end.x, s.end.y, s.end.z)) for s in segs
    )


def test_route_circuits_orders_switch_and_groups_tray(ctr, snapshot, scene):  # noqa: F811
    panels, devices, circuits = scene
    tools = RoutingTools(ctr, snapshot, devices=devices, panels=panels, circuits=circuits)
    result = tools.routing_route_circuits()
    assert result.status == "partial"  # c-away: phòng của thiết bị không có trong đồ thị
    (issue,) = result.issues
    assert (issue.code, issue.entity_id) == (ErrorCode.NO_ROUTE.value, "c-away")
    routes = {r.owner_id: r for r in result.data.routes}
    n = int(value(snapshot, TRAY_MIN))
    assert set(routes) == {*(f"c-far-{k}" for k in range(n)), "c-light", "c-tank"}  # spare bỏ qua

    light = routes["c-light"]
    i = light.stops.index("sw-1")
    assert set(light.stops[i + 1 :]) == {"light-0", "light-1"}

    end, dev, pct = (
        value(snapshot, c)
        for c in (PANEL_END_ALLOWANCE, DEVICE_END_ALLOWANCE, LENGTH_ALLOWANCE_PCT)
    )
    by_id = {c.containment_id: c for c in result.data.containments}
    for route in routes.values():
        contiguous_axis_parallel(route)
        assert all(s.containment_id in by_id for s in route.segments)
        assert route.length_allowance_m == pytest.approx(
            end + len(route.stops) * dev + route.length_geometric_m * pct / 100, abs=1e-3
        )
    far_ids = sorted(routes[f"c-far-{k}"].route_id for k in range(n))
    trays = [c for c in result.data.containments if c.kind == "tray"]
    assert any(set(far_ids) <= set(c.route_ids) for c in trays)
    for c in result.data.containments:
        passing = sorted(
            r.route_id
            for r in routes.values()
            if any(s.containment_id == c.containment_id for s in r.segments)
        )
        assert passing == c.route_ids

    # chạy lại cùng đầu vào: kết quả giống hệt, dùng lại đồ thị trong cache
    again = tools.routing_route_circuits()
    assert again.data.model_dump() == result.data.model_dump()
    assert len(tools.cache) == 1


def test_route_circuits_below_threshold_and_unknown_id(ctr, snapshot, scene):  # noqa: F811
    panels, devices, circuits = scene
    tools = RoutingTools(ctr, snapshot, devices=devices, panels=panels, circuits=circuits)
    one = tools.routing_route_circuits(["c-far-0", "c-far-1"])
    assert one.status == "ok", [i.message for i in one.issues]
    assert {c.kind for c in one.data.containments} == {"conduit"}
    with pytest.raises(ValueError, match="circuit_id"):
        tools.routing_route_circuits(["c-khong-co"])


def test_missing_device_allowance_blocks(ctr, snapshot, scene):  # noqa: F811
    panels, devices, circuits = scene
    params = dict(snapshot.parameters)
    params.pop(DEVICE_END_ALLOWANCE)
    tools = RoutingTools(
        ctr,
        snapshot.model_copy(update={"parameters": params}),
        devices=devices,
        panels=panels,
        circuits=circuits,
    )
    result = tools.routing_route_circuits(["c-far-0"])
    assert result.status == "blocked"
    assert [m.entity_id for m in result.missing_data] == [DEVICE_END_ALLOWANCE]
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
