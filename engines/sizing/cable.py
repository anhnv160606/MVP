"""Bước 3.4 ``sizing_select_cable_protection`` (§12.6, §13.2): chọn In và tiết diện.

1. ``In`` nhỏ nhất trong catalog ``thiet_bi_dong_cat`` (xem ``engines/sizing/protection.py``).
2. ``Iz_yêu_cầu = In / k_total`` (k_total của đoạn governing, bước 3.3).
3. Tiết diện nhỏ nhất trong ``kha_nang_mang_dong_cap`` (cùng cách điện của điều kiện lắp đặt, số lõi
   mang tải 2 với 1 pha / 3 với 3 pha, phương pháp lắp) thỏa ``Iz_bảng ≥ Iz_yêu_cầu`` và
   ``≥ max(CircuitRule.min_phase_mm2, min_phase_mm2_override)``, có cáp catalog cùng vật liệu/cách
   điện/tiết diện (1 lõi hoặc ≥ số lõi mang tải) đủ số liệu (đường kính, R20, hệ số k). Hòa →
   ``Iz_bảng`` lớn hơn, rồi ``catalog_id``.
4. ``Iz = Iz_bảng × k_total``; ``OverloadCheck``: ``Ib ≤ In ≤ Iz`` và ``I2 ≤ 1,45·Iz`` (MCB/RCBO:
   ``I2 = 1,45·In``; MCCB: ``i2_a`` của catalog).
5. Trung tính = pha (1 pha; 3 pha Cu S ≤ 16 mm²), PE theo ``pe_mm2`` của cáp hoặc quy tắc §13.2.

Thiếu bảng → ``PlaybookBlocked``. Thiếu dòng Iz cho (cách điện, lõi, phương pháp) hoặc thiếu cáp
catalog → issue ``PLAYBOOK_MISSING_DATA``; không có In/tiết diện đủ lớn → issue
``OVERLOAD_COORDINATION_FAILED``. Tuyến lỗi không có ``LineSizing``. Sụt áp/ngắn mạch chưa tính
(giá trị 0, ``ok=False``). Hàm thuần.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from contracts.common import ErrorCode, Issue, PhaseName, Severity
from contracts.locks import lock_state
from contracts.panels import Circuit, Feeder, RcdGroup
from contracts.playbook import CatalogItem, CircuitRule
from contracts.routing import Route
from contracts.sizing import (
    CableSpec,
    InstallationCondition,
    LineSizing,
    OverloadCheck,
    ProtectionSpec,
    ShortCircuitCheck,
    SizingWorkspace,
    VoltageDropCheck,
)
from engines.circuits.common import num_parameter
from engines.sizing.common import (
    DEFAULT_REACTANCE,
    as_float,
    is_locked,
    missing,
    sizing_id,
    sizing_meta,
)
from engines.sizing.installation import (
    RouteMissing,
    assign_route,
    grouped_counts,
    require_tables,
)
from engines.sizing.protection import select_protection

TOL = 1e-9
OVERLOAD_RATIO = (
    1.45  # §13.2 bước 4: I2 ≤ 1,45·Iz; MCB I2 = 1,45·In (tiêu chuẩn, không phải playbook)
)
MCB_KINDS = ("mcb", "rcbo")


@dataclass(frozen=True)
class Owner:
    owner_type: Literal["circuit", "feeder"]
    owner_id: str
    phases: list[PhaseName]
    ib_a: float | None
    rule: CircuitRule | None
    kinds: tuple[str, ...]


class LineFailed(Exception):
    def __init__(self, issue: Issue):
        super().__init__(issue.message)
        self.issue = issue


def _overload_issue(owner: Owner, message: str, data: Mapping[str, Any]) -> LineFailed:
    return LineFailed(
        Issue(
            code=ErrorCode.OVERLOAD_COORDINATION_FAILED,
            severity=Severity.ERROR,
            message=message,
            entity_type=owner.owner_type,
            entity_id=owner.owner_id,
            data=dict(data),
        )
    )


def _missing(owner: Owner, message: str, data: Mapping[str, Any]) -> LineFailed:
    return LineFailed(
        missing(message, entity_type=owner.owner_type, entity_id=owner.owner_id, data=data)
    )


def pe_section_mm2(phase_mm2: float) -> float:
    """§13.2 bước 5 (bảng TIET_DIEN_PE): S ≤ 16 → S; 16 < S ≤ 35 → 16; S > 35 → S/2."""
    if phase_mm2 <= 16 + TOL:
        return phase_mm2
    if phase_mm2 <= 35 + TOL:
        return 16.0
    return phase_mm2 / 2


def line_owners(ws: SizingWorkspace) -> list[Owner]:
    """Feeder rồi mạch nhánh (bỏ mạch dự phòng), theo id."""
    rules = {r.circuit_group: r for r in ws.playbook.circuit_rules}
    rcd: dict[str, RcdGroup] = {g.rcd_group_id: g for g in ws.panels.rcd_groups}
    owners: list[Owner] = []
    feeders: list[Feeder] = sorted(ws.panels.feeders, key=lambda f: f.feeder_id)
    for f in feeders:
        owners.append(Owner("feeder", f.feeder_id, list(f.phases), f.ib_a, None, ("mcb", "mccb")))
    circuits: list[Circuit] = sorted(ws.panels.circuits, key=lambda c: c.circuit_id)
    for c in circuits:
        if c.kind == "spare":
            continue
        group = rcd.get(c.rcd_group_id or "")
        kinds = (
            ("rcbo",) if group and group.implementation == "per_circuit_rcbo" else ("mcb", "mccb")
        )
        owners.append(
            Owner(
                "circuit", c.circuit_id, list(c.phases), c.ib_a, rules.get(c.circuit_group), kinds
            )
        )
    return owners


def _cable_spec(
    item: CatalogItem, phase_mm2: float, phase_count: int, default_x_ohm_km: float | None
) -> CableSpec | None:
    s = item.specs
    material, insulation = s.get("material"), s.get("insulation")
    cores = as_float(s.get("cores"))
    diameter = as_float(s.get("outer_diameter_mm"))
    r20 = as_float(s.get("r20_ohm_km"))
    k = as_float(s.get("k_factor"))
    x = as_float(s.get("x_ohm_km"))
    x = x if x is not None else default_x_ohm_km
    if None in (cores, diameter, r20, k, x) or material not in ("Cu", "Al"):
        return None
    if insulation not in ("PVC", "XLPE"):
        return None
    neutral = as_float(s.get("neutral_mm2"))
    if phase_count <= 1 or (material == "Cu" and phase_mm2 <= 16 + TOL):
        neutral = phase_mm2
    pe = as_float(s.get("pe_mm2"))
    return CableSpec(
        catalog_id=item.catalog_id,
        material=material,
        insulation=insulation,
        cores=int(cores or 0),
        phase_mm2=phase_mm2,
        neutral_mm2=neutral if neutral is not None else phase_mm2,
        pe_mm2=pe if pe is not None else pe_section_mm2(phase_mm2),
        outer_diameter_mm=float(diameter or 0.0),
        r20_ohm_per_km=float(r20 or 0.0),
        x_ohm_per_km=float(x or 0.0),
        k_thermal=float(k or 0.0),
        designation=item.display_name,
    )


def cable_spec_for(
    ws: SizingWorkspace, item: CatalogItem, phases: Sequence[str]
) -> CableSpec | None:
    """``CableSpec`` của một mục catalog ``cable`` (tiết diện pha theo catalog) — dùng khi kỹ sư
    chọn tay ``cable.catalog_id`` (F027). Thiếu số liệu → ``None``."""
    section = as_float(item.specs.get("phase_mm2"))
    if item.category != "cable" or section is None:
        return None
    return _cable_spec(item, section, len(phases), _default_x_ohm_km(ws))


def loaded_cores_for(phases: Sequence[str]) -> int:
    return 2 if len(phases) <= 1 else 3


def ampacity_rows(
    ws: SizingWorkspace, condition: InstallationCondition, loaded_cores: int
) -> list[dict[str, Any]]:
    """Dòng ``kha_nang_mang_dong_cap`` cùng cách điện, số lõi mang tải và phương pháp lắp."""
    return [
        dict(r)
        for r in ws.playbook.ampacity
        if r.get("cach_dien") == condition.insulation
        and as_float(r.get("so_loi_mang_tai")) == loaded_cores
        and r.get("ma_phuong_phap") == condition.method
    ]


def _default_x_ohm_km(ws: SizingWorkspace) -> float | None:
    reactance = num_parameter(list(ws.playbook.parameters.values()), DEFAULT_REACTANCE)
    return reactance * 1000 if reactance is not None else None


def _catalog_cables(
    ws: SizingWorkspace, material: Any, insulation: str | None, section: float, loaded_cores: int
) -> list[CatalogItem]:
    out = []
    for item in ws.playbook.catalog:
        if item.category != "cable":
            continue
        s = item.specs
        cores = as_float(s.get("cores"))
        phase = as_float(s.get("phase_mm2"))
        if (
            s.get("material") != material
            or s.get("insulation") != insulation
            or phase is None
            or abs(phase - section) > 1e-6
            or cores is None
            or not (cores == 1 or cores >= loaded_cores)
        ):
            continue
        out.append(item)
    return out


def cable_options(ws: SizingWorkspace, line: LineSizing) -> list[tuple[float, float, CableSpec]]:
    """(tiết diện, Iz_bảng, cáp) mà 3.4 có thể chọn cho tuyến (cùng vật liệu, cách điện, phương
    pháp lắp, số lõi mang tải), mỗi tiết diện một cáp (``catalog_id`` nhỏ nhất), tăng dần."""
    loaded_cores = loaded_cores_for(line.phases)
    default_x = _default_x_ohm_km(ws)
    out: dict[float, tuple[float, float, CableSpec]] = {}
    for row in ampacity_rows(ws, line.installation, loaded_cores):
        if row.get("vat_lieu") != line.cable.material:
            continue
        section, iz_table = as_float(row.get("tiet_dien_mm2")), as_float(row.get("iz_a"))
        if section is None or iz_table is None:
            continue
        items = _catalog_cables(
            ws, line.cable.material, line.installation.insulation, section, loaded_cores
        )
        for item in sorted(items, key=lambda i: i.catalog_id):
            spec = _cable_spec(item, section, len(line.phases), default_x)
            if spec is not None:
                if section not in out or iz_table > out[section][1]:
                    out[section] = (section, iz_table, spec)
                break
    return [out[s] for s in sorted(out)]


def select_cable(
    ws: SizingWorkspace,
    owner: Owner,
    condition: InstallationCondition,
    in_a: float,
    min_phase_mm2: float,
) -> tuple[CableSpec, float]:
    """Cáp tiết diện nhỏ nhất đạt Iz; trả (cable, iz_bảng)."""
    loaded_cores = loaded_cores_for(owner.phases)
    rows = ampacity_rows(ws, condition, loaded_cores)
    key = {
        "insulation": condition.insulation,
        "loaded_cores": loaded_cores,
        "method": condition.method,
        "table": "kha_nang_mang_dong_cap",
    }
    if not rows:
        raise _missing(
            owner,
            f"Thiếu bảng Iz (kha_nang_mang_dong_cap) cho {condition.insulation}, "
            f"{loaded_cores} lõi mang tải, phương pháp {condition.method}",
            key,
        )
    iz_required = in_a / condition.k_total
    default_x = _default_x_ohm_km(ws)
    best: tuple[float, float, str, CableSpec] | None = None
    sections_without_cable: list[float] = []
    for row in rows:
        section = as_float(row.get("tiet_dien_mm2"))
        iz_table = as_float(row.get("iz_a"))
        if section is None or iz_table is None:
            continue
        if section + TOL < min_phase_mm2 or iz_table + TOL < iz_required:
            continue
        found = False
        for item in _catalog_cables(
            ws, row.get("vat_lieu"), condition.insulation, section, loaded_cores
        ):
            spec = _cable_spec(item, section, len(owner.phases), default_x)
            if spec is None:
                continue
            found = True
            candidate = (section, -iz_table, item.catalog_id, spec)
            if best is None or candidate[:3] < best[:3]:
                best = candidate
        if not found:
            sections_without_cable.append(section)
    if best is None:
        data = {**key, "iz_required_a": round(iz_required, 3), "min_phase_mm2": min_phase_mm2}
        if sections_without_cable:
            raise _missing(
                owner,
                "Catalog cáp (danh_muc_day_cap) không có cáp đủ số liệu cho tiết diện "
                f"{sorted(sections_without_cable)} mm²",
                {**data, "sections": sorted(sections_without_cable), "table": "danh_muc_day_cap"},
            )
        raise _overload_issue(
            owner,
            f"Không có tiết diện trong bảng Iz đạt Iz ≥ {iz_required:.1f} A "
            f"(In {in_a:g} A, k_total {condition.k_total:.3f})",
            data,
        )
    return best[3], -best[1]


def _i2(owner: Owner, protection: ProtectionSpec, ws: SizingWorkspace) -> float:
    if protection.kind in MCB_KINDS:
        return OVERLOAD_RATIO * protection.in_a
    item = next(i for i in ws.playbook.catalog if i.catalog_id == protection.catalog_id)
    i2 = as_float(item.specs.get("i2_a"))
    if i2 is None:
        raise _missing(
            owner,
            f"Thiết bị {protection.catalog_id} ({protection.kind}) thiếu I2 (thiet_bi_dong_cat.i2_a)",
            {"catalog_id": protection.catalog_id, "table": "thiet_bi_dong_cat"},
        )
    return i2


def size_line(
    ws: SizingWorkspace,
    owner: Owner,
    route: Route,
    condition: InstallationCondition,
    min_phase_override: float | None,
    notes: Sequence[str] = (),
    min_breaking_ka: float | None = None,
    min_in_a: float | None = None,
) -> LineSizing:
    if owner.ib_a is None:
        raise _overload_issue(
            owner, "Chưa có dòng thiết kế Ib (phương án tủ chưa tính dòng)", {"check": "ib_missing"}
        )
    if owner.owner_type == "circuit" and owner.rule is None:
        raise _missing(owner, "Thiếu quy tắc phân mạch (quy_tac_phan_mach) cho mạch", {})
    protection, diag = select_protection(
        ws.playbook.catalog,
        owner_type=owner.owner_type,
        owner_id=owner.owner_id,
        kinds=owner.kinds,
        phase_count=len(owner.phases),
        ib_a=owner.ib_a,
        rule=owner.rule,
        min_in_a=min_in_a,
        min_breaking_ka=min_breaking_ka,
    )
    if protection is None:
        if not diag["candidates"]:
            raise _missing(
                owner,
                f"Catalog thiet_bi_dong_cat không có thiết bị loại {list(owner.kinds)} phù hợp",
                {**diag, "table": "thiet_bi_dong_cat"},
            )
        raise _overload_issue(
            owner, f"Không có thiết bị bảo vệ In ≥ {diag['required_in_a']:g} A", diag
        )
    min_phase = max(owner.rule.min_phase_mm2 if owner.rule else 0.0, min_phase_override or 0.0)
    cable, iz_table = select_cable(ws, owner, condition, protection.in_a, min_phase)
    iz = iz_table * condition.k_total
    i2 = _i2(owner, protection, ws)
    ok = owner.ib_a <= protection.in_a + TOL and protection.in_a <= iz + TOL
    ok = ok and i2 <= OVERLOAD_RATIO * iz + TOL
    overload = OverloadCheck(ib_a=owner.ib_a, in_a=protection.in_a, iz_a=iz, i2_a=i2, ok=ok)
    inputs = {
        "ib_a": owner.ib_a,
        "route": route.meta.inputs_fingerprint,
        "condition": condition.model_dump(mode="json"),
        "min_phase_mm2": min_phase,
        "min_breaking_ka": min_breaking_ka,
        **({"min_in_a": min_in_a} if min_in_a is not None else {}),
    }
    return LineSizing(
        sizing_id=sizing_id(owner.owner_type, owner.owner_id),
        owner_type=owner.owner_type,
        owner_id=owner.owner_id,
        route_id=route.route_id,
        phases=owner.phases,
        length_m=route.length_total_m,
        ib_a=owner.ib_a,
        installation=condition,
        protection=protection,
        cable=cable,
        overload=overload,
        voltage_drop=VoltageDropCheck(
            du_own_pct=0.0, du_upstream_pct=0.0, du_total_pct=0.0, limit_pct=0.0, ok=False
        ),
        short_circuit=ShortCircuitCheck(
            ik_max_origin_ka=0.0,
            ik_min_end_ka=0.0,
            breaking_ok=False,
            disconnection_ok=False,
            thermal_ok=None,
            loop_impedance_ohm=0.0,
        ),
        iterations=0,
        meta=sizing_meta(ws, "line", f"{owner.owner_type}:{owner.owner_id}", inputs, notes),
    )


def select_cable_protection(
    ws: SizingWorkspace,
    conditions: Sequence[InstallationCondition] | None = None,
    owner_ids: Sequence[str] | None = None,
    min_phase_mm2_override: Mapping[str, float] | None = None,
    min_breaking_ka_override: Mapping[str, float] | None = None,
) -> tuple[list[LineSizing], list[Issue]]:
    """3.4 cho feeder + mạch nhánh có route (None = tất cả); thứ tự feeder rồi mạch, theo id.

    ``min_breaking_ka_override`` (vòng lặp 3.6): Icn/Icu tối thiểu của thiết bị theo owner.
    """
    require_tables(ws)
    overrides = dict(min_phase_mm2_override or {})
    breaking = dict(min_breaking_ka_override or {})
    owners = line_owners(ws)
    if owner_ids is not None:
        wanted = list(dict.fromkeys(owner_ids))
        known = {o.owner_id for o in owners}
        unknown = [oid for oid in wanted if oid not in known]
        if unknown:
            raise ValueError(f"owner_id không có trong phương án tủ đã duyệt: {unknown}")
        owners = [o for o in owners if o.owner_id in set(wanted)]
    routes = {(r.owner_type, r.owner_id): r for r in ws.routing.routes}
    given = {c.route_id: c for c in conditions or ()}
    containments = {c.containment_id: c for c in ws.routing.containments}
    counts = grouped_counts(ws.routing.routes)
    lines: list[LineSizing] = []
    issues: list[Issue] = []
    for owner in owners:
        route = routes.get((owner.owner_type, owner.owner_id))
        if route is None:
            issues.append(
                Issue(
                    code=ErrorCode.NO_ROUTE,
                    severity=Severity.WARNING,
                    message="Tuyến chưa có route trong bản routing đã duyệt: chưa chọn cáp/CB",
                    entity_type=owner.owner_type,
                    entity_id=owner.owner_id,
                )
            )
            continue
        try:
            notes: list[str] = []
            condition = given.get(route.route_id)
            if condition is None:
                condition, notes = assign_route(ws, route, containments, counts)
            lines.append(
                size_line(
                    ws,
                    owner,
                    route,
                    condition,
                    overrides.get(owner.owner_id),
                    notes,
                    breaking.get(owner.owner_id),
                )
            )
        except RouteMissing as error:
            issues.append(error.issue)
        except LineFailed as error:
            issues.append(error.issue)
    return lines, issues


def apply_locked(ws: SizingWorkspace, line: LineSizing, previous: LineSizing) -> LineSizing:
    """Giữ nguyên trường kỹ sư đã khóa (``cable``/``protection`` của bản trước), tính lại
    kiểm tra quá tải với cáp/thiết bị đã khóa; giữ ``locked_fields`` và ``origin``."""
    locked = previous.meta.locked_fields
    if not locked:
        return line
    cable = previous.cable if is_locked(locked, "cable") else line.cable
    protection = previous.protection if is_locked(locked, "protection") else line.protection
    iz_table = None
    for row in ampacity_rows(ws, line.installation, loaded_cores_for(line.phases)):
        section = as_float(row.get("tiet_dien_mm2"))
        if row.get("vat_lieu") == cable.material and section is not None:
            if abs(section - cable.phase_mm2) <= 1e-6:
                iz_table = as_float(row.get("iz_a"))
    iz = (iz_table or 0.0) * line.installation.k_total
    if protection.kind in MCB_KINDS:
        i2 = OVERLOAD_RATIO * protection.in_a
    else:
        item = next((i for i in ws.playbook.catalog if i.catalog_id == protection.catalog_id), None)
        i2_catalog = as_float(item.specs.get("i2_a")) if item else None
        i2 = i2_catalog if i2_catalog is not None else previous.overload.i2_a
    ok = line.ib_a <= protection.in_a + TOL and protection.in_a <= iz + TOL
    ok = ok and i2 <= OVERLOAD_RATIO * iz + TOL
    overload = OverloadCheck(ib_a=line.ib_a, in_a=protection.in_a, iz_a=iz, i2_a=i2, ok=ok)
    meta = line.meta.model_copy(
        update={"origin": previous.meta.origin, **lock_state(previous.meta)}
    )
    return line.model_copy(
        update={"cable": cable, "protection": protection, "overload": overload, "meta": meta}
    )
