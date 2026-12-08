"""Bước 3.8 (§13.6): kích thước ống luồn và máng cáp.

- Diện tích một sợi cáp ``A = π·D²/4`` (D = ``cable.outer_diameter_mm``). Cáp một lõi
  (``cores == 1``): mỗi tuyến đi ``số pha + 2`` sợi (pha, N, PE) cùng đường kính (thiên an toàn);
  cáp nhiều lõi: một sợi.
- Tổng diện tích lấy tại điểm có nhiều cáp nhất dọc ống/máng (đoạn route có
  ``containment_id`` = ống/máng); MVP dùng một kích thước cho cả ``ContainmentRun``.
- Ống (``conduit``): ống nhỏ nhất (``install`` ∈ ``install_kinds``) thỏa
  ``Σ A ≤ HE_SO_LAP_DAY_ONG_PCT/100 · π·d²/4`` và ``d ≥ HE_SO_DUONG_KINH_ONG · D_max``.
- Máng (``tray`` → catalog loại tray/ladder, ``trunking`` → trunking): nhỏ nhất thỏa
  ``Σ A ≤ HE_SO_LAP_DAY_MANG_PCT/100 · usable_area_mm2``.
- Không có cỡ đủ → ``CONTAINMENT_OVERFILL``; catalog không có mục nào đúng loại/kiểu lắp →
  ``PLAYBOOK_MISSING_DATA``.

Hàm thuần.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from contracts.common import ErrorCode, Issue, Point3, Severity
from contracts.playbook import CatalogItem
from contracts.routing import ContainmentRun, RouteSegment
from contracts.sizing import ContainmentSizing, LineSizing, SizingWorkspace
from engines.sizing.common import as_float, as_list, missing, require_params, sizing_meta

FILL_CONDUIT = "HE_SO_LAP_DAY_ONG_PCT"
FILL_TRAY = "HE_SO_LAP_DAY_MANG_PCT"
DIAMETER_RATIO = "HE_SO_DUONG_KINH_ONG"
TRAY_KINDS = {"tray": ("tray", "ladder"), "trunking": ("trunking",)}
TOL = 1e-6


def conductor_count(line: LineSizing) -> int:
    return 1 if line.cable.cores > 1 else len(line.phases) + 2


def cable_area_mm2(line: LineSizing) -> float:
    return math.pi * line.cable.outer_diameter_mm**2 / 4 * conductor_count(line)


def _xyz(point: Point3) -> tuple[float, float, float]:
    return (point.x, point.y, point.z)


def _on(seg: RouteSegment, q: tuple[float, float, float]) -> bool:
    a, b = _xyz(seg.start), _xyz(seg.end)
    return all(min(a[k], b[k]) - TOL <= q[k] <= max(a[k], b[k]) + TOL for k in range(3))


def _probe_points(segments: Sequence[RouteSegment]) -> list[tuple[float, float, float]]:
    """Trung điểm của mọi đoạn con giữa các đầu mút nằm trên từng đoạn."""
    ends = [p for s in segments for p in (_xyz(s.start), _xyz(s.end))]
    points: list[tuple[float, float, float]] = []
    for s in segments:
        a = _xyz(s.start)
        on = sorted({round(sum(abs(p[k] - a[k]) for k in range(3)), 9) for p in ends if _on(s, p)})
        b = _xyz(s.end)
        length = sum(abs(b[k] - a[k]) for k in range(3))
        if length <= TOL:
            continue
        for t0, t1 in zip(on, on[1:], strict=False):
            if t1 - t0 <= TOL:
                continue
            t = (t0 + t1) / 2 / length
            points.append(tuple(a[k] + (b[k] - a[k]) * t for k in range(3)))  # type: ignore[arg-type]
    return points


def governing_route_ids(
    ws: SizingWorkspace, run: ContainmentRun, area: dict[str, float]
) -> list[str]:
    """Các route đi chung tại điểm có tổng diện tích cáp lớn nhất của ống/máng."""
    tagged = [
        (r.route_id, s)
        for r in ws.routing.routes
        if r.route_id in run.route_ids and r.route_id in area
        for s in r.segments
        if s.containment_id == run.containment_id
    ]
    if not tagged:
        return sorted(rid for rid in run.route_ids if rid in area)
    best: tuple[float, list[str]] = (-1.0, [])
    for q in _probe_points([s for _rid, s in tagged]):
        ids = sorted({rid for rid, s in tagged if _on(s, q)})
        total = sum(area[rid] for rid in ids)
        if total > best[0] + TOL:
            best = (total, ids)
    return best[1] or sorted({rid for rid, _s in tagged})


def _candidates(ws: SizingWorkspace, run: ContainmentRun) -> tuple[list[CatalogItem], str]:
    if run.kind == "conduit":
        category, kinds = "conduit", None
    else:
        category, kinds = "tray", TRAY_KINDS[run.kind]
    items = [
        i
        for i in ws.playbook.catalog
        if i.category == category
        and (kinds is None or i.specs.get("kind") in kinds)
        and run.install in as_list(i.specs.get("install_kinds"))
    ]
    return items, ("ong_luon_day" if category == "conduit" else "mang_cap")


def _size_run(
    ws: SizingWorkspace,
    run: ContainmentRun,
    lines: dict[str, LineSizing],
    params: dict[str, float],
    locked_catalog_id: str | None = None,
) -> tuple[ContainmentSizing | None, list[Issue]]:
    run_lines = [lines[rid] for rid in run.route_ids if rid in lines]
    if not run_lines:
        return None, []
    area = {line.route_id: cable_area_mm2(line) for line in run_lines}
    governing = governing_route_ids(ws, run, area)
    total = sum(area[rid] for rid in governing)
    d_max = max(lines[rid].cable.outer_diameter_mm for rid in governing)
    items, table = _candidates(ws, run)
    if locked_catalog_id is not None:
        # Kỹ sư đã khóa cỡ ống/máng (F027): chỉ xét đúng mục đó (cùng nhóm catalog).
        category = "conduit" if run.kind == "conduit" else "tray"
        items = [
            i
            for i in ws.playbook.catalog
            if i.category == category and i.catalog_id == locked_catalog_id
        ]
    fill_limit = params[FILL_CONDUIT if run.kind == "conduit" else FILL_TRAY]
    data: dict[str, Any] = {
        "kind": run.kind,
        "install": run.install,
        "cable_area_mm2": round(total, 3),
        "cable_max_diameter_mm": d_max,
        "governing_route_ids": governing,
        "fill_limit_pct": fill_limit,
        "table": table,
    }
    if locked_catalog_id is not None:
        data = {**data, "catalog_id": locked_catalog_id, "locked": True}
    if not items:
        return None, [
            missing(
                f"Catalog {table} không có mục {locked_catalog_id} (đã khóa)"
                if locked_catalog_id is not None
                else f"Catalog {table} không có mục loại {run.kind} cho kiểu lắp {run.install}",
                entity_type="containment",
                entity_id=run.containment_id,
                data=data,
            )
        ]
    fit: list[tuple[tuple[float, ...], CatalogItem, float, str]] = []
    incomplete = 0
    for item in items:
        s = item.specs
        if run.kind == "conduit":
            inner, outer = (
                as_float(s.get("inner_diameter_mm")),
                as_float(s.get("outer_diameter_mm")),
            )
            if inner is None:
                incomplete += 1
                continue
            base = math.pi * inner**2 / 4
            if inner + TOL < params[DIAMETER_RATIO] * d_max and locked_catalog_id is None:
                continue
            label = f"D{outer:g}" if outer is not None else item.catalog_id
            key: tuple[float, ...] = (inner, outer or 0.0)
        else:
            usable = as_float(s.get("usable_area_mm2"))
            width, height = as_float(s.get("width_mm")), as_float(s.get("height_mm"))
            if usable is None:
                incomplete += 1
                continue
            base = usable
            label = f"{width:g}×{height:g}" if width and height else item.catalog_id
            key = (usable, width or 0.0, height or 0.0)
        if total <= fill_limit / 100 * base + TOL or locked_catalog_id is not None:
            fit.append((key, item, total / base * 100, label))
    locked_issues: list[Issue] = []
    if locked_catalog_id is not None and fit:
        _key, item, fill, _label = fit[0]
        inner = as_float(item.specs.get("inner_diameter_mm"))
        too_thin = (
            run.kind == "conduit"
            and inner is not None
            and inner + TOL < params[DIAMETER_RATIO] * d_max
        )
        if fill > fill_limit + TOL or too_thin:
            locked_issues.append(
                Issue(
                    code=ErrorCode.CONTAINMENT_OVERFILL,
                    severity=Severity.ERROR,
                    message=f"Cỡ {run.kind} đã khóa {locked_catalog_id} không chứa đủ cáp (lấp đầy "
                    f"{fill:.1f} % / giới hạn {fill_limit:g} %"
                    + (", đường kính trong nhỏ hơn yêu cầu" if too_thin else "")
                    + ")",
                    entity_type="containment",
                    entity_id=run.containment_id,
                    data={**data, "fill_pct": round(fill, 2), "diameter_too_small": too_thin},
                )
            )
    if not fit:
        return None, [
            Issue(
                code=ErrorCode.CONTAINMENT_OVERFILL,
                severity=Severity.ERROR,
                message=f"Không có cỡ {run.kind} trong {table} chứa đủ cáp (lấp đầy ≤ "
                f"{fill_limit:g} %)",
                entity_type="containment",
                entity_id=run.containment_id,
                data={**data, "incomplete_items": incomplete},
            )
        ]
    fit.sort(key=lambda c: (c[0], c[1].catalog_id))
    _key, item, fill, label = fit[0]
    sizing_ids = sorted(line.sizing_id for line in run_lines)
    inputs = {
        **data,
        "cables": {line.sizing_id: line.cable.catalog_id for line in run_lines},
        "diameter_ratio": params[DIAMETER_RATIO],
    }
    return (
        ContainmentSizing(
            containment_id=run.containment_id,
            catalog_id=item.catalog_id,
            kind=run.kind,
            size_label=label,
            fill_pct=round(fill, 2),
            fill_limit_pct=fill_limit,
            cable_sizing_ids=sizing_ids,
            meta=sizing_meta(ws, "containment", run.containment_id, inputs),
        ),
        locked_issues,
    )


def size_containment(
    ws: SizingWorkspace,
    lines: Sequence[LineSizing],
    containment_ids: Sequence[str] | None = None,
    locked: Mapping[str, str] | None = None,
) -> tuple[list[ContainmentSizing], list[Issue]]:
    """3.8 cho các ống/máng (``None`` = tất cả) trên cáp đã chọn (``lines``).

    ``locked``: ``containment_id → catalog_id`` kỹ sư đã khóa (F027): giữ cỡ, kiểm tra lại lấp đầy."""
    locked = locked or {}
    params = require_params(ws, [FILL_CONDUIT, FILL_TRAY, DIAMETER_RATIO])
    runs = sorted(ws.routing.containments, key=lambda c: c.containment_id)
    if containment_ids is not None:
        known = {r.containment_id for r in runs}
        unknown = [cid for cid in containment_ids if cid not in known]
        if unknown:
            raise ValueError(f"containment_id không có trong bản routing đã duyệt: {unknown}")
        runs = [r for r in runs if r.containment_id in set(containment_ids)]
    by_route = {line.route_id: line for line in lines}
    sizings: list[ContainmentSizing] = []
    issues: list[Issue] = []
    for run in runs:
        sizing, run_issues = _size_run(ws, run, by_route, params, locked.get(run.containment_id))
        issues += run_issues
        if sizing is not None:
            sizings.append(sizing)
    return sizings, issues
