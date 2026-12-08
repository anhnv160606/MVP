"""Kiểm tra phương án sizing Phase 3 (docs/architecture.md §12.6 ``sizing_validate``, bước 3.9).

Engine thuần: nhận ``SizingPayload``, ``SizingWorkspace`` (phương án tủ + routing đã duyệt, playbook
đã ghim) và payload revision trước (để kiểm trường khóa). Các nhóm:

| Nhóm | ``checked_rules`` | Mã |
|---|---|---|
| Phủ tuyến | ``sizing.coverage`` | ``NO_ROUTE`` (warning), ``OVERLOAD_COORDINATION_FAILED`` (tuyến có route nhưng chưa có ``LineSizing``) |
| Quá tải | ``sizing.overload`` | ``OVERLOAD_COORDINATION_FAILED`` |
| Sụt áp | ``sizing.voltage_drop`` | ``VOLTAGE_DROP_EXCEEDED`` |
| Ngắn mạch | ``sizing.short_circuit`` | ``BREAKING_CAPACITY_INSUFFICIENT``, ``DISCONNECTION_NOT_ASSURED``, ``THERMAL_WITHSTAND_FAILED`` |
| RCD | ``sizing.rcd_groups`` | ``DISCONNECTION_NOT_ASSURED`` (thiếu lựa chọn/RCCB), ``OVERLOAD_COORDINATION_FAILED`` (``ok=False``) |
| Tủ | ``sizing.cabinets`` | ``CABINET_NOT_FOUND`` (thiếu tủ, thiếu mô đun kể cả dự phòng) |
| Ống/máng | ``sizing.containments`` | ``CONTAINMENT_OVERFILL`` |
| Chọn lọc | ``sizing.selectivity`` | ``SELECTIVITY_NOT_MET`` (warning) |
| Catalog | ``sizing.playbook_verification`` | ``PLAYBOOK_UNVERIFIED`` (warning, mỗi mục catalog một issue) |
| Khóa | ``sizing.locks`` | ``LOCK_CONFLICT`` |

Thiếu tham số ``DU_PHONG_MO_DUN_PCT``/``TI_LE_CHON_LOC`` → ``PLAYBOOK_MISSING_DATA`` (error), không đoán.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from contracts.common import ErrorCode, Issue, Severity
from contracts.playbook import APPROVED_STATUS
from contracts.sizing import LineSizing, SizingPayload, SizingWorkspace
from engines.sizing.cable import line_owners
from engines.validation.panels import _issue, has_errors, path_value

__all__ = [
    "CHECKED_RULES",
    "ENTITY_SECTIONS",
    "has_errors",
    "lock_conflicts",
    "validate_sizing",
]

CHECKED_RULES = [
    "sizing.coverage",
    "sizing.overload",
    "sizing.voltage_drop",
    "sizing.short_circuit",
    "sizing.rcd_groups",
    "sizing.cabinets",
    "sizing.containments",
    "sizing.selectivity",
    "sizing.playbook_verification",
    "sizing.locks",
]

# section → (entity_type, trường id)
ENTITY_SECTIONS: dict[str, tuple[str, str]] = {
    "lines": ("line", "sizing_id"),
    "rcd_selections": ("rcd_group", "rcd_group_id"),
    "panel_selections": ("panel", "panel_id"),
    "containment_sizings": ("containment", "containment_id"),
}

MODULE_SPARE = "DU_PHONG_MO_DUN_PCT"
SELECTIVITY_RATIO = "TI_LE_CHON_LOC"
TOL = 1e-6


def _param(ws: SizingWorkspace, code: str) -> float | None:
    parameter = ws.playbook.parameters.get(code)
    return parameter.value_num if parameter is not None else None


def _missing_param(code: str) -> Issue:
    return _issue(
        ErrorCode.PLAYBOOK_MISSING_DATA,
        f"Thiếu tham số {code} trong tham_so_thiet_ke",
        "design_parameter",
        code,
        table="tham_so_thiet_ke",
    )


def _unresolved_for(payload: SizingPayload, entity_id: str) -> Issue | None:
    return next(
        (
            i
            for i in payload.unresolved
            if i.entity_id == entity_id and i.severity == Severity.ERROR
        ),
        None,
    )


# --- tuyến ------------------------------------------------------------------------------------


def _coverage(payload: SizingPayload, ws: SizingWorkspace) -> list[Issue]:
    issues: list[Issue] = []
    have = {line.owner_id for line in payload.lines}
    routed = {(r.owner_type, r.owner_id) for r in ws.routing.routes}
    for owner in line_owners(ws):
        if owner.owner_id in have:
            continue
        if (owner.owner_type, owner.owner_id) not in routed:
            issues.append(
                _issue(
                    ErrorCode.NO_ROUTE,
                    f"{owner.owner_type} {owner.owner_id} chưa có route: chưa chọn cáp/CB",
                    owner.owner_type,
                    owner.owner_id,
                    severity=Severity.WARNING,
                    check="no_route",
                )
            )
            continue
        cause = _unresolved_for(payload, owner.owner_id)
        issues.append(
            _issue(
                ErrorCode.OVERLOAD_COORDINATION_FAILED,
                f"{owner.owner_type} {owner.owner_id} có route nhưng chưa chọn được cáp/CB"
                + (f": {cause.message}" if cause else ""),
                owner.owner_type,
                owner.owner_id,
                check="missing_line",
                cause=cause.code if cause else None,
            )
        )
    return issues


def _line_checks(line: LineSizing) -> list[Issue]:
    issues: list[Issue] = []
    kind, oid = line.owner_type, line.owner_id
    o, vd, sc = line.overload, line.voltage_drop, line.short_circuit
    if not o.ok:
        issues.append(
            _issue(
                ErrorCode.OVERLOAD_COORDINATION_FAILED,
                f"Không thỏa Ib ≤ In ≤ Iz, I2 ≤ 1,45·Iz (Ib {o.ib_a:.1f} A, In {o.in_a:g} A, "
                f"Iz {o.iz_a:.1f} A)",
                kind,
                oid,
                **o.model_dump(),
            )
        )
    if not vd.ok:
        issues.append(
            _issue(
                ErrorCode.VOLTAGE_DROP_EXCEEDED,
                f"ΔU tổng {vd.du_total_pct:.2f} % > giới hạn {vd.limit_pct:g} %",
                kind,
                oid,
                **vd.model_dump(),
            )
        )
    if not sc.breaking_ok:
        issues.append(
            _issue(
                ErrorCode.BREAKING_CAPACITY_INSUFFICIENT,
                f"Khả năng cắt {line.protection.breaking_capacity_ka} kA < Ik max "
                f"{sc.ik_max_origin_ka:.2f} kA (hoặc thiếu Icn)",
                kind,
                oid,
                breaking_capacity_ka=line.protection.breaking_capacity_ka,
                ik_max_ka=sc.ik_max_origin_ka,
            )
        )
    if not sc.disconnection_ok:
        issues.append(
            _issue(
                ErrorCode.DISCONNECTION_NOT_ASSURED,
                f"Không bảo đảm cắt tự động (Ik min cuối tuyến {sc.ik_min_end_ka:.3f} kA)",
                kind,
                oid,
                ik_min_ka=sc.ik_min_end_ka,
                loop_impedance_ohm=sc.loop_impedance_ohm,
            )
        )
    if sc.thermal_ok is False:
        issues.append(
            _issue(
                ErrorCode.THERMAL_WITHSTAND_FAILED,
                "Cáp không chịu được năng lượng cho qua của thiết bị (k²S² < I²t)",
                kind,
                oid,
                k_thermal=line.cable.k_thermal,
                phase_mm2=line.cable.phase_mm2,
                i2t_a2s=line.protection.i2t_a2s,
            )
        )
    return issues


# --- RCD, tủ, ống/máng ----------------------------------------------------------------------


def _rcd_groups(payload: SizingPayload, ws: SizingWorkspace) -> list[Issue]:
    issues: list[Issue] = []
    lines = {line.owner_id for line in payload.lines}
    selections = {s.rcd_group_id: s for s in payload.rcd_selections}
    for group in sorted(ws.panels.rcd_groups, key=lambda g: g.rcd_group_id):
        if not any(cid in lines for cid in group.circuit_ids):
            continue  # mạch của nhóm chưa có cáp/CB: đã báo ở sizing.coverage
        selection = selections.get(group.rcd_group_id)
        if selection is None or (
            group.implementation == "shared_rccb" and selection.protection is None
        ):
            issues.append(
                _issue(
                    ErrorCode.DISCONNECTION_NOT_ASSURED,
                    f"Nhóm RCD {group.name} chưa có thiết bị chống dòng rò được chọn",
                    "rcd_group",
                    group.rcd_group_id,
                    implementation=group.implementation,
                )
            )
        elif not selection.ok:
            issues.append(
                _issue(
                    ErrorCode.OVERLOAD_COORDINATION_FAILED,
                    f"RCD nhóm {group.name} không đạt (In thượng nguồn "
                    f"{selection.upstream_in_a:g} A, Σ In phía dưới "
                    f"{selection.sum_downstream_in_a:g} A)",
                    "rcd_group",
                    group.rcd_group_id,
                    upstream_in_a=selection.upstream_in_a,
                    sum_downstream_in_a=selection.sum_downstream_in_a,
                )
            )
    return issues


def _cabinets(payload: SizingPayload, ws: SizingWorkspace) -> list[Issue]:
    spare = _param(ws, MODULE_SPARE)
    if spare is None:
        return [_missing_param(MODULE_SPARE)]
    issues: list[Issue] = []
    selections = {s.panel_id: s for s in payload.panel_selections}
    for panel in sorted(ws.panels.panels, key=lambda p: p.panel_id):
        selection = selections.get(panel.panel_id)
        if selection is None:
            cause = _unresolved_for(payload, panel.panel_id)
            issues.append(
                _issue(
                    ErrorCode.CABINET_NOT_FOUND,
                    f"Tủ {panel.name} chưa có vỏ tủ/CB tổng"
                    + (f": {cause.message}" if cause else ""),
                    "panel",
                    panel.panel_id,
                    check="missing_cabinet",
                )
            )
            continue
        required = math.ceil(selection.modules_used * (1 + spare / 100) - TOL)
        if selection.modules_available < required:
            issues.append(
                _issue(
                    ErrorCode.CABINET_NOT_FOUND,
                    f"Tủ {panel.name} ({selection.cabinet_catalog_id}) có "
                    f"{selection.modules_available} mô đun < {required} cần (dùng "
                    f"{selection.modules_used:g}, dự phòng {spare:g} %)",
                    "panel",
                    panel.panel_id,
                    check="modules",
                    modules_used=selection.modules_used,
                    modules_required=required,
                    modules_available=selection.modules_available,
                )
            )
    return issues


def _containments(payload: SizingPayload, ws: SizingWorkspace) -> list[Issue]:
    issues: list[Issue] = []
    routed = {line.route_id for line in payload.lines}
    sizings = {s.containment_id: s for s in payload.containment_sizings}
    for run in sorted(ws.routing.containments, key=lambda c: c.containment_id):
        if not any(rid in routed for rid in run.route_ids):
            continue
        sizing = sizings.get(run.containment_id)
        if sizing is None:
            cause = _unresolved_for(payload, run.containment_id)
            issues.append(
                _issue(
                    ErrorCode.CONTAINMENT_OVERFILL,
                    f"{run.kind} {run.containment_id} chưa có kích thước"
                    + (f": {cause.message}" if cause else ""),
                    "containment",
                    run.containment_id,
                    check="missing_size",
                )
            )
        elif sizing.fill_pct > sizing.fill_limit_pct + TOL:
            issues.append(
                _issue(
                    ErrorCode.CONTAINMENT_OVERFILL,
                    f"{sizing.kind} {run.containment_id} ({sizing.size_label}) lấp đầy "
                    f"{sizing.fill_pct:.1f} % > {sizing.fill_limit_pct:g} %",
                    "containment",
                    run.containment_id,
                    check="fill",
                    fill_pct=sizing.fill_pct,
                    fill_limit_pct=sizing.fill_limit_pct,
                )
            )
    return issues


def _selectivity(payload: SizingPayload, ws: SizingWorkspace) -> list[Issue]:
    ratio = _param(ws, SELECTIVITY_RATIO)
    if ratio is None:
        return [_missing_param(SELECTIVITY_RATIO)]
    by_owner = {line.owner_id: line for line in payload.lines}
    downstream: dict[str, list[float]] = defaultdict(list)
    for c in ws.panels.circuits:
        if c.circuit_id in by_owner:
            downstream[c.panel_id].append(by_owner[c.circuit_id].protection.in_a)
    for f in ws.panels.feeders:
        if f.upstream_panel_id is not None and f.feeder_id in by_owner:
            downstream[f.upstream_panel_id].append(by_owner[f.feeder_id].protection.in_a)
    issues: list[Issue] = []
    selections = {s.panel_id: s for s in payload.panel_selections}
    incoming = {f.downstream_panel_id: f for f in ws.panels.feeders}
    for panel in sorted(ws.panels.panels, key=lambda p: p.panel_id):
        largest = max(downstream.get(panel.panel_id, []), default=0.0)
        required = ratio * largest
        checks: list[tuple[str, str, float]] = []
        selection = selections.get(panel.panel_id)
        if selection is not None:
            checks.append(("panel", panel.panel_id, selection.main_protection.in_a))
        feeder = incoming.get(panel.panel_id)
        if feeder is not None and feeder.feeder_id in by_owner:
            checks.append(("feeder", feeder.feeder_id, by_owner[feeder.feeder_id].protection.in_a))
        for entity_type, entity_id, in_a in checks:
            if in_a + TOL < required:
                issues.append(
                    _issue(
                        ErrorCode.SELECTIVITY_NOT_MET,
                        f"In {in_a:g} A < {ratio:g} × In lớn nhất phía dưới ({largest:g} A) của tủ "
                        f"{panel.name}",
                        entity_type,
                        entity_id,
                        severity=Severity.WARNING,
                        in_a=in_a,
                        required_in_a=round(required, 3),
                        panel_id=panel.panel_id,
                    )
                )
    return issues


def used_catalog_ids(payload: SizingPayload) -> dict[str, list[str]]:
    """``catalog_id`` → thực thể sizing dùng nó (cáp, thiết bị, RCCB, CB tổng, tủ, ống/máng)."""
    used: dict[str, list[str]] = defaultdict(list)
    for line in payload.lines:
        used[line.cable.catalog_id].append(f"line:{line.owner_id}")
        used[line.protection.catalog_id].append(f"line:{line.owner_id}")
    for rcd in payload.rcd_selections:
        if rcd.protection is not None:
            used[rcd.protection.catalog_id].append(f"rcd_group:{rcd.rcd_group_id}")
    for p in payload.panel_selections:
        used[p.main_protection.catalog_id].append(f"panel:{p.panel_id}")
        used[p.cabinet_catalog_id].append(f"panel:{p.panel_id}")
    for c in payload.containment_sizings:
        used[c.catalog_id].append(f"containment:{c.containment_id}")
    return {k: sorted(set(v)) for k, v in sorted(used.items())}


def _verification(payload: SizingPayload, ws: SizingWorkspace) -> list[Issue]:
    catalog = {i.catalog_id: i for i in ws.playbook.catalog}
    issues: list[Issue] = []
    for catalog_id, users in used_catalog_ids(payload).items():
        item = catalog.get(catalog_id)
        if item is None or item.verification_status == APPROVED_STATUS:
            continue
        issues.append(
            _issue(
                ErrorCode.PLAYBOOK_UNVERIFIED,
                f"Mục catalog {catalog_id} chưa được phê duyệt ({item.verification_status})",
                "catalog_item",
                catalog_id,
                severity=Severity.WARNING,
                verification_status=item.verification_status,
                used_by=users,
            )
        )
    return issues


# --- khóa ------------------------------------------------------------------------------------


def lock_conflicts(previous: SizingPayload, current: SizingPayload) -> list[Issue]:
    """Trường kỹ sư đã khóa (``meta.locked_fields``) bị đổi hoặc thực thể bị xóa → ``LOCK_CONFLICT``."""
    issues: list[Issue] = []
    for section, (entity_type, id_field) in ENTITY_SECTIONS.items():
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
            a: dict[str, Any] = entity.model_dump(mode="json")
            b: dict[str, Any] = after.model_dump(mode="json")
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


def validate_sizing(
    payload: SizingPayload,
    ws: SizingWorkspace,
    previous: SizingPayload | None = None,
) -> list[Issue]:
    issues = _coverage(payload, ws)
    for line in sorted(payload.lines, key=lambda line: (line.owner_type, line.owner_id)):
        issues += _line_checks(line)
    issues += _rcd_groups(payload, ws)
    issues += _cabinets(payload, ws)
    issues += _containments(payload, ws)
    issues += _selectivity(payload, ws)
    issues += _verification(payload, ws)
    if previous is not None:
        issues += lock_conflicts(previous, payload)
    return issues
