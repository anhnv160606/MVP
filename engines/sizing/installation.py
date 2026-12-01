"""Bước 3.3 ``sizing_assign_installation`` (§12.6): điều kiện lắp đặt của từng tuyến.

Với mỗi đoạn của route:

- ``InstallMethod`` từ bảng ``phuong_phap_lap_dat``: dòng có ``zone ∈ vung_ap_dung``,
  ``containment.kind ∈ kieu_ong_mang`` (``'none'`` khi đoạn không có ống/máng) và
  ``containment.install ∈ kieu_lap`` (bỏ qua khi không có ống/máng). Nhiều dòng khớp → phương
  pháp đứng trước theo thứ tự A1, A2, B1, … (ghi chú vào ``notes``).
- ``ambient_c`` = ``quy_tac_tuyen_day.nhiet_do_moi_truong_c`` của zone; ``k_temperature`` tra
  ``he_so_hieu_chinh_nhiet_do`` (môi trường ``dat`` với D1/D2, còn lại ``khong_khi``) ở
  nhiệt độ bằng hoặc cao hơn gần nhất (thiên an toàn).
- ``k_grouping``: số route có đoạn cùng ``containment_id`` chồng lên đoạn này; 1 mạch → 1,0;
  nhiều mạch → tra ``he_so_nhom_mach`` (dòng có phương pháp trong ``ma_phuong_phap``, ``so_mach``
  nhỏ nhất ≥ n; nhiều kiểu bố trí → hệ số nhỏ nhất).
- ``k_total = k_temperature × k_grouping × k_other``; **đoạn có k_total nhỏ nhất** là
  ``governing_segment_id`` (hòa → đoạn đứng trước).

Cách điện để tra hệ số nhiệt: trong các cách điện có cả ở bảng ``kha_nang_mang_dong_cap`` và
catalog cáp, chọn cách điện cho ``k_total`` nhỏ nhất của route (thiên an toàn; hòa → tên).
Bước 3.4 chỉ chọn cáp cùng cách điện đó.

Thiếu cả bảng → ``PlaybookBlocked``; thiếu dòng cho một route → issue ``PLAYBOOK_MISSING_DATA``
và bỏ route đó. Hàm thuần, không I/O.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field

from contracts.common import Issue, MissingData, Point3
from contracts.routing import ContainmentRun, Route, RouteSegment
from contracts.sizing import INSTALL_METHODS, InstallationCondition, InstallMethod, SizingWorkspace
from engines.circuits.common import PlaybookBlocked
from engines.sizing.common import as_float, as_list, missing

TOL_M = 1e-3
BURIED_METHODS = ("D1", "D2")


class RouteMissing(Exception):
    def __init__(self, issue: Issue):
        super().__init__(issue.message)
        self.issue = issue


@dataclass
class _SegmentFactor:
    segment: RouteSegment
    method: InstallMethod
    ambient_c: float
    k_temperature: float
    grouped: int
    k_grouping: float
    k_total: float
    notes: list[str] = field(default_factory=list)


def _table_missing(table: str) -> MissingData:
    return MissingData(
        entity_type="playbook_table",
        entity_id=table,
        field="rows",
        source="playbook",
        reason=f"bảng {table} chưa có dữ liệu",
    )


def cable_insulations(ws: SizingWorkspace) -> list[str]:
    """Cách điện có cả trong bảng Iz và catalog cáp (sắp xếp)."""
    in_table = {str(r.get("cach_dien")) for r in ws.playbook.ampacity}
    in_catalog = {
        str(item.specs.get("insulation"))
        for item in ws.playbook.catalog
        if item.category == "cable"
    }
    return sorted(in_table & in_catalog)


def require_tables(ws: SizingWorkspace) -> None:
    pb = ws.playbook
    absent = [
        _table_missing(name)
        for name, rows in (
            ("phuong_phap_lap_dat", pb.install_methods),
            ("kha_nang_mang_dong_cap", pb.ampacity),
            ("he_so_hieu_chinh_nhiet_do", pb.temperature_factors),
            ("he_so_nhom_mach", pb.grouping_factors),
            ("quy_tac_tuyen_day", pb.routing_rules),
        )
        if not rows
    ]
    if not absent and not cable_insulations(ws):
        absent.append(
            MissingData(
                entity_type="playbook_table",
                entity_id="danh_muc_day_cap",
                field="cach_dien",
                source="playbook",
                reason="không có cách điện chung giữa catalog cáp và kha_nang_mang_dong_cap",
            )
        )
    if absent:
        raise PlaybookBlocked(absent)


def _xyz(point: Point3) -> tuple[float, float, float]:
    return (point.x, point.y, point.z)


def _axis(seg: RouteSegment) -> int | None:
    start, end = _xyz(seg.start), _xyz(seg.end)
    diffs = [abs(end[i] - start[i]) for i in range(3)]
    best = max(range(3), key=lambda i: diffs[i])
    return best if diffs[best] > TOL_M else None


def _overlap(a: RouteSegment, b: RouteSegment) -> bool:
    axis = _axis(a)
    if axis is None or axis != _axis(b):
        return False
    a0, a1, b0, b1 = _xyz(a.start), _xyz(a.end), _xyz(b.start), _xyz(b.end)
    for i in range(3):
        if i != axis and abs(a0[i] - b0[i]) > TOL_M:
            return False
    lo_a, hi_a = sorted((a0[axis], a1[axis]))
    lo_b, hi_b = sorted((b0[axis], b1[axis]))
    return min(hi_a, hi_b) - max(lo_a, lo_b) > TOL_M


def grouped_counts(routes: Sequence[Route]) -> dict[str, int]:
    """Số route mang tải đi chung containment tại từng đoạn (theo segment_id)."""
    by_containment: dict[str, list[tuple[str, RouteSegment]]] = defaultdict(list)
    for route in routes:
        for seg in route.segments:
            if seg.containment_id:
                by_containment[seg.containment_id].append((route.route_id, seg))
    counts: dict[str, int] = {}
    for route in routes:
        for seg in route.segments:
            sharing = {route.route_id}
            for other_route, other in by_containment.get(seg.containment_id or "", ()):
                if other_route != route.route_id and _overlap(seg, other):
                    sharing.add(other_route)
            counts[seg.segment_id] = len(sharing)
    return counts


def _method(
    ws: SizingWorkspace, route: Route, seg: RouteSegment, containment: ContainmentRun | None
) -> tuple[InstallMethod, list[str]]:
    kind = containment.kind if containment else "none"
    install = containment.install if containment else None
    matches = [
        str(row["ma_phuong_phap"])
        for row in ws.playbook.install_methods
        if seg.zone in as_list(row.get("vung_ap_dung"))
        and kind in as_list(row.get("kieu_ong_mang"))
        and (install is None or install in as_list(row.get("kieu_lap")))
        and row.get("ma_phuong_phap") in INSTALL_METHODS
    ]
    if not matches:
        raise RouteMissing(
            missing(
                f"Không có phương pháp lắp đặt cho zone '{seg.zone}', ống/máng '{kind}', "
                f"kiểu lắp '{install}' (bảng phuong_phap_lap_dat)",
                entity_type="route",
                entity_id=route.route_id,
                data={
                    "segment_id": seg.segment_id,
                    "zone": seg.zone,
                    "kind": kind,
                    "install": install,
                    "table": "phuong_phap_lap_dat",
                },
            )
        )
    ordered = sorted(set(matches), key=INSTALL_METHODS.index)
    notes = (
        [f"Đoạn {seg.segment_id}: nhiều phương pháp khớp {ordered}, chọn {ordered[0]}"]
        if len(ordered) > 1
        else []
    )
    method: InstallMethod = ordered[0]  # type: ignore[assignment]
    return method, notes


def _ambient(ws: SizingWorkspace, route: Route, seg: RouteSegment) -> float:
    for row in ws.playbook.routing_rules:
        if row.get("vung") == seg.zone:
            value = as_float(row.get("nhiet_do_moi_truong_c"))
            if value is not None:
                return value
            break
    raise RouteMissing(
        missing(
            f"Thiếu nhiệt độ môi trường của zone '{seg.zone}' (quy_tac_tuyen_day.nhiet_do_moi_truong_c)",
            entity_type="route",
            entity_id=route.route_id,
            data={"segment_id": seg.segment_id, "zone": seg.zone, "table": "quy_tac_tuyen_day"},
        )
    )


def _k_temperature(
    ws: SizingWorkspace, route: Route, insulation: str, method: str, ambient_c: float
) -> float:
    medium = "dat" if method in BURIED_METHODS else "khong_khi"
    rows = [
        (as_float(r.get("nhiet_do_c")), as_float(r.get("he_so")))
        for r in ws.playbook.temperature_factors
        if r.get("cach_dien") == insulation and r.get("moi_truong") == medium
    ]
    above = sorted(
        (t, k) for t, k in rows if t is not None and k is not None and t >= ambient_c - 1e-9
    )
    if not above:
        raise RouteMissing(
            missing(
                f"Thiếu hệ số hiệu chỉnh nhiệt độ cho {insulation}/{medium} ở {ambient_c:g} °C "
                "(bảng he_so_hieu_chinh_nhiet_do)",
                entity_type="route",
                entity_id=route.route_id,
                data={
                    "insulation": insulation,
                    "medium": medium,
                    "ambient_c": ambient_c,
                    "table": "he_so_hieu_chinh_nhiet_do",
                },
            )
        )
    return above[0][1]


def _k_grouping(
    ws: SizingWorkspace, route: Route, method: str, grouped: int
) -> tuple[float, list[str]]:
    if grouped <= 1:
        return 1.0, []
    by_layout: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for row in ws.playbook.grouping_factors:
        n = as_float(row.get("so_mach"))
        k = as_float(row.get("he_so"))
        if n is None or k is None or method not in as_list(row.get("ma_phuong_phap")):
            continue
        by_layout[str(row.get("kieu_bo_tri"))].append((int(n), k))
    if not by_layout:
        raise RouteMissing(
            missing(
                f"Thiếu hệ số nhóm mạch cho phương pháp {method} (bảng he_so_nhom_mach)",
                entity_type="route",
                entity_id=route.route_id,
                data={"method": method, "grouped_circuits": grouped, "table": "he_so_nhom_mach"},
            )
        )
    notes: list[str] = []
    factors: list[float] = []
    for layout, rows in sorted(by_layout.items()):
        rows.sort()
        at_least = [k for n, k in rows if n >= grouped]
        if at_least:
            factors.append(at_least[0])
        else:
            factors.append(rows[-1][1])
            notes.append(
                f"he_so_nhom_mach '{layout}' chỉ tới {rows[-1][0]} mạch < {grouped}: dùng dòng lớn nhất"
            )
    return min(factors), notes


def _segment_factors(
    ws: SizingWorkspace,
    route: Route,
    insulation: str,
    containments: dict[str, ContainmentRun],
    counts: dict[str, int],
) -> list[_SegmentFactor]:
    factors = []
    for seg in route.segments:
        containment = containments.get(seg.containment_id or "")
        method, notes = _method(ws, route, seg, containment)
        ambient = _ambient(ws, route, seg)
        k_t = _k_temperature(ws, route, insulation, method, ambient)
        grouped = counts.get(seg.segment_id, 1)
        k_g, g_notes = _k_grouping(ws, route, method, grouped)
        factors.append(
            _SegmentFactor(seg, method, ambient, k_t, grouped, k_g, k_t * k_g, notes + g_notes)
        )
    return factors


def assign_route(
    ws: SizingWorkspace,
    route: Route,
    containments: dict[str, ContainmentRun],
    counts: dict[str, int],
) -> tuple[InstallationCondition, list[str]]:
    """Điều kiện lắp đặt của một route; ném ``RouteMissing`` khi thiếu dữ liệu playbook."""
    if not route.segments:
        raise RouteMissing(
            missing(
                "Route không có đoạn nào để xác định điều kiện lắp đặt",
                entity_type="route",
                entity_id=route.route_id,
            )
        )
    best: tuple[float, str, list[_SegmentFactor]] | None = None
    last_error: RouteMissing | None = None
    for insulation in cable_insulations(ws):
        try:
            factors = _segment_factors(ws, route, insulation, containments, counts)
        except RouteMissing as error:
            last_error = error
            continue
        worst = min(f.k_total for f in factors)
        if best is None or worst < best[0] - 1e-12:
            best = (worst, insulation, factors)
    if best is None:
        assert last_error is not None
        raise last_error
    _, insulation, factors = best
    governing = factors[0]
    for f in factors[1:]:
        if f.k_total < governing.k_total - 1e-12:
            governing = f
    notes = [n for f in factors for n in f.notes]
    condition = InstallationCondition(
        route_id=route.route_id,
        governing_segment_id=governing.segment.segment_id,
        method=governing.method,
        ambient_c=governing.ambient_c,
        k_temperature=governing.k_temperature,
        grouped_circuits=governing.grouped,
        k_grouping=governing.k_grouping,
        k_other=1.0,
        k_total=governing.k_total,
        insulation=insulation,
    )
    return condition, notes


def assign_installation(
    ws: SizingWorkspace, route_ids: Sequence[str] | None = None
) -> tuple[list[InstallationCondition], list[Issue]]:
    """3.3: điều kiện lắp đặt cho các route (None = mọi route), theo thứ tự route_id."""
    require_tables(ws)
    routes = ws.routing.routes
    known = {r.route_id: r for r in routes}
    selected = sorted(known) if route_ids is None else list(dict.fromkeys(route_ids))
    unknown = [rid for rid in selected if rid not in known]
    if unknown:
        raise ValueError(f"route_id không có trong bản routing đã duyệt: {unknown}")
    containments = {c.containment_id: c for c in ws.routing.containments}
    counts = grouped_counts(routes)
    conditions: list[InstallationCondition] = []
    issues: list[Issue] = []
    for rid in selected:
        try:
            condition, _notes = assign_route(ws, known[rid], containments, counts)
        except RouteMissing as error:
            issues.append(error.issue)
            continue
        conditions.append(condition)
    return conditions, issues


__all__ = [
    "RouteMissing",
    "assign_installation",
    "assign_route",
    "grouped_counts",
    "require_tables",
]
