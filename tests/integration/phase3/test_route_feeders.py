"""F021 — trục đứng và tuyến feeder trên IFC mẫu với playbook của Supabase project test.

``ctr_tran_gia_hop_ky_thuat.ifc`` có hai tầng có phòng (TẦNG 1, TẦNG 2) nhưng không có hộp kỹ thuật/cầu thang nhận diện
được và ``BuildingReader`` không tìm thấy tường của phòng → ``routing_list_riser_candidates``
trả rỗng kèm ``NO_ROUTE``. Để đi tuyến qua trục trên mô hình thật, test đặt **trong ngữ cảnh test**
một trục ``wall_chase`` tại vùng chồng lấn của BẾP + ĂN (T1) và P. NGỦ 01 (T2). Tham số dự phòng
và ``tuyen_day`` đọc thật từ playbook; hệ số vùng thiếu được bổ sung như test F020.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from contracts.common import Dimensions, EntityMeta, ErrorCode, Point3
from contracts.panels import Feeder, Panel, PanelLocation
from contracts.placement import Orientation
from contracts.routing import RiserCandidate
from database.playbook_store import PlaybookRepository
from engines.routing.graph import axis_parallel
from engines.routing.router import (
    LENGTH_ALLOWANCE_PCT,
    PANEL_END_ALLOWANCE,
    riser_containment_id,
)
from ifc_engine.reader import BuildingReader
from tests.integration.phase3.test_graph_on_fixture import completed, value
from tools.phase3.routing_graph import build_graph, routing_model
from tools.phase3.routing_tools import RoutingTools

pytestmark = pytest.mark.cloud

CTR = Path(__file__).resolve().parents[2] / "fixtures" / "ctr_tran_gia_hop_ky_thuat.ifc"
META = EntityMeta(origin="rule", inputs_fingerprint="0" * 64, updated_in_version=1)


def routing_snapshot_of(cloud_client, project_id: str):  # noqa: ANN001, ANN201
    return completed(PlaybookRepository(cloud_client).snapshot(project_id))


def ctr_reader_of(snapshot) -> BuildingReader:  # noqa: ANN001
    return BuildingReader(CTR, hashlib.sha256(CTR.read_bytes()).hexdigest(), snapshot.object_rules)


# ctr_tran_gia_hop_ky_thuat.ifc, playbook và cảnh thử dựng một lần cho cả package phase3 (``conftest.py``, chỉ đọc).
@pytest.fixture
def snapshot(routing_snapshot):  # noqa: ANN001, ANN201
    return routing_snapshot


@pytest.fixture
def ctr(ctr_reader):  # noqa: ANN001, ANN201
    return ctr_reader


def rooms(reader: BuildingReader):
    model = routing_model(reader)
    storeys = {s.name: s for s in model.storeys}
    found = {}
    for space in model.spaces:
        geometry = model.geometries.get(space.space_id)
        if geometry is not None:
            key = (
                space.long_name,
                next(n for n, s in storeys.items() if s.storey_id == space.storey_id),
            )
            found[key] = (space, geometry)
    return storeys, found


def edge_point(geometry, k: int) -> Point3:
    a, b = geometry.footprint[k], geometry.footprint[(k + 1) % len(geometry.footprint)]
    return Point3(x=(a.x + b.x) / 2, y=(a.y + b.y) / 2, z=geometry.floor_z_m + 1.5)


def panel(panel_id, space, geometry, k, wall_id) -> Panel:
    return Panel(
        panel_id=panel_id,
        name=panel_id,
        role="storey",
        storey_id=space.storey_id,
        served_storey_ids=[space.storey_id],
        phases=["L1"],
        envelope_m=Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1),
        location=PanelLocation(
            space_id=space.space_id,
            host_id=wall_id,
            position_m=edge_point(geometry, k),
            orientation=Orientation(),
            mounting="recessed",
        ),
        meta=META,
    )


def outside_panel(source: Panel) -> Panel:
    """Tủ ngoài mọi phòng (cách nhà 50 m): không nối được vào đồ thị đi tuyến."""
    point = source.location.position_m
    away = point.model_copy(update={"x": point.x + 50.0})
    return source.model_copy(
        update={"location": source.location.model_copy(update={"position_m": away})}
    )


def feeder(feeder_id: str, up: str, down: str) -> Feeder:
    return Feeder(
        feeder_id=feeder_id,
        name=feeder_id,
        upstream_panel_id=up,
        downstream_panel_id=down,
        phases=["L1"],
        p_installed_w=3000.0,
        simultaneity_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        meta=META,
    )


@pytest.fixture
def scene(feeder_scene):  # noqa: ANN001, ANN201
    return feeder_scene


def feeder_scene_of(ctr: BuildingReader, snapshot):  # noqa: ANN001, ANN201
    storeys, found = rooms(ctr)
    t1, t2 = storeys["TẦNG 1"], storeys["TẦNG 2"]
    kitchen, gk = found[("BẾP + ĂN", "TẦNG 1")]
    bedroom, gb = found[("P. NGỦ 01", "TẦNG 2")]
    tank, gt = found[("BỂ", "TẦNG 1")]  # phòng riêng; lưới tầng 1 liền một khối nên vẫn tới được
    wall_id = ctr.search("IfcWall", offset=0, limit=1)[0][0].element_id
    # dò một lần: tủ tại trung điểm mọi cạnh phòng; dầm/cột của ctr_tran_gia_hop_ky_thuat.ifc chặn một số cạnh
    rooms_ = {"main": (kitchen, gk), "t2": (bedroom, gb), "tank": (tank, gt)}
    probes = [
        panel(f"probe-{name}-{k}", space, geometry, k, wall_id)
        for name, (space, geometry) in rooms_.items()
        for k in range(len(geometry.footprint))
    ]
    graph = build_graph(ctr, snapshot, panels=probes)

    def edges(name: str) -> list[int]:
        _space, geometry = rooms_[name]
        return [
            k
            for k in range(len(geometry.footprint))
            if graph.graph.degree(graph.panel_nodes[f"probe-{name}-{k}"]) > 0
        ]

    t2_edges = edges("t2")
    panels = [
        panel("panel-main", kitchen, gk, edges("main")[0], wall_id),
        panel("panel-t2a", bedroom, gb, t2_edges[0], wall_id),
        panel("panel-t2b", bedroom, gb, t2_edges[-1], wall_id),
        panel("panel-tank", tank, gt, edges("tank")[0], wall_id),
        outside_panel(panel("panel-out", tank, gt, 0, wall_id)),
    ]
    assert len(t2_edges) >= 2
    overlap = Polygon([(p.x, p.y) for p in gk.footprint]).intersection(
        Polygon([(p.x, p.y) for p in gb.footprint])
    )
    point = overlap.buffer(-0.5).representative_point()
    riser = RiserCandidate(
        riser_id="riser-test-kitchen-bedroom",
        kind="wall_chase",
        space_id=None,
        host_id=None,
        axis_point_m=Point3(x=round(point.x, 3), y=round(point.y, 3), z=t1.elevation_m),
        storey_ids=[t1.storey_id, t2.storey_id],
        capacity_hint=None,
        score=0.0,
        score_breakdown={},
    )
    feeders = [
        feeder("f-t2a", "panel-main", "panel-t2a"),
        feeder("f-t2b", "panel-main", "panel-t2b"),
        feeder("f-tank", "panel-main", "panel-tank"),
        feeder("f-out", "panel-main", "panel-out"),
    ]
    return panels, feeders, riser


def test_list_riser_candidates_on_ctr_includes_the_real_shaft(ctr, snapshot, scene):
    panels, feeders, _riser = scene
    tools = RoutingTools(ctr, snapshot, panels=panels, feeders=feeders)
    result = tools.routing_list_riser_candidates(max_candidates=5)
    assert result.status == "ok"
    found = result.data.candidates
    assert found and result.issues == []
    assert "shaft_space" in {c.kind for c in found}  # HỘP KỸ THUẬT chồng thẳng hai tầng
    assert all(len(c.storey_ids) == 2 for c in found)
    assert [c.score for c in found] == sorted(c.score for c in found)
    with pytest.raises(ValueError, match="routing_list_riser_candidates"):
        tools.routing_route_feeders("khong-co-truc")
    with pytest.raises(ValueError, match="feeder_id"):
        tools.routing_route_feeders("khong-co-truc", ["f-khong-co"])


def test_route_feeders_share_riser_containment_and_report_no_route(
    ctr, snapshot, scene, monkeypatch
):
    panels, feeders, riser = scene
    tools = RoutingTools(ctr, snapshot, panels=panels, feeders=feeders)
    monkeypatch.setattr(tools, "_candidates", lambda _max: ([riser], []))

    result = tools.routing_route_feeders(riser.riser_id)
    assert result.status == "partial"  # f-out: tủ ngoài nhà không nối được vào đồ thị
    every = {r.owner_id: r for r in result.data.routes}
    assert set(every) == {"f-t2a", "f-t2b", "f-tank"}
    assert every["f-tank"].riser_id is None  # cùng tầng: không qua trục
    routes = {k: v for k, v in every.items() if k != "f-tank"}
    (issue,) = result.issues
    assert (issue.code, issue.entity_id, issue.severity) == (
        ErrorCode.NO_ROUTE.value,
        "f-out",
        "error",
    )

    shared = riser_containment_id(riser.riser_id)
    end, pct = value(snapshot, PANEL_END_ALLOWANCE), value(snapshot, LENGTH_ALLOWANCE_PCT)
    for route in routes.values():
        assert route.riser_id == riser.riser_id
        segs = route.segments
        assert all(a.end == b.start for a, b in zip(segs, segs[1:], strict=False))
        assert all(
            axis_parallel((s.start.x, s.start.y, s.start.z), (s.end.x, s.end.y, s.end.z))
            for s in segs
        )
        vertical = [s for s in segs if s.containment_id == shared]
        assert vertical and all(s.zone == "wall_chase" for s in vertical)
        runs = {c.containment_id: c for c in result.data.containments}
        assert {s.containment_id for s in segs} <= set(runs)
        assert all(
            runs[s.containment_id].route_ids == [route.route_id]
            for s in segs
            if s.containment_id != shared
        )
        assert route.length_allowance_m == pytest.approx(
            2 * end + route.length_geometric_m * pct / 100, abs=1e-3
        )
    # chạy lại: cùng revision đồ thị (cache) → kết quả giống hệt
    again = tools.routing_route_feeders(riser.riser_id, ["f-t2b", "f-t2a"])
    assert [r.model_dump() for r in again.data.routes] == [
        routes[k].model_dump() for k in ("f-t2a", "f-t2b")
    ]
    assert len(tools.cache) == 1


def test_missing_allowance_parameter_blocks_routing(ctr, snapshot, scene, monkeypatch):
    panels, feeders, riser = scene
    params = dict(snapshot.parameters)
    params.pop(PANEL_END_ALLOWANCE)
    tools = RoutingTools(
        ctr, snapshot.model_copy(update={"parameters": params}), panels=panels, feeders=feeders
    )
    monkeypatch.setattr(tools, "_candidates", lambda _max: ([riser], []))
    result = tools.routing_route_feeders(riser.riser_id)
    assert result.status == "blocked"
    assert [m.entity_id for m in result.missing_data] == [PANEL_END_ALLOWANCE]
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
