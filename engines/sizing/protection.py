"""Chọn thiết bị bảo vệ đầu tuyến (§13.2 bước 1) từ catalog ``thiet_bi_dong_cat``.

``In`` = định mức nhỏ nhất thỏa ``In ≥ Ib`` và ``In ≥ CircuitRule.min_in_a``, đúng loại (mạch thuộc
nhóm RCD ``per_circuit_rcbo`` → ``rcbo``; còn lại ``mcb`` rồi ``mccb``), số cực (1 pha → 1 hoặc
2 cực; 3 pha → 3 hoặc 4 cực) và đường cong mặc định của ``CircuitRule`` (mục catalog không ghi
đường cong được coi là có đường cong đó). Hòa → ít cực hơn, rồi ``catalog_id``.
Mục thiếu ``so_mo_dun`` bị loại (không đoán bề rộng).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from contracts.playbook import CatalogItem, CircuitRule
from contracts.sizing import ProtectionSpec
from engines.sizing.common import as_float, protective_device_id

CURVES = ("B", "C", "D")
RCD_TYPES = ("AC", "A", "F", "B")


def poles_for(phase_count: int) -> tuple[int, ...]:
    return (1, 2) if phase_count <= 1 else (3, 4)


def _curve(item: CatalogItem, rule: CircuitRule | None) -> tuple[bool, str | None]:
    value = item.specs.get("curve")
    curve = str(value) if value in CURVES else None
    wanted = rule.default_curve if rule else None
    if wanted is None:
        return True, curve
    if curve is None:
        return True, wanted
    return curve == wanted, curve


def protection_spec(
    item: CatalogItem, curve: str | None, owner_type: str, owner_id: str
) -> ProtectionSpec:
    """``ProtectionSpec`` từ mục catalog ``protective_device`` (đã lọc đủ ``in_a``/``poles``/``modules``)."""
    specs = item.specs
    idn = as_float(specs.get("idn_ma"))
    rcd_type = specs.get("rcd_type")
    return ProtectionSpec(
        protective_device_id=protective_device_id(owner_type, owner_id),
        catalog_id=item.catalog_id,
        kind=str(specs.get("kind")),
        in_a=float(as_float(specs.get("in_a")) or 0.0),
        poles=int(as_float(specs.get("poles")) or 0),
        curve=curve,
        breaking_capacity_ka=as_float(specs.get("breaking_capacity_ka")),
        idn_ma=int(idn) if idn is not None else None,
        rcd_type=rcd_type if rcd_type in RCD_TYPES else None,
        modules=float(as_float(specs.get("modules")) or 0.0),
        i2t_a2s=as_float(specs.get("i2t_a2s")),
    )


def protection_candidates(
    catalog: Sequence[CatalogItem],
    kinds: Sequence[str],
    phase_count: int,
    rule: CircuitRule | None,
) -> list[tuple[float, int, str, CatalogItem, str | None]]:
    """(in_a, poles, catalog_id, item, curve) hợp lệ, sắp tăng dần."""
    allowed_poles = poles_for(phase_count)
    out = []
    for item in catalog:
        if item.category != "protective_device" or item.specs.get("kind") not in kinds:
            continue
        in_a = as_float(item.specs.get("in_a"))
        poles = as_float(item.specs.get("poles"))
        if in_a is None or poles is None or int(poles) not in allowed_poles:
            continue
        if as_float(item.specs.get("modules")) is None:
            continue
        ok, curve = _curve(item, rule)
        if not ok:
            continue
        out.append((in_a, int(poles), item.catalog_id, item, curve))
    out.sort(key=lambda c: (c[0], kinds.index(str(c[3].specs.get("kind"))), c[1], c[2]))
    return out


def select_protection(
    catalog: Sequence[CatalogItem],
    *,
    owner_type: str,
    owner_id: str,
    kinds: Sequence[str],
    phase_count: int,
    ib_a: float,
    rule: CircuitRule | None,
    min_in_a: float | None = None,
    min_breaking_ka: float | None = None,
) -> tuple[ProtectionSpec | None, dict[str, Any]]:
    """Thiết bị In nhỏ nhất thỏa điều kiện; None kèm dữ liệu chẩn đoán khi không có."""
    floor = max(ib_a, (rule.min_in_a if rule and rule.min_in_a else 0.0), min_in_a or 0.0)
    candidates = protection_candidates(catalog, kinds, phase_count, rule)
    for in_a, _poles, _catalog_id, item, curve in candidates:
        if in_a + 1e-9 < floor:
            continue
        specs = item.specs
        if min_breaking_ka is not None:
            capacity = as_float(specs.get("breaking_capacity_ka"))
            if capacity is None or capacity + 1e-9 < min_breaking_ka:
                continue
        return protection_spec(item, curve, owner_type, owner_id), {}
    return None, {
        "required_in_a": floor,
        "kinds": list(kinds),
        "candidates": len(candidates),
        "max_in_a": candidates[-1][0] if candidates else None,
        "min_breaking_ka": min_breaking_ka,
    }
