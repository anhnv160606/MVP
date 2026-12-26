"""F020 — đồ thị đi tuyến trên IFC mẫu với playbook của Supabase project test.

Snapshot playbook đọc thật qua ``PlaybookRepository`` (tham số ``tuyen_day``). Playbook test chưa
seed ``quy_tac_tuyen_day`` → hệ số vùng chỉ được bổ sung **trong ngữ cảnh của test**.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from contracts.common import ErrorCode
from database.playbook_store import PlaybookRepository
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import (
    CEILING_GAP,
    COORD_EPS_M,
    OBSTACLE_CLEARANCE,
    ROUTING_PARAMETERS,
    SLAB_GAP,
    axis_parallel,
    build_routing_graph,
    segment_hits_box,
)
from ifc_engine.reader import BuildingReader
from tools.phase3.routing_graph import build_graph, routing_model

pytestmark = pytest.mark.cloud

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SAMPLE, CTR = FIXTURES / "Ifc4_SampleHouse.ifc", FIXTURES / "ctr_tran_gia_hop_ky_thuat.ifc"
TEST_RULES = [
    {"vung": zone, "cho_phep": True, "he_so_chi_phi": cost}
    for zone, cost in (
        ("ceiling", 1.0),
        ("wall_chase", 1.2),
        ("device_entry", 1.0),
        ("panel_entry", 1.0),
        ("shaft", 1.0),
    )
]


def reader(path: Path) -> BuildingReader:
    return BuildingReader(path, hashlib.sha256(path.read_bytes()).hexdigest())


@pytest.fixture
def snapshot(cloud_client, cloud_project):
    return PlaybookRepository(cloud_client).snapshot(cloud_project["id"])


def completed(snapshot):
    """Bổ sung (chỉ trong test) hệ số vùng mà playbook test chưa có."""
    have = {r.get("vung") for r in snapshot.routing_rules}
    extra = [r for r in TEST_RULES if r["vung"] not in have]
    return snapshot.model_copy(update={"routing_rules": [*snapshot.routing_rules, *extra]})


def value(snapshot, code: str) -> float:
    parameter = snapshot.parameters[code]
    assert parameter.value_num is not None
    return parameter.value_num


def test_real_playbook_has_routing_parameters_and_blocks_on_missing_zone_costs(snapshot):
    assert all(snapshot.parameters[c].value_num is not None for c in ROUTING_PARAMETERS)
    have = {r.get("vung") for r in snapshot.routing_rules}
    if {"ceiling"} <= have:
        pytest.skip("playbook test đã có hệ số vùng ceiling")
    with pytest.raises(PlaybookBlocked) as error:
        build_graph(reader(SAMPLE), snapshot)
    missing = error.value.missing
    assert missing and all(m.entity_type == "routing_rule" for m in missing)
    assert "ceiling" in {m.entity_id for m in missing}


def test_sample_house_graph_orthogonal_with_crossings_over_doors(snapshot):
    snap = completed(snapshot)
    ifc = reader(SAMPLE)
    result = build_graph(ifc, snap)
    graph = result.graph
    assert graph.number_of_edges() > 500
    assert all(axis_parallel(a, b) for a, b in graph.edges)

    ground = next(s for s in ifc.storeys() if s.elevation_m == 0.0)
    ceiling = min(
        g.ceiling_z_m
        for g in (ifc.space_geometry(s.space_id) for s in ifc.spaces(ground.storey_id))
        if g.ceiling_z_m is not None
    )
    assert result.z_route_m[ground.storey_id] == pytest.approx(
        ceiling + value(snap, CEILING_GAP), abs=1e-3
    )

    model = routing_model(ifc)
    walls = {w.wall_id: w for g in model.geometries.values() for w in g.walls}
    crossings = [d for _a, _b, d in graph.edges(data=True) if d["kind"] == "wall_crossing"]
    assert crossings
    crossed = {d["host_ids"][0] for d in crossings}
    assert all(walls[w].is_external is not True for w in crossed)
    door_walls = {
        o.host_wall_id for ops in model.openings.values() for o in ops if o.kind == "door"
    }
    assert crossed & door_walls  # xuyên phía trên cửa đi giữa phòng khách và sảnh/phòng ngủ

    # tầng mái không có trần, không có sàn trên, không có chiều cao → báo, không dựng lưới
    roof = next(s for s in ifc.storeys() if s.elevation_m > 0)
    issues = {(i.code, i.entity_type, i.entity_id) for i in result.issues}
    assert (ErrorCode.GEOMETRY_MISSING.value, "storey", roof.storey_id) in issues
    assert roof.storey_id not in result.z_route_m

    again = build_graph(reader(SAMPLE), snap)
    assert again.revision == result.revision
    assert sorted(again.graph.edges) == sorted(graph.edges)


def test_ctr_mixed_ceilings_fallback_and_avoids_beams_and_columns(snapshot):
    snap = completed(snapshot)
    ifc = reader(CTR)
    model = routing_model(ifc)
    assert {o.ifc_class for o in model.obstacles} == {"IfcBeam", "IfcColumn"}
    result = build_graph(ifc, snap)
    graph = result.graph
    assert all(axis_parallel(a, b) for a, b in graph.edges)

    missing = {
        i.entity_id
        for i in result.issues
        if i.code == ErrorCode.GEOMETRY_MISSING.value and i.entity_type == "space"
    }
    # File mẫu từ 2026-12-26 có trần ở phần lớn phòng: chỉ phòng thiếu trần mới bị báo.
    bare_rooms = {k for k, g in model.geometries.items() if g.ceiling_z_m is None}
    assert bare_rooms and bare_rooms < set(model.geometries)
    assert missing == bare_rooms

    # Dự phòng khi cả nhà không có trần: cùng hình học, bỏ trần.
    plain = routing_model(ifc)
    plain.geometries = {
        k: g.model_copy(update={"ceiling_z_m": None}) for k, g in plain.geometries.items()
    }
    plain.obstacles = []  # không có dầm hạ mặt phẳng đi tuyến
    fallback = build_routing_graph(plain, list(snap.parameters.values()), snap.routing_rules)
    assert {
        i.entity_id
        for i in fallback.issues
        if i.code == ErrorCode.GEOMETRY_MISSING.value
        and i.entity_type == "space"
        and i.severity == "warning"
    } == set(plain.geometries)
    for storey_id, z in fallback.z_route_m.items():
        slabs = [
            g.slab_above_bottom_z_m
            for s in model.spaces
            if s.storey_id == storey_id
            and (g := model.geometries.get(s.space_id)) is not None
            and g.slab_above_bottom_z_m is not None
        ]
        assert z == pytest.approx(min(slabs) - value(snap, SLAB_GAP), abs=1e-3)

    # cùng mô hình nhưng bỏ vật cản: chứng minh dầm/cột thật sự cắt lưới của fixture
    model.obstacles = []
    model.openings = {}
    bare = build_routing_graph(model, list(snap.parameters.values()), snap.routing_rules).graph
    clearance = value(snap, OBSTACLE_CLEARANCE)
    hit_in_bare = 0
    for ref in routing_model(ifc).obstacles:
        assert ref.bbox is not None
        # Nút đồ thị làm tròn 1 mm (COORD_EPS_M); M23 hạ tuyến xuống đúng mép hộp nên trừ sai số đó.
        gap = clearance - COORD_EPS_M
        lo = (ref.bbox.min.x - gap, ref.bbox.min.y - gap, ref.bbox.min.z - gap)
        hi = (ref.bbox.max.x + gap, ref.bbox.max.y + gap, ref.bbox.max.z + gap)
        assert not any(segment_hits_box(a, b, lo, hi) for a, b in graph.edges), ref.element_id
        hit_in_bare += sum(segment_hits_box(a, b, lo, hi) for a, b in bare.edges)
    assert hit_in_bare > 0
    assert bare.number_of_edges() > graph.number_of_edges()
