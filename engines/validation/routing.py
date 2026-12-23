"""Kiểm tra phương án đi tuyến Phase 3 (docs/architecture.md §12.4 ``routing_validate``).

Engine thuần: nhận ``RoutingPayload``, mạch/feeder của phương án tủ đã duyệt, hộp vật cản và zone
bị cấm của đồ thị đi tuyến (``RoutingGraph.obstacles``/``forbidden_zones``) và payload revision
trước (để kiểm trường khóa). Các nhóm:

| Nhóm | ``checked_rules`` | Mã |
|---|---|---|
| Phủ tuyến | ``routing.coverage`` | ``NO_ROUTE``, ``ROUTE_INVALID`` (``duplicate_route``, ``unknown_owner``, ``duplicate_id``) |
| Liên tục | ``routing.continuity`` | ``ROUTE_INVALID`` (``empty_route``, ``discontinuous``, ``length_mismatch``) |
| Trực giao | ``routing.orthogonal`` | ``ROUTE_INVALID`` (``not_orthogonal``) |
| Vùng cấm | ``routing.forbidden`` | ``ROUTE_THROUGH_FORBIDDEN_ZONE`` |
| Stops | ``routing.stops`` | ``ROUTE_INVALID`` (``stop_not_in_circuit``, ``stops_mismatch``, ``panel_mismatch``) |
| Ống/máng | ``routing.containments`` | ``ROUTE_INVALID`` (``segment_without_containment``, ``unknown_containment``, ``containment_routes_mismatch``) |
| Via | ``routing.via_points`` | ``ROUTE_INVALID`` (``via_point_not_on_route``) |
| Khóa | ``routing.locks`` | ``LOCK_CONFLICT`` |

Sai số so khớp tọa độ 1 mm (§12.4) — dung sai mô hình hóa, không phải giá trị kỹ thuật điện.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from contracts.common import ErrorCode, Issue, Point3, Severity
from contracts.panels import Circuit, Feeder
from contracts.routing import Route, RouteSegment, RoutingPayload
from engines.routing.graph import COORD_EPS_M, Node, VoidSpan, segment_hits_box
from engines.routing.router import shared_containments
from engines.validation.panels import _issue, has_errors, path_value

__all__ = [
    "CHECKED_RULES",
    "ENTITY_SECTIONS",
    "RoutingCheckContext",
    "has_errors",
    "lock_conflicts",
    "validate_routing",
]

CHECKED_RULES = [
    "routing.coverage",
    "routing.continuity",
    "routing.orthogonal",
    "routing.forbidden",
    "routing.stops",
    "routing.containments",
    "routing.via_points",
    "routing.locks",
]

# section → (entity_type, trường id)
ENTITY_SECTIONS: dict[str, tuple[str, str]] = {
    "routes": ("route", "route_id"),
    "containments": ("containment", "containment_id"),
    "risers": ("riser", "riser_id"),
}

TOL_M = COORD_EPS_M  # 1 mm


@dataclass
class RoutingCheckContext:
    circuits: Sequence[Circuit]
    feeders: Sequence[Feeder]
    obstacles: Sequence[tuple[Node, Node, str]] = ()
    forbidden_zones: frozenset[str] = frozenset()
    # cạnh nối thiết bị sát cột/dầm mà đồ thị miễn cho đúng vật cản đó (RoutingGraph.exempt_spans)
    exempt_spans: Sequence[tuple[Node, Node, str]] = ()
    voids: Sequence[VoidSpan] = ()  # khoảng thông tầng (RoutingGraph.voids, M24)


def _n(p: Point3) -> Node:
    return (p.x, p.y, p.z)


def _manhattan(a: Point3, b: Point3) -> float:
    return abs(a.x - b.x) + abs(a.y - b.y) + abs(a.z - b.z)


def _invalid(check: str, message: str, route: Route | None = None, **data: Any) -> Issue:
    return _issue(
        ErrorCode.ROUTE_INVALID,
        message,
        "route" if route is not None else data.pop("entity_type", None),
        route.route_id if route is not None else data.pop("entity_id", None),
        check=check,
        **data,
    )


def _name(route: Route) -> str:
    return f"{route.owner_type} {route.owner_id}"


# --- phủ tuyến -------------------------------------------------------------------------------


def _coverage(payload: RoutingPayload, ctx: RoutingCheckContext) -> list[Issue]:
    issues: list[Issue] = []
    for rid, n in sorted(Counter(r.route_id for r in payload.routes).items()):
        if n > 1:
            issues.append(
                _invalid(
                    "duplicate_id",
                    f"route_id {rid} lặp {n} lần",
                    entity_type="route",
                    entity_id=rid,
                )
            )
    owners = Counter((r.owner_type, r.owner_id) for r in payload.routes)
    circuits = {c.circuit_id for c in ctx.circuits}
    feeders = {f.feeder_id for f in ctx.feeders}
    for (owner_type, owner_id), n in sorted(owners.items()):
        known = circuits if owner_type == "circuit" else feeders
        if owner_id not in known:
            issues.append(
                _invalid(
                    "unknown_owner",
                    f"Route của {owner_type} {owner_id} không có trong phương án tủ đã duyệt",
                    entity_type=owner_type,
                    entity_id=owner_id,
                )
            )
        elif n > 1:
            issues.append(
                _invalid(
                    "duplicate_route",
                    f"{owner_type} {owner_id} có {n} route (phải đúng một)",
                    entity_type=owner_type,
                    entity_id=owner_id,
                )
            )
    for circuit in sorted(ctx.circuits, key=lambda c: c.circuit_id):
        if circuit.kind == "spare" or not circuit.device_ids:
            continue
        if ("circuit", circuit.circuit_id) not in owners:
            issues.append(
                _issue(
                    ErrorCode.NO_ROUTE,
                    f"Mạch '{circuit.name}' chưa có tuyến",
                    "circuit",
                    circuit.circuit_id,
                )
            )
    for feeder in sorted(ctx.feeders, key=lambda f: f.feeder_id):
        if ("feeder", feeder.feeder_id) not in owners:
            supply = feeder.upstream_panel_id is None
            issues.append(
                _issue(
                    ErrorCode.NO_ROUTE,
                    f"Feeder '{feeder.name}' chưa có tuyến"
                    + (" (từ điểm đấu nối nguồn, ngoài đồ thị)" if supply else ""),
                    "feeder",
                    feeder.feeder_id,
                    severity=Severity.WARNING if supply else Severity.ERROR,
                )
            )
    return issues


# --- hình học route ------------------------------------------------------------------------


def _continuity(route: Route) -> list[Issue]:
    segs = route.segments
    if not segs:
        return [_invalid("empty_route", f"Route của {_name(route)} không có đoạn nào", route)]
    issues: list[Issue] = []
    for a, b in zip(segs, segs[1:], strict=False):
        gap = _manhattan(a.end, b.start)
        if gap > TOL_M:
            issues.append(
                _invalid(
                    "discontinuous",
                    f"Route của {_name(route)} đứt giữa đoạn {a.segment_id} và {b.segment_id} "
                    f"(hở {gap:.3f} m)",
                    route,
                    segment_id=b.segment_id,
                    gap_m=round(gap, 6),
                )
            )
    for s in segs:
        if abs(s.length_m - _manhattan(s.start, s.end)) > TOL_M:
            issues.append(
                _invalid(
                    "length_mismatch",
                    f"Đoạn {s.segment_id}: length_m không khớp tọa độ",
                    route,
                    segment_id=s.segment_id,
                )
            )
    total = sum(s.length_m for s in segs)
    if (
        abs(route.length_geometric_m - total) > TOL_M * len(segs)
        or abs(route.length_total_m - route.length_geometric_m - route.length_allowance_m) > TOL_M
    ):
        issues.append(
            _invalid(
                "length_mismatch",
                f"Chiều dài route của {_name(route)} không khớp tổng đoạn + dự phòng",
                route,
            )
        )
    return issues


def _orthogonal(route: Route) -> list[Issue]:
    issues: list[Issue] = []
    for s in route.segments:
        axes = sum(
            1 for k in ("x", "y", "z") if abs(getattr(s.start, k) - getattr(s.end, k)) > TOL_M
        )
        if axes != 1:
            issues.append(
                _invalid(
                    "not_orthogonal",
                    f"Đoạn {s.segment_id} của {_name(route)} không song song một trục X/Y/Z",
                    route,
                    segment_id=s.segment_id,
                )
            )
    return issues


def _exempted(
    a: Node, b: Node, lo: Node, hi: Node, spans: Sequence[tuple[Node, Node, str]], element_id: str
) -> bool:
    """Phần đoạn [a, b] nằm trong hộp được các cạnh miễn của chính vật cản đó phủ kín.

    Tính theo phần phủ vì router gộp các cạnh thẳng hàng (hai bên thiết bị) thành một đoạn."""
    axes = [k for k in range(3) if abs(a[k] - b[k]) > TOL_M]
    if len(axes) != 1:
        return False
    k = axes[0]
    start, end = max(min(a[k], b[k]), lo[k]), min(max(a[k], b[k]), hi[k])
    covers = sorted(
        (min(p[k], q[k]), max(p[k], q[k]))
        for p, q, oid in spans
        if oid == element_id
        and all(abs(n[j] - a[j]) <= TOL_M for n in (p, q) for j in range(3) if j != k)
    )
    for low, high in covers:
        if low > start + TOL_M:
            break
        start = max(start, high)
    return start >= end - TOL_M


def _forbidden(route: Route, ctx: RoutingCheckContext) -> list[Issue]:
    issues: list[Issue] = []
    for s in route.segments:
        if s.zone in ctx.forbidden_zones:
            issues.append(
                _issue(
                    ErrorCode.ROUTE_THROUGH_FORBIDDEN_ZONE,
                    f"Đoạn {s.segment_id} của {_name(route)} đi trong vùng cấm '{s.zone}'",
                    "route",
                    route.route_id,
                    segment_id=s.segment_id,
                    zone=s.zone,
                )
            )
        a, b = _n(s.start), _n(s.end)
        for void in ctx.voids:
            crossed = void.crossed_m(a, b)
            if crossed > 2 * TOL_M:
                issues.append(
                    _issue(
                        ErrorCode.ROUTE_THROUGH_FORBIDDEN_ZONE,
                        f"Đoạn {s.segment_id} của {_name(route)} băng qua khoảng thông tầng "
                        f"{crossed:.2f} m",
                        "route",
                        route.route_id,
                        segment_id=s.segment_id,
                        space_id=void.space_id,
                        check="void",
                    )
                )
        for lo, hi, element_id in ctx.obstacles:
            if segment_hits_box(a, b, lo, hi) and not _exempted(
                a, b, lo, hi, ctx.exempt_spans, element_id
            ):
                issues.append(
                    _issue(
                        ErrorCode.ROUTE_THROUGH_FORBIDDEN_ZONE,
                        f"Đoạn {s.segment_id} của {_name(route)} xuyên vật cản {element_id}",
                        "route",
                        route.route_id,
                        segment_id=s.segment_id,
                        element_id=element_id,
                    )
                )
    return issues


def _stops(route: Route, ctx: RoutingCheckContext) -> list[Issue]:
    issues: list[Issue] = []
    if route.owner_type == "circuit":
        circuit = next((c for c in ctx.circuits if c.circuit_id == route.owner_id), None)
        if circuit is None:
            return []
        if route.from_panel_id != circuit.panel_id:
            issues.append(
                _invalid(
                    "panel_mismatch",
                    f"Route của {_name(route)} không xuất phát từ tủ của mạch",
                    route,
                )
            )
        members = set(circuit.device_ids)
        for stop in route.stops:
            if stop not in members:
                issues.append(
                    _invalid(
                        "stop_not_in_circuit",
                        f"Stop {stop} của {_name(route)} không phải thiết bị của mạch",
                        route,
                        device_id=stop,
                    )
                )
        if len(set(route.stops)) != len(route.stops) or not members <= set(route.stops):
            issues.append(
                _invalid(
                    "stops_mismatch",
                    f"Stops của {_name(route)} phải đi qua mỗi thiết bị của mạch đúng một lần",
                    route,
                    missing=sorted(members - set(route.stops)),
                )
            )
    else:
        feeder = next((f for f in ctx.feeders if f.feeder_id == route.owner_id), None)
        if feeder is None:
            return []
        if route.from_panel_id != feeder.upstream_panel_id or route.stops != [
            feeder.downstream_panel_id
        ]:
            issues.append(
                _invalid(
                    "panel_mismatch",
                    f"Route của {_name(route)} phải nối tủ cấp trên → tủ cấp dưới của feeder",
                    route,
                )
            )
    return issues


def _on_segment(p: Point3, s: RouteSegment) -> bool:
    for k in ("x", "y", "z"):
        lo, hi = sorted((getattr(s.start, k), getattr(s.end, k)))
        if not lo - TOL_M <= getattr(p, k) <= hi + TOL_M:
            return False
    return True


def _via(route: Route) -> list[Issue]:
    return [
        _invalid(
            "via_point_not_on_route",
            f"Route của {_name(route)} không đi qua điểm via ({p.x:.3f}, {p.y:.3f}, {p.z:.3f})",
            route,
            via_point=p.model_dump(mode="json"),
        )
        for p in route.via_points
        if not any(_on_segment(p, s) for s in route.segments)
    ]


# --- ống/máng --------------------------------------------------------------------------------


def _containments(payload: RoutingPayload) -> list[Issue]:
    issues: list[Issue] = []
    runs = {c.containment_id: c for c in payload.containments}
    for cid, n in sorted(Counter(c.containment_id for c in payload.containments).items()):
        if n > 1:
            issues.append(
                _invalid(
                    "duplicate_id",
                    f"containment_id {cid} lặp {n} lần",
                    entity_type="containment",
                    entity_id=cid,
                )
            )
    for route in payload.routes:
        for s in route.segments:
            if s.containment_id is None:
                issues.append(
                    _invalid(
                        "segment_without_containment",
                        f"Đoạn {s.segment_id} của {_name(route)} chưa gán ống/máng",
                        route,
                        segment_id=s.segment_id,
                    )
                )
            elif s.containment_id not in runs:
                issues.append(
                    _invalid(
                        "unknown_containment",
                        f"Đoạn {s.segment_id} tham chiếu ống/máng {s.containment_id} không có",
                        route,
                        segment_id=s.segment_id,
                        containment_id=s.containment_id,
                    )
                )
    passing = shared_containments(payload.routes)
    for cid, run in sorted(runs.items()):
        expected = sorted(passing.get(cid, []))
        if sorted(run.route_ids) != expected:
            issues.append(
                _invalid(
                    "containment_routes_mismatch",
                    f"Ống/máng {cid} khai báo route_ids khác các route thực sự đi qua",
                    entity_type="containment",
                    entity_id=cid,
                    declared=sorted(run.route_ids),
                    actual=expected,
                )
            )
    return issues


# --- khóa ------------------------------------------------------------------------------------


def lock_conflicts(previous: RoutingPayload, current: RoutingPayload) -> list[Issue]:
    """Trường kỹ sư đã khóa (``meta.locked_fields``) bị đổi hoặc thực thể bị xóa → ``LOCK_CONFLICT``."""
    issues: list[Issue] = []
    for section, (entity_type, id_field) in ENTITY_SECTIONS.items():
        if section == "risers":
            continue
        new = {getattr(e, id_field): e for e in getattr(current, section)}
        for entity in getattr(previous, section):
            locked = entity.meta.locked_fields
            if not locked:
                continue
            key = getattr(entity, id_field)
            after = new.get(key)
            if after is None:
                issues.append(
                    _issue(
                        ErrorCode.LOCK_CONFLICT,
                        f"{entity_type} {key} có trường đã khóa nhưng bị xóa",
                        entity_type,
                        key,
                    )
                )
                continue
            a, b = entity.model_dump(mode="json"), after.model_dump(mode="json")
            for path in locked:
                if path_value(a, path) != path_value(b, path):
                    issues.append(
                        _issue(
                            ErrorCode.LOCK_CONFLICT,
                            f"Trường {path} của {entity_type} {key} đã được kỹ sư khóa",
                            entity_type,
                            key,
                            path=path,
                        )
                    )
    return issues


def validate_routing(
    payload: RoutingPayload,
    ctx: RoutingCheckContext,
    previous: RoutingPayload | None = None,
) -> list[Issue]:
    issues = _coverage(payload, ctx)
    for route in sorted(payload.routes, key=lambda r: r.route_id):
        issues += _continuity(route)
        issues += _orthogonal(route)
        issues += _forbidden(route, ctx)
        issues += _stops(route, ctx)
        issues += _via(route)
    issues += _containments(payload)
    if previous is not None:
        issues += lock_conflicts(previous, payload)
    return issues
