"""F023 — ``routing_validate`` (``engines/validation/routing.py`` ``validate_routing``) và tính lại
đường với stops/via cố định (``engines/routing/router.py`` ``route_circuits(fixed=...)``), §12.4.

Mô hình giả lập một tầng của ``test_route_circuits`` (giá trị tham số chỉ dùng trong test).
"""

from __future__ import annotations

import pytest
import shapely

from contracts.common import EntityMeta, ErrorCode, Point3
from contracts.panels import Feeder
from contracts.routing import RoutingPayload
from engines.routing.graph import VoidSpan, axis_parallel
from engines.routing.router import route_circuits
from engines.validation.routing import (
    CHECKED_RULES,
    RoutingCheckContext,
    has_errors,
    lock_conflicts,
    validate_routing,
)
from tests.unit.engines.test_route_circuits import (
    DEVICES,
    GRAPH,
    PANEL,
    all_params,
    circuit,
    node,
)

CIRCUITS = [
    circuit("c-sock", ["out-3", "out-1", "out-0", "out-2"]),
    circuit("c-light", ["light-c", "light-b", "sw-1", "light-a"], "lighting"),
    *(circuit(f"c-far-{i}", [f"far-{i}"]) for i in range(4)),
]
SPARE = circuit("c-spare", [], "spare")


def payload(circuits=CIRCUITS, **fixed) -> RoutingPayload:
    routes, containments, issues = route_circuits(
        GRAPH, circuits, DEVICES, all_params(), fixed or None
    )
    assert issues == []
    return RoutingPayload(
        routing_graph_revision=GRAPH.revision, risers=[], routes=routes, containments=containments
    )


def ctx(**kw) -> RoutingCheckContext:
    return RoutingCheckContext(circuits=[*CIRCUITS, SPARE], feeders=kw.pop("feeders", []), **kw)


def codes(issues, code=None) -> list[tuple[str, str | None]]:
    return [(i.code, i.data.get("check")) for i in issues if code is None or i.code == code]


def with_route(p: RoutingPayload, owner_id: str, **update) -> RoutingPayload:
    routes = [r.model_copy(update=update) if r.owner_id == owner_id else r for r in p.routes]
    return p.model_copy(update={"routes": routes})


def test_engine_payload_is_valid_and_spare_needs_no_route():
    p = payload()
    issues = validate_routing(p, ctx())
    assert issues == [], [i.message for i in issues]
    assert "routing.continuity" in CHECKED_RULES and "routing.forbidden" in CHECKED_RULES


def test_discontinuous_route_is_caught():
    p = payload()
    route = next(r for r in p.routes if r.owner_id == "c-sock")
    segs = list(route.segments)
    s = segs[3]
    moved = s.model_copy(
        update={"start": s.start.model_copy(update={"x": s.start.x + 0.01}), "length_m": s.length_m}
    )
    segs[3] = moved
    issues = validate_routing(with_route(p, "c-sock", segments=segs), ctx())
    found = [i for i in issues if i.data.get("check") == "discontinuous"]
    assert found and found[0].code == ErrorCode.ROUTE_INVALID.value
    assert found[0].entity_id == route.route_id
    assert found[0].data["segment_id"] == s.segment_id
    assert has_errors(issues)
    # sai số ≤ 1 mm vẫn coi là liên tục
    tiny = s.model_copy(update={"start": s.start.model_copy(update={"x": s.start.x + 0.0005})})
    segs[3] = tiny
    near = validate_routing(with_route(p, "c-sock", segments=segs), ctx())
    assert not [i for i in near if i.data.get("check") == "discontinuous"]


def test_diagonal_segment_and_wrong_length_are_caught():
    p = payload()
    route = next(r for r in p.routes if r.owner_id == "c-far-0")
    segs = list(route.segments)
    last = segs[-1]
    segs[-1] = last.model_copy(
        update={"end": Point3(x=last.end.x + 0.2, y=last.end.y + 0.2, z=last.end.z)}
    )
    issues = validate_routing(with_route(p, "c-far-0", segments=segs), ctx())
    assert ("ROUTE_INVALID", "not_orthogonal") in codes(issues)
    assert ("ROUTE_INVALID", "length_mismatch") in codes(issues)


def test_forbidden_zone_and_obstacle():
    p = payload()
    zone = validate_routing(p, ctx(forbidden_zones=frozenset({"ceiling"})))
    assert codes(zone, ErrorCode.ROUTE_THROUGH_FORBIDDEN_ZONE.value)
    ceiling = next(
        s for r in p.routes for s in r.segments if s.zone == "ceiling" and s.length_m > 0.5
    )
    mid = tuple((a + b) / 2 for a, b in zip(node(ceiling.start), node(ceiling.end), strict=True))
    box = (tuple(v - 0.05 for v in mid), tuple(v + 0.05 for v in mid), "BEAM-1")
    hit = validate_routing(p, ctx(obstacles=[box]))
    found = [i for i in hit if i.code == ErrorCode.ROUTE_THROUGH_FORBIDDEN_ZONE.value]
    assert found and all(i.data["element_id"] == "BEAM-1" for i in found)


def test_route_crossing_a_void_is_an_error():
    p = payload()
    route = next(r for r in p.routes if any(s.start.z == s.end.z for s in r.segments))
    seg = max(
        (s for s in route.segments if s.start.z == s.end.z),
        key=lambda s: s.length_m,
    )
    z = seg.start.z
    around = shapely.LineString([(seg.start.x, seg.start.y), (seg.end.x, seg.end.y)]).buffer(0.05)

    def found(lo: float, hi: float) -> list[str]:
        void = VoidSpan("room", lo, hi, around)
        return [
            i.message
            for i in validate_routing(p, ctx(voids=[void]))
            if i.data.get("check") == "void" and i.entity_id == route.route_id
        ]

    assert any("thông tầng" in message for message in found(z - 1, z + 1))
    assert found(z + 0.1, z + 1) == []  # tuyến đi dưới khoảng đó


def test_exempt_span_covers_only_the_supported_device_segment():
    """Miễn trừ của đồ thị áp dụng đúng phần đoạn nối thiết bị sát cột, không cho cả tuyến hay vật
    cản khác."""
    p = payload()
    route, segment = next(
        (r, s) for r in p.routes for s in r.segments if s.zone == "ceiling" and s.length_m > 0.5
    )
    a, b = node(segment.start), node(segment.end)
    axis = next(k for k in range(3) if a[k] != b[k])
    mid = tuple((x + y) / 2 for x, y in zip(a, b, strict=True))
    box = (tuple(v - 0.05 for v in mid), tuple(v + 0.05 for v in mid), "COL-1")
    only = p.model_copy(update={"routes": [route]})

    def hits(*spans, obstacles=(box,)):
        found = validate_routing(only, ctx(obstacles=list(obstacles), exempt_spans=list(spans)))
        return {
            i.data["element_id"]
            for i in found
            if i.code == ErrorCode.ROUTE_THROUGH_FORBIDDEN_ZONE.value
            and i.data["segment_id"] == segment.segment_id
        }

    assert hits() == {"COL-1"}
    # router gộp hai cạnh thẳng hàng hai bên thiết bị thành một đoạn: hai cạnh miễn phủ hết cột
    assert hits((a, mid, "COL-1"), (mid, b, "COL-1")) == set()
    assert hits((b, a, "COL-1")) == set()
    # chỉ một nửa được miễn, miễn cho vật cản khác, hoặc cạnh miễn nằm lệch đường → vẫn là lỗi
    assert hits((a, mid, "COL-1")) == {"COL-1"}
    assert hits((a, b, "COL-2")) == {"COL-1"}
    other = (axis + 1) % 3
    shifted = [tuple(v + (0.02 if k == other else 0.0) for k, v in enumerate(n)) for n in (a, b)]
    assert hits((shifted[0], shifted[1], "COL-1")) == {"COL-1"}
    second = (box[0], box[1], "COL-2")
    assert hits((a, b, "COL-1"), obstacles=(box, second)) == {"COL-2"}


def test_coverage_missing_duplicate_and_supply_feeder():
    p = payload()
    without = p.model_copy(update={"routes": [r for r in p.routes if r.owner_id != "c-far-1"]})
    issues = validate_routing(without, ctx())
    assert (ErrorCode.NO_ROUTE.value, "c-far-1") in [(i.code, i.entity_id) for i in issues]
    dup = p.model_copy(update={"routes": [*p.routes, p.routes[0]]})
    checks = {i.data.get("check") for i in validate_routing(dup, ctx())}
    assert {"duplicate_route", "duplicate_id"} <= checks
    meta = EntityMeta(origin="rule", inputs_fingerprint="0" * 64, updated_in_version=1)
    supply = Feeder(
        feeder_id="f-src",
        name="Nguồn → tủ",
        upstream_panel_id=None,
        downstream_panel_id=PANEL.panel_id,
        phases=["L1"],
        p_installed_w=0.0,
        simultaneity_factor=None,
        power_factor=None,
        p_demand_w=None,
        ib_a=None,
        meta=meta,
    )
    (issue,) = validate_routing(p, ctx(feeders=[supply]))
    assert (issue.code, issue.severity, issue.entity_id) == ("NO_ROUTE", "warning", "f-src")


def test_stops_must_be_devices_of_the_circuit():
    p = payload()
    route = next(r for r in p.routes if r.owner_id == "c-sock")
    bad = with_route(p, "c-sock", stops=[*route.stops[:-1], "far-0"])
    checks = codes(validate_routing(bad, ctx()))
    assert ("ROUTE_INVALID", "stop_not_in_circuit") in checks
    assert ("ROUTE_INVALID", "stops_mismatch") in checks


def test_containment_consistency():
    p = payload()
    route = next(r for r in p.routes if r.owner_id == "c-far-0")
    segs = [route.segments[0].model_copy(update={"containment_id": None}), *route.segments[1:]]
    assert ("ROUTE_INVALID", "segment_without_containment") in codes(
        validate_routing(with_route(p, "c-far-0", segments=segs), ctx())
    )
    segs = [
        route.segments[0].model_copy(update={"containment_id": "khong-co"}),
        *route.segments[1:],
    ]
    assert ("ROUTE_INVALID", "unknown_containment") in codes(
        validate_routing(with_route(p, "c-far-0", segments=segs), ctx())
    )
    tray = next(c for c in p.containments if c.kind == "tray")
    wrong = [
        c.model_copy(update={"route_ids": c.route_ids[:-1]}) if c is tray else c
        for c in p.containments
    ]
    issues = validate_routing(p.model_copy(update={"containments": wrong}), ctx())
    (issue,) = [i for i in issues if i.data.get("check") == "containment_routes_mismatch"]
    assert issue.entity_id == tray.containment_id


# --- tính lại đường: stops/via cố định ------------------------------------------------------


def test_via_point_reroutes_through_it_and_stays_valid():
    base = payload()
    before = next(r for r in base.routes if r.owner_id == "c-far-0")
    via = Point3(x=6.95, y=0.55, z=2.8)  # gần lưới trần phía nam, lệch khỏi tuyến ngắn nhất
    moved = payload(**{"c-far-0": (None, [via])})
    after = next(r for r in moved.routes if r.owner_id == "c-far-0")
    assert len(after.via_points) == 1
    snapped = after.via_points[0]
    assert abs(snapped.x - via.x) + abs(snapped.y - via.y) + abs(snapped.z - via.z) < 0.3
    assert any(
        min(a, b) <= getattr(snapped, k) <= max(a, b)
        for s in after.segments
        for k, a, b in [("x", s.start.x, s.end.x)]
        if s.start.y == s.end.y == snapped.y and s.start.z == s.end.z == snapped.z
    ) or any(node(s.end) == node(snapped) for s in after.segments)
    assert after.length_geometric_m > before.length_geometric_m
    assert after.stops == before.stops
    assert all(axis_parallel(node(s.start), node(s.end)) for s in after.segments)
    assert validate_routing(moved, ctx()) == []
    # via không nằm trên tuyến → lỗi
    off = with_route(moved, "c-far-0", via_points=[Point3(x=0.5, y=5.5, z=0.3)])
    assert ("ROUTE_INVALID", "via_point_not_on_route") in codes(validate_routing(off, ctx()))


def test_fixed_stop_order_is_kept_and_must_be_a_permutation():
    order = ["out-3", "out-2", "out-1", "out-0"]
    p = payload(**{"c-sock": (order, [])})
    route = next(r for r in p.routes if r.owner_id == "c-sock")
    assert route.stops == order
    assert validate_routing(p, ctx()) == []
    with pytest.raises(ValueError, match="hoán vị"):
        route_circuits(GRAPH, [CIRCUITS[0]], DEVICES, all_params(), {"c-sock": (["out-0"], [])})


def test_lock_conflicts():
    p = payload()
    route = next(r for r in p.routes if r.owner_id == "c-sock")
    locked = route.model_copy(
        update={"meta": route.meta.model_copy(update={"locked_fields": ["stops"]})}
    )
    others = [r for r in p.routes if r.owner_id != "c-sock"]
    previous = p.model_copy(update={"routes": [locked, *others]})
    changed = with_route(p, route.owner_id, stops=list(reversed(route.stops)))
    (issue,) = lock_conflicts(previous, changed)
    assert (issue.code, issue.data["path"]) == (ErrorCode.LOCK_CONFLICT.value, "stops")
    dropped = p.model_copy(update={"routes": others})
    assert [i.code for i in lock_conflicts(previous, dropped)] == ["LOCK_CONFLICT"]
    assert lock_conflicts(previous, p) == []
