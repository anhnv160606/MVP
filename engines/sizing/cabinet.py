"""Bước 3.7 (§13.5): RCCB của nhóm RCD, CB tổng tủ, chọn lọc CB đầu feeder, chọn vỏ tủ.

- CB tổng tủ / CB đầu feeder: ``In ≥ Ib_feeder`` và ``In ≥ TI_LE_CHON_LOC × In lớn nhất phía dưới``
  (phía dưới = CB/RCBO mạch nhánh và CB đầu các feeder ra của tủ). Xử lý tủ từ lá lên gốc nên CB
  feeder ra đã cập nhật trước khi tính tủ phía trên. Không đạt chọn lọc → ``SELECTIVITY_NOT_MET``
  (warning), giữ thiết bị chỉ thỏa ``Ib``. CB tổng còn phải có Icn/Icu ≥ Ik max thanh cái.
- RCCB (``shared_rccb``): ``In ≥ max(In CB tổng, Σ Ib × HE_SO_DONG_THOI_NHOM_RCD, In lớn nhất trong
  nhóm)``, ``IΔn = required_idn_ma``, loại ≥ ``required_type`` (AC < A < F < B), số cực theo pha.
  ``per_circuit_rcbo``: kiểm tra mọi mạch dùng RCBO đúng IΔn/loại.
- Tủ: ``modules_required = ceil(modules_used × (1 + DU_PHONG_MO_DUN_PCT/100))``; tủ nhỏ nhất trong
  catalog ``cabinet`` đúng vai trò, số pha, kiểu lắp (khi tủ đã có vị trí), ``busbar_a ≥ In CB tổng``.
  Không có → ``CABINET_NOT_FOUND``. Tủ thật vượt ``envelope_m`` → warning (kiểm tra va chạm cần
  hình học IFC, không có trong engine).

Hàm thuần.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from contracts.common import Dimensions, ErrorCode, Issue, Severity
from contracts.locks import lock_state
from contracts.panels import Feeder, Panel, RcdGroup
from contracts.playbook import CatalogItem
from contracts.sizing import (
    BusbarFault,
    LineSizing,
    PanelSelection,
    ProtectionSpec,
    RcdSelection,
    SizingWorkspace,
)
from engines.sizing.cable import LineFailed, Owner, line_owners, size_line
from engines.sizing.common import as_float, as_list, is_locked, require_params, sizing_meta
from engines.sizing.protection import poles_for, protection_spec, select_protection
from engines.sizing.short_circuit import ShortCircuitContext, busbar_faults

SELECTIVITY_RATIO = "TI_LE_CHON_LOC"
MODULE_SPARE = "DU_PHONG_MO_DUN_PCT"
RCD_SIMULTANEITY = "HE_SO_DONG_THOI_NHOM_RCD"
RCD_TYPE_RANK = {"AC": 0, "A": 1, "F": 2, "B": 3}
BREAKER_KINDS = ("mcb", "mccb")
TOL = 1e-9


@dataclass(frozen=True)
class RcdCabinetResult:
    rcd_selections: list[RcdSelection]
    panel_selections: list[PanelSelection]
    feeder_protection_updates: list[LineSizing]  # chưa tính lại 3.5/3.6
    issues: list[Issue]


def _issue(
    code: str,
    severity: Severity,
    entity_type: str,
    entity_id: str,
    message: str,
    data: dict[str, Any] | None = None,
) -> Issue:
    return Issue(
        code=code,
        severity=severity,
        message=message,
        entity_type=entity_type,
        entity_id=entity_id,
        data=dict(data or {}),
    )


def _depths(ws: SizingWorkspace) -> dict[str, int]:
    upstream = {f.downstream_panel_id: f.upstream_panel_id for f in ws.panels.feeders}
    depths: dict[str, int] = {}
    for panel in ws.panels.panels:
        depth, current, seen = 0, upstream.get(panel.panel_id), {panel.panel_id}
        while current is not None and current not in seen:
            seen.add(current)
            depth += 1
            current = upstream.get(current)
        depths[panel.panel_id] = depth
    return depths


def _rcd_matches(idn_ma: float | None, rcd_type: str | None, group: RcdGroup) -> bool:
    if group.required_idn_ma is not None and (
        idn_ma is None or abs(idn_ma - group.required_idn_ma) > TOL
    ):
        return False
    if group.required_type is not None:
        if rcd_type not in RCD_TYPE_RANK:
            return False
        return RCD_TYPE_RANK[str(rcd_type)] >= RCD_TYPE_RANK[group.required_type]
    return True


# --- CB tổng tủ ---------------------------------------------------------------------------------


def _main_breaker(
    ws: SizingWorkspace, panel: Panel, ib_a: float, required_a: float, ik_max_ka: float | None
) -> tuple[ProtectionSpec | None, list[Issue]]:
    def pick(min_in: float, min_ka: float | None) -> ProtectionSpec | None:
        spec, _diag = select_protection(
            ws.playbook.catalog,
            owner_type="panel",
            owner_id=panel.panel_id,
            kinds=BREAKER_KINDS,
            phase_count=len(panel.phases),
            ib_a=ib_a,
            rule=None,
            min_in_a=min_in,
            min_breaking_ka=min_ka,
        )
        return spec

    data = {"ib_a": ib_a, "required_in_a": required_a, "ik_max_ka": ik_max_ka}
    spec = pick(required_a, ik_max_ka)
    if spec is not None:
        return spec, []
    spec = pick(0.0, ik_max_ka)
    if spec is not None:
        return spec, [
            _issue(
                ErrorCode.SELECTIVITY_NOT_MET,
                Severity.WARNING,
                "panel",
                panel.panel_id,
                f"Không có CB tổng In ≥ {required_a:g} A (chọn lọc với thiết bị phía dưới)",
                {**data, "selected_in_a": spec.in_a},
            )
        ]
    if pick(0.0, None) is not None:
        return None, [
            _issue(
                ErrorCode.BREAKING_CAPACITY_INSUFFICIENT,
                Severity.ERROR,
                "panel",
                panel.panel_id,
                "Không có CB tổng có Icn/Icu ≥ Ik max tại thanh cái",
                data,
            )
        ]
    return None, [
        _issue(
            ErrorCode.OVERLOAD_COORDINATION_FAILED,
            Severity.ERROR,
            "panel",
            panel.panel_id,
            f"Catalog thiet_bi_dong_cat không có CB tổng In ≥ {ib_a:g} A cho tủ",
            data,
        )
    ]


# --- CB đầu feeder ------------------------------------------------------------------------------


def _update_feeder(
    ws: SizingWorkspace, owner: Owner | None, line: LineSizing, required_a: float
) -> tuple[LineSizing | None, list[Issue]]:
    def warn(reason: str, extra: dict[str, Any] | None = None) -> list[Issue]:
        return [
            _issue(
                ErrorCode.SELECTIVITY_NOT_MET,
                Severity.WARNING,
                "feeder",
                line.owner_id,
                f"CB đầu feeder In {line.protection.in_a:g} A < {required_a:g} A yêu cầu "
                f"chọn lọc: {reason}",
                {"in_a": line.protection.in_a, "required_in_a": required_a, **(extra or {})},
            )
        ]

    if is_locked(line.meta.locked_fields, "protection"):
        return None, warn("thiết bị đã khóa")
    route = next((r for r in ws.routing.routes if r.route_id == line.route_id), None)
    if owner is None or route is None:
        return None, warn("không tìm thấy tuyến")
    try:
        new = size_line(
            ws,
            owner,
            route,
            line.installation,
            line.cable.phase_mm2,
            line.meta.notes,
            line.protection.breaking_capacity_ka,
            min_in_a=required_a,
        )
    except LineFailed as error:
        return None, warn("catalog không có thiết bị/cáp đủ lớn", {"cause": error.issue.code})
    if is_locked(line.meta.locked_fields, "cable") and new.cable != line.cable:
        return None, warn("cáp đã khóa, không đủ Iz cho In mới")
    return (
        new.model_copy(
            update={
                "voltage_drop": line.voltage_drop,
                "short_circuit": line.short_circuit,
                "iterations": line.iterations,
                "meta": new.meta.model_copy(update=lock_state(line.meta)),
            }
        ),
        [],
    )


# --- RCD ----------------------------------------------------------------------------------------


def _rccb_candidates(catalog: Sequence[CatalogItem], phase_count: int) -> list[CatalogItem]:
    out = []
    for item in catalog:
        specs = item.specs
        if item.category != "protective_device" or specs.get("kind") != "rccb":
            continue
        in_a, poles = as_float(specs.get("in_a")), as_float(specs.get("poles"))
        if in_a is None or poles is None or as_float(specs.get("modules")) is None:
            continue
        if int(poles) in poles_for(phase_count):
            out.append(item)
    return out


def _select_rcd(
    ws: SizingWorkspace,
    group: RcdGroup,
    lines: list[LineSizing],
    upstream_in_a: float,
    simultaneity: float | None,
) -> tuple[RcdSelection, list[Issue]]:
    sum_in = sum(line.protection.in_a for line in lines)
    issues: list[Issue] = []
    inputs: dict[str, Any] = {
        "group": group.model_dump(mode="json", exclude={"meta"}),
        "lines": {line.owner_id: line.protection.catalog_id for line in lines},
        "upstream_in_a": upstream_in_a,
    }
    protection: ProtectionSpec | None = None
    if group.implementation == "per_circuit_rcbo":
        bad = [
            line.owner_id
            for line in lines
            if line.protection.kind != "rcbo"
            or not _rcd_matches(line.protection.idn_ma, line.protection.rcd_type, group)
        ]
        if bad:
            issues.append(
                _issue(
                    ErrorCode.DISCONNECTION_NOT_ASSURED,
                    Severity.ERROR,
                    "rcd_group",
                    group.rcd_group_id,
                    "Mạch trong nhóm không dùng RCBO đúng IΔn/loại yêu cầu",
                    {
                        "circuit_ids": bad,
                        "required_idn_ma": group.required_idn_ma,
                        "required_type": group.required_type,
                    },
                )
            )
        ok = not bad
    else:
        phases = sorted({ph for line in lines for ph in line.phases})
        sum_ib = sum(line.ib_a for line in lines)
        max_in = max((line.protection.in_a for line in lines), default=0.0)
        required = max(upstream_in_a, sum_ib * float(simultaneity or 0.0), max_in)
        inputs.update({"required_in_a": required, "phases": phases})
        candidates = _rccb_candidates(ws.playbook.catalog, len(phases))
        matching = [
            item
            for item in candidates
            if _rcd_matches(
                as_float(item.specs.get("idn_ma")), _str(item.specs.get("rcd_type")), group
            )
        ]
        fit = [
            item
            for item in matching
            if float(as_float(item.specs.get("in_a")) or 0.0) + TOL >= required
        ]
        fit.sort(
            key=lambda i: (
                float(as_float(i.specs.get("in_a")) or 0.0),
                RCD_TYPE_RANK.get(str(i.specs.get("rcd_type")), 9),
                float(as_float(i.specs.get("poles")) or 0.0),
                i.catalog_id,
            )
        )
        data = {
            "required_in_a": required,
            "sum_ib_a": sum_ib,
            "upstream_in_a": upstream_in_a,
            "required_idn_ma": group.required_idn_ma,
            "required_type": group.required_type,
            "rccb_candidates": len(candidates),
        }
        if fit:
            protection = protection_spec(fit[0], None, "rcd_group", group.rcd_group_id)
        elif not matching:
            issues.append(
                _issue(
                    ErrorCode.DISCONNECTION_NOT_ASSURED,
                    Severity.ERROR,
                    "rcd_group",
                    group.rcd_group_id,
                    "Catalog thiet_bi_dong_cat không có RCCB đúng IΔn/loại/số cực yêu cầu",
                    data,
                )
            )
        else:
            issues.append(
                _issue(
                    ErrorCode.OVERLOAD_COORDINATION_FAILED,
                    Severity.ERROR,
                    "rcd_group",
                    group.rcd_group_id,
                    f"Không có RCCB In ≥ {required:g} A",
                    data,
                )
            )
        ok = protection is not None
    return (
        RcdSelection(
            rcd_group_id=group.rcd_group_id,
            protection=protection,
            upstream_in_a=upstream_in_a,
            sum_downstream_in_a=sum_in,
            ok=ok,
            meta=sizing_meta(ws, "rcd", group.rcd_group_id, inputs),
        ),
        issues,
    )


def _str(value: Any) -> str | None:
    return None if value is None else str(value)


# --- Vỏ tủ --------------------------------------------------------------------------------------


def _select_cabinet(
    ws: SizingWorkspace,
    panel: Panel,
    main: ProtectionSpec,
    modules_used: float,
    spare_pct: float,
    busbar_ka: float,
    locked_catalog_id: str | None = None,
) -> tuple[PanelSelection | None, list[Issue]]:
    required = math.ceil(modules_used * (1 + spare_pct / 100) - TOL)
    phase_count = 1 if len(panel.phases) <= 1 else 3
    mounting = panel.location.mounting if panel.location else None
    cabinets = [i for i in ws.playbook.catalog if i.category == "cabinet"]
    if locked_catalog_id is not None:
        return _locked_cabinet(
            ws, panel, main, modules_used, required, phase_count, busbar_ka, locked_catalog_id
        )
    fit: list[tuple[float, float, str, CatalogItem, Dimensions]] = []
    incomplete = 0
    for item in cabinets:
        s = item.specs
        if panel.role not in as_list(s.get("roles")):
            continue
        modules, busbar = as_float(s.get("modules")), as_float(s.get("busbar_a"))
        phases = as_float(s.get("phases"))
        dims = [as_float(s.get(k)) for k in ("width_mm", "height_mm", "depth_mm")]
        if modules is None or busbar is None or phases is None or None in dims:
            incomplete += 1
            continue
        if mounting is not None and s.get("mounting") != mounting:
            if s.get("mounting") is None:
                incomplete += 1
            continue
        if int(phases) != phase_count or modules + TOL < required:
            continue
        if busbar + TOL < main.in_a:
            continue
        w, h, d = (float(v or 0.0) / 1000 for v in dims)
        fit.append(
            (
                modules,
                w * h * d,
                item.catalog_id,
                item,
                Dimensions(width_m=w, height_m=h, depth_m=d),
            )
        )
    data = {
        "modules_used": modules_used,
        "modules_required": required,
        "phases": phase_count,
        "role": panel.role,
        "mounting": mounting,
        "main_in_a": main.in_a,
        "cabinets": len(cabinets),
        "incomplete_items": incomplete,
    }
    if not fit:
        return None, [
            _issue(
                ErrorCode.CABINET_NOT_FOUND,
                Severity.ERROR,
                "panel",
                panel.panel_id,
                f"Không có tủ trong tu_phan_phoi đủ {required} mô đun (kể cả dự phòng "
                f"{spare_pct:g} %), đúng vai trò/số pha/kiểu lắp và thanh cái ≥ {main.in_a:g} A",
                data,
            )
        ]
    fit.sort(key=lambda c: (c[0], c[1], c[2]))
    modules, _volume, catalog_id, _item, dims_m = fit[0]
    meta_inputs = {**data, "main": main.catalog_id, "spare_pct": spare_pct}
    return _panel_selection(
        ws, panel, main, catalog_id, dims_m, modules, modules_used, busbar_ka, meta_inputs
    )


def _locked_cabinet(
    ws: SizingWorkspace,
    panel: Panel,
    main: ProtectionSpec,
    modules_used: float,
    required: int,
    phase_count: int,
    busbar_ka: float,
    catalog_id: str,
) -> tuple[PanelSelection | None, list[Issue]]:
    """Vỏ tủ kỹ sư đã khóa (``cabinet_catalog_id``): giữ nguyên, chỉ kiểm tra lại số mô đun (kể
    cả dự phòng), số pha và thanh cái; không đạt → ``CABINET_NOT_FOUND`` (vẫn trả lựa chọn đã khóa)."""
    item = next(
        (i for i in ws.playbook.catalog if i.category == "cabinet" and i.catalog_id == catalog_id),
        None,
    )
    s = item.specs if item is not None else {}
    modules, busbar = as_float(s.get("modules")), as_float(s.get("busbar_a"))
    phases = as_float(s.get("phases"))
    dims = [as_float(s.get(k)) for k in ("width_mm", "height_mm", "depth_mm")]
    data: dict[str, Any] = {
        "cabinet_catalog_id": catalog_id,
        "locked": True,
        "modules_used": modules_used,
        "modules_required": required,
        "phases": phase_count,
        "main_in_a": main.in_a,
    }
    if item is None or modules is None or busbar is None or phases is None or None in dims:
        return None, [
            _issue(
                ErrorCode.PLAYBOOK_MISSING_DATA,
                Severity.ERROR,
                "panel",
                panel.panel_id,
                f"Tủ đã khóa {catalog_id} không có hoặc thiếu số liệu trong tu_phan_phoi",
                {**data, "table": "tu_phan_phoi"},
            )
        ]
    reasons = []
    if modules + TOL < required:
        reasons.append(f"{modules:g} mô đun < {required} cần (kể cả dự phòng)")
    if int(phases) != phase_count:
        reasons.append(f"tủ {int(phases)} pha, tủ điện cần {phase_count} pha")
    if busbar + TOL < main.in_a:
        reasons.append(f"thanh cái {busbar:g} A < In CB tổng {main.in_a:g} A")
    w, h, d = (float(v or 0.0) / 1000 for v in dims)
    selection, issues = _panel_selection(
        ws,
        panel,
        main,
        catalog_id,
        Dimensions(width_m=w, height_m=h, depth_m=d),
        modules,
        modules_used,
        busbar_ka,
        data,
    )
    if reasons:
        issues.insert(
            0,
            _issue(
                ErrorCode.CABINET_NOT_FOUND,
                Severity.ERROR,
                "panel",
                panel.panel_id,
                f"Tủ đã khóa {catalog_id} không đạt: " + "; ".join(reasons),
                {**data, "reasons": reasons},
            ),
        )
    return selection, issues


def _panel_selection(
    ws: SizingWorkspace,
    panel: Panel,
    main: ProtectionSpec,
    catalog_id: str,
    dims_m: Dimensions,
    modules: float,
    modules_used: float,
    busbar_ka: float,
    meta_inputs: dict[str, Any],
) -> tuple[PanelSelection, list[Issue]]:
    issues: list[Issue] = []
    env = panel.envelope_m
    if (
        dims_m.width_m > env.width_m + TOL
        or dims_m.height_m > env.height_m + TOL
        or dims_m.depth_m > env.depth_m + TOL
    ):
        issues.append(
            _issue(
                ErrorCode.PANEL_LOCATION_INVALID,
                Severity.WARNING,
                "panel",
                panel.panel_id,
                "Tủ thật lớn hơn kích thước dự kiến (envelope_m): cần kiểm tra lại va chạm tại vị "
                "trí đặt tủ",
                {
                    "cabinet_catalog_id": catalog_id,
                    "cabinet_m": dims_m.model_dump(),
                    "envelope_m": env.model_dump(),
                },
            )
        )
    selection = PanelSelection(
        panel_id=panel.panel_id,
        main_protection=main,
        cabinet_catalog_id=catalog_id,
        cabinet_dimensions_m=dims_m,
        modules_used=modules_used,
        modules_available=int(modules),
        spare_pct=round((modules / modules_used - 1) * 100, 2) if modules_used > 0 else 0.0,
        busbar_ik_max_ka=busbar_ka,
        meta=sizing_meta(ws, "panel", panel.panel_id, meta_inputs),
    )
    return selection, issues


# --- 3.7 ----------------------------------------------------------------------------------------


def select_rcd_and_cabinets(
    ws: SizingWorkspace,
    lines: Sequence[LineSizing],
    panel_ids: Sequence[str] | None = None,
    busbars: Sequence[BusbarFault] | None = None,
    locked_cabinets: Mapping[str, str] | None = None,
) -> RcdCabinetResult:
    """3.7 trên kết quả 3.4–3.6 (``lines``). ``panel_ids=None`` = mọi tủ; luôn tính cả cây để
    chọn lọc đúng nhưng chỉ trả về phần của tủ chỉ định (feeder theo tủ phía dưới).

    ``locked_cabinets``: ``panel_id → cabinet_catalog_id`` kỹ sư đã khóa (F027), giữ nguyên vỏ tủ."""
    locked_cabinets = locked_cabinets or {}
    params = require_params(ws, [SELECTIVITY_RATIO, MODULE_SPARE])
    panels = {p.panel_id: p for p in ws.panels.panels}
    if panel_ids is not None:
        unknown = [pid for pid in panel_ids if pid not in panels]
        if unknown:
            raise ValueError(f"panel_id không có trong phương án tủ đã duyệt: {unknown}")
    scope = set(panel_ids) if panel_ids is not None else set(panels)
    shared = [g for g in ws.panels.rcd_groups if g.implementation == "shared_rccb"]
    simultaneity = require_params(ws, [RCD_SIMULTANEITY])[RCD_SIMULTANEITY] if shared else None
    by_owner = {line.owner_id: line for line in lines}
    if busbars is None:
        busbars = busbar_faults(ShortCircuitContext.build(ws, lines), by_owner)
    ik = {b.panel_id: b.ik_max_ka for b in busbars}
    owners = {o.owner_id: o for o in line_owners(ws)}
    circuit_lines: dict[str, list[LineSizing]] = defaultdict(list)
    for c in sorted(ws.panels.circuits, key=lambda c: c.circuit_id):
        if c.circuit_id in by_owner:
            circuit_lines[c.panel_id].append(by_owner[c.circuit_id])
    feeder_in: dict[str, Feeder] = {f.downstream_panel_id: f for f in ws.panels.feeders}
    feeders_out: dict[str, list[Feeder]] = defaultdict(list)
    for f in sorted(ws.panels.feeders, key=lambda f: f.feeder_id):
        if f.upstream_panel_id is not None:
            feeders_out[f.upstream_panel_id].append(f)
    updated: dict[str, LineSizing] = {}

    def current(feeder_id: str) -> LineSizing | None:
        return updated.get(feeder_id) or by_owner.get(feeder_id)

    issues: list[Issue] = []
    rcd_out: list[RcdSelection] = []
    panel_out: list[PanelSelection] = []
    depths = _depths(ws)
    for pid in sorted(panels, key=lambda p: (-depths[p], p)):
        panel = panels[pid]
        in_scope = pid in scope
        local: list[Issue] = []
        outgoing = [line for f in feeders_out[pid] if (line := current(f.feeder_id))]
        downstream = [line.protection.in_a for line in [*circuit_lines[pid], *outgoing]]
        required = params[SELECTIVITY_RATIO] * max(downstream, default=0.0)
        feeder = feeder_in.get(pid)
        feeder_line = current(feeder.feeder_id) if feeder else None
        ib = feeder_line.ib_a if feeder_line else (feeder.ib_a if feeder and feeder.ib_a else 0.0)
        main, main_issues = _main_breaker(ws, panel, ib, required, ik.get(pid))
        local += main_issues
        if feeder_line is not None and feeder_line.protection.in_a + TOL < required:
            new, feeder_issues = _update_feeder(
                ws, owners.get(feeder_line.owner_id), feeder_line, required
            )
            local += feeder_issues
            if new is not None:
                updated[new.owner_id] = new
        upstream_in = main.in_a if main else (feeder_line.protection.in_a if feeder_line else 0.0)
        modules = sum(line.protection.modules for line in [*circuit_lines[pid], *outgoing])
        for group in sorted(
            (g for g in ws.panels.rcd_groups if g.panel_id == pid), key=lambda g: g.rcd_group_id
        ):
            group_lines = [by_owner[c] for c in group.circuit_ids if c in by_owner]
            if not group_lines:
                continue  # 3.4 đã báo lỗi cho các mạch chưa chọn được cáp/CB
            selection, rcd_issues = _select_rcd(ws, group, group_lines, upstream_in, simultaneity)
            local += rcd_issues
            if selection.protection is not None:
                modules += selection.protection.modules
            if in_scope:
                rcd_out.append(selection)
        if main is not None:
            selection_p, cab_issues = _select_cabinet(
                ws,
                panel,
                main,
                modules + main.modules,
                params[MODULE_SPARE],
                ik.get(pid, 0.0),
                locked_cabinets.get(pid),
            )
            local += cab_issues
            if selection_p is not None and in_scope:
                panel_out.append(selection_p)
        if in_scope:
            issues += local
    downstream_of = {f.feeder_id: f.downstream_panel_id for f in ws.panels.feeders}
    updates = [line for fid, line in sorted(updated.items()) if downstream_of[fid] in scope]
    panel_out.sort(key=lambda s: s.panel_id)
    return RcdCabinetResult(rcd_out, panel_out, updates, issues)
