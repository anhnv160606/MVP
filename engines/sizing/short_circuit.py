"""Bước 3.6 ``sizing_check_short_circuit`` (§12.6, §13.4): Ik max/min, cắt tự động, nhiệt.

Tổng trở nguồn ``Zs`` (mỗi pha) từ ``nguon_cap``:

- ``r_source_mohm`` + ``x_source_mohm`` → ``Zs = R + jX``;
- hoặc ``ik3_ka``: nguồn 3 pha ``|Zs| = c_max·Un/(√3·Ik3)``, nguồn 1 pha ``|Zs| = c_max·U0/(2·Ik)``
  (Ik = dòng ngắn mạch pha–trung tính tại điểm đấu nối);
- hoặc ``cong_suat_ba_kva`` + ``uk_pct``: ``|Zs| = uk/100 · Un²/S``.

Khi chỉ biết ``|Zs|``, Ik max coi ``Zs`` thuần kháng và Ik min coi ``Zs`` thuần trở (cùng phía an toàn
khi cộng với tổng trở cáp). ``Zs_loop = 2·Zs``.

- Ik max thanh cái: 3 pha ``c_max·Un/(√3·|Zs + ΣZ_feeder|)``, 1 pha ``c_max·U0/|Zs_loop + 2ΣZ_feeder|``
  (R ở 20 °C = ``r20_ohm_per_km`` catalog).
- Ik min cuối tuyến: ``c_min·U0/|Zs_loop + Σ(Z_pha + Z_PE)|`` với R × ``HE_SO_RHO_NGAN_MACH``.
- ``breaking_ok``: Icn/Icu ≥ Ik max tại tủ đặt thiết bị (thiếu Icn → ``PLAYBOOK_MISSING_DATA``).
- TN: ``Ik_min ≥ Ia = HE_SO_CAT_TUC_THOI_<đường cong> × In``, hoặc tuyến có RCD (RCBO / nhóm RCCB
  chung) và ``Ik_min ≥ IΔn``. TT: bắt buộc RCD, ``RA × IΔn ≤ 50 V`` (RA = ``nguon_cap``
  .dien_tro_noi_dat_ra_ohm, thiếu → tham số ``DIEN_TRO_NOI_DAT_RA_OHM``).
- Nhiệt: ``k²S² ≥ I²t`` (thiếu I²t → ``thermal_ok=None`` + cảnh báo ``PLAYBOOK_MISSING_DATA``).

Hành động gợi ý: Icn thiếu → ``increase_breaking_capacity``; cắt không đảm bảo → TT
``add_rcd``; TN ``increase_section`` (còn tiết diện ≤ tối đa) → ``change_curve`` (đường cong
cho phép có hệ số nhỏ hơn) → ``add_rcd``; nhiệt fail → ``increase_section``. Hàm thuần.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from contracts.common import ErrorCode, Issue, MissingData, Severity
from contracts.playbook import SupplyProfile
from contracts.sizing import (
    BusbarFault,
    LineSizing,
    ShortCircuitAction,
    ShortCircuitCheck,
    ShortCircuitResult,
    SizingWorkspace,
)
from engines.circuits.common import PlaybookBlocked
from engines.sizing.common import missing, require_params
from engines.sizing.network import Network, pe_impedance, phase_impedance, supply_profile
from engines.sizing.voltage_drop import VoltageDropContext

C_MAX = "HE_SO_C_MAX"
C_MIN = "HE_SO_C_MIN"
RHO_SHORT_CIRCUIT = "HE_SO_RHO_NGAN_MACH"
INSTANT_TRIP = {
    "B": "HE_SO_CAT_TUC_THOI_B",
    "C": "HE_SO_CAT_TUC_THOI_C",
    "D": "HE_SO_CAT_TUC_THOI_D",
}
EARTH_RESISTANCE = "DIEN_TRO_NOI_DAT_RA_OHM"
# §13.4: điện áp tiếp xúc cho phép của hệ TT (RA·IΔn ≤ 50 V) — giá trị tiêu chuẩn, như 1,45 ở §13.2.
TOUCH_VOLTAGE_LIMIT_V = 50.0
RCD_KINDS = ("rcbo", "rccb")
TOL = 1e-9


@dataclass(frozen=True)
class Source:
    z_max: complex  # mỗi pha, dùng cho Ik max
    z_min: complex  # mỗi pha, dùng cho Ik min
    three_phase: bool


def _missing_supply(supply: SupplyProfile, field: str, reason: str) -> PlaybookBlocked:
    return PlaybookBlocked(
        [
            MissingData(
                entity_type="supply_profile",
                entity_id=supply.supply_profile_id,
                field=field,
                source="playbook",
                reason=reason,
            )
        ]
    )


def source_impedance(supply: SupplyProfile, c_max: float) -> Source:
    three = supply.phases == 3
    if supply.r_source_mohm is not None and supply.x_source_mohm is not None:
        z = complex(supply.r_source_mohm / 1000, supply.x_source_mohm / 1000)
        return Source(z, z, three)
    magnitude: float | None = None
    if supply.ik3_ka:
        ik = supply.ik3_ka * 1000
        magnitude = (
            c_max * supply.un_v / (math.sqrt(3) * ik) if three else c_max * supply.u0_v / (2 * ik)
        )
    elif supply.transformer_kva and supply.uk_pct:
        magnitude = supply.uk_pct / 100 * supply.un_v**2 / (supply.transformer_kva * 1000)
    if magnitude is None:
        raise _missing_supply(
            supply,
            "ik3_diem_dau_noi_ka",
            "nguồn cấp thiếu dữ liệu ngắn mạch (Ik3, hoặc S + uk%, hoặc R/X nguồn)",
        )
    return Source(complex(0.0, magnitude), complex(magnitude, 0.0), three)


@dataclass(frozen=True)
class ShortCircuitContext:
    ws: SizingWorkspace
    net: Network
    supply: SupplyProfile
    source: Source
    params: dict[str, float]
    ra_ohm: float | None
    vd: VoltageDropContext

    @classmethod
    def build(cls, ws: SizingWorkspace, lines: Sequence[LineSizing]) -> ShortCircuitContext:
        supply = supply_profile(ws)
        curves = sorted({line.protection.curve for line in lines if line.protection.curve})
        params = require_params(
            ws, [C_MAX, C_MIN, RHO_SHORT_CIRCUIT] + [INSTANT_TRIP[c] for c in curves]
        )
        ra = None
        if supply.earthing_system == "TT":
            ra = supply.earth_resistance_ohm
            if ra is None:
                ra = require_params(ws, [EARTH_RESISTANCE])[EARTH_RESISTANCE]
        source = source_impedance(supply, params[C_MAX])
        vd = VoltageDropContext.build(ws, lines)
        return cls(ws, vd.net, supply, source, params, ra, vd)

    def _chain(self, panel_id: str | None, lines: dict[str, LineSizing]) -> list[LineSizing]:
        return [
            lines[f.feeder_id] for f in self.net.chain_to_panel(panel_id) if f.feeder_id in lines
        ]

    def _three_phase_at(self, panel_id: str | None) -> bool:
        if panel_id is not None and panel_id in self.net.feeder_into:
            return len(self.net.feeder_into[panel_id].phases) == 3
        return self.source.three_phase

    def ik_max_a(self, panel_id: str | None, lines: dict[str, LineSizing]) -> float:
        z_feeders = sum((phase_impedance(f) for f in self._chain(panel_id, lines)), complex(0, 0))
        c_max = self.params[C_MAX]
        if self._three_phase_at(panel_id):
            return c_max * self.supply.un_v / (math.sqrt(3) * abs(self.source.z_max + z_feeders))
        return c_max * self.supply.u0_v / abs(2 * self.source.z_max + 2 * z_feeders)

    def loop_min(self, panel_id: str | None, lines: dict[str, LineSizing]) -> complex:
        hot = self.params[RHO_SHORT_CIRCUIT]
        loop = 2 * self.source.z_min
        for feeder in self._chain(panel_id, lines):
            loop += phase_impedance(feeder, hot) + pe_impedance(feeder, hot)
        return loop

    def ik_min_a(self, loop: complex) -> float:
        return self.params[C_MIN] * self.supply.u0_v / abs(loop)

    def rcd_idn_a(self, line: LineSizing) -> float | None:
        if line.protection.kind in RCD_KINDS and line.protection.idn_ma:
            return line.protection.idn_ma / 1000
        if line.owner_type == "circuit":
            group_id = self.net.circuits[line.owner_id].rcd_group_id
            group = next((g for g in self.ws.panels.rcd_groups if g.rcd_group_id == group_id), None)
            if group is not None and group.required_idn_ma:
                return group.required_idn_ma / 1000
        return None

    def lower_curve(self, line: LineSizing) -> bool:
        """Có đường cong cho phép (CircuitRule.allowed_curves) cắt tức thời thấp hơn hiện tại."""
        curve = line.protection.curve
        if line.owner_type != "circuit" or curve is None:
            return False
        group = self.net.circuits[line.owner_id].circuit_group
        rule = next((r for r in self.ws.playbook.circuit_rules if r.circuit_group == group), None)
        order = ("B", "C", "D")
        return rule is not None and any(
            order.index(c) < order.index(curve) for c in rule.allowed_curves
        )


def _issue(code: str, line: LineSizing, message: str, data: dict[str, Any]) -> Issue:
    return Issue(
        code=code,
        severity=Severity.ERROR,
        message=message,
        entity_type=line.owner_type,
        entity_id=line.owner_id,
        data=data,
    )


def busbar_faults(ctx: ShortCircuitContext, lines: dict[str, LineSizing]) -> list[BusbarFault]:
    out = []
    for panel in sorted(ctx.ws.panels.panels, key=lambda p: p.panel_id):
        out.append(
            BusbarFault(
                panel_id=panel.panel_id,
                ik_max_ka=round(ctx.ik_max_a(panel.panel_id, lines) / 1000, 4),
                ik_min_ka=round(ctx.ik_min_a(ctx.loop_min(panel.panel_id, lines)) / 1000, 4),
            )
        )
    return out


def _check_line(
    ctx: ShortCircuitContext, line: LineSizing, by_owner: dict[str, LineSizing]
) -> tuple[ShortCircuitCheck, ShortCircuitAction, list[Issue]]:
    issues: list[Issue] = []
    origin = ctx.net.origin_panel(line)
    ik_max = ctx.ik_max_a(origin, by_owner)
    hot = ctx.params[RHO_SHORT_CIRCUIT]
    loop = ctx.loop_min(origin, by_owner) + phase_impedance(line, hot) + pe_impedance(line, hot)
    ik_min = ctx.ik_min_a(loop)
    p = line.protection
    data: dict[str, Any] = {
        "ik_max_ka": round(ik_max / 1000, 4),
        "ik_min_ka": round(ik_min / 1000, 4),
        "catalog_id": p.catalog_id,
    }

    if p.breaking_capacity_ka is None:
        breaking_ok = False
        issues.append(
            missing(
                f"Thiết bị {p.catalog_id} thiếu khả năng cắt (Icn/Icu)",
                entity_type=line.owner_type,
                entity_id=line.owner_id,
                data={"catalog_id": p.catalog_id, "table": "thiet_bi_dong_cat"},
            )
        )
    else:
        breaking_ok = p.breaking_capacity_ka * 1000 + TOL >= ik_max
        if not breaking_ok:
            issues.append(
                _issue(
                    ErrorCode.BREAKING_CAPACITY_INSUFFICIENT,
                    line,
                    f"Khả năng cắt {p.breaking_capacity_ka:g} kA < Ik max {ik_max / 1000:.2f} kA",
                    {**data, "breaking_capacity_ka": p.breaking_capacity_ka},
                )
            )

    idn = ctx.rcd_idn_a(line)
    ia: float | None = None
    if ctx.supply.earthing_system == "TT":
        ra = ctx.ra_ohm or 0.0
        disconnection_ok = idn is not None and ra * idn <= TOUCH_VOLTAGE_LIMIT_V + TOL
        if not disconnection_ok:
            touch = None if idn is None else round(ra * idn, 3)
            reason = (
                "hệ TT bắt buộc có RCD nhưng tuyến không có RCD"
                if idn is None
                else f"RA·IΔn = {touch:g} V > {TOUCH_VOLTAGE_LIMIT_V:g} V"
            )
            issues.append(
                _issue(
                    ErrorCode.DISCONNECTION_NOT_ASSURED,
                    line,
                    f"Không bảo đảm cắt tự động (TT): {reason}",
                    {**data, "ra_ohm": ra, "idn_a": idn, "touch_voltage_v": touch},
                )
            )
    else:
        if p.curve is not None:
            ia = ctx.params[INSTANT_TRIP[p.curve]] * p.in_a
        disconnection_ok = (ia is not None and ik_min + TOL >= ia) or (
            idn is not None and ik_min + TOL >= idn
        )
        if ia is None and idn is None:
            issues.append(
                missing(
                    f"Thiết bị {p.catalog_id} thiếu đường cong/ngưỡng cắt tức thời",
                    entity_type=line.owner_type,
                    entity_id=line.owner_id,
                    data={"catalog_id": p.catalog_id, "table": "thiet_bi_dong_cat"},
                )
            )
        elif not disconnection_ok:
            issues.append(
                _issue(
                    ErrorCode.DISCONNECTION_NOT_ASSURED,
                    line,
                    f"Ik min cuối tuyến {ik_min:.0f} A < dòng cắt tức thời Ia {ia or 0:.0f} A",
                    {**data, "ia_a": ia},
                )
            )

    thermal_ok: bool | None = None
    if p.i2t_a2s is None:
        issues.append(
            Issue(
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                severity=Severity.WARNING,
                message=f"Thiết bị {p.catalog_id} chưa có I²t: chưa kiểm tra bền nhiệt cáp",
                entity_type=line.owner_type,
                entity_id=line.owner_id,
                data={"catalog_id": p.catalog_id, "table": "thiet_bi_dong_cat", "field": "i2t_a2s"},
            )
        )
    else:
        withstand = (line.cable.k_thermal * line.cable.phase_mm2) ** 2
        thermal_ok = withstand + TOL >= p.i2t_a2s
        if not thermal_ok:
            issues.append(
                _issue(
                    ErrorCode.THERMAL_WITHSTAND_FAILED,
                    line,
                    f"k²S² = {withstand:.0f} A²s < I²t {p.i2t_a2s:.0f} A²s",
                    {**data, "k2s2_a2s": withstand, "i2t_a2s": p.i2t_a2s},
                )
            )

    can_upsize = ctx.vd.next_section(line) is not None
    action: ShortCircuitAction = "none"
    if not breaking_ok and p.breaking_capacity_ka is not None:
        action = "increase_breaking_capacity"
    elif not disconnection_ok and (
        ctx.supply.earthing_system == "TT" or ia is not None or idn is not None
    ):
        if ctx.supply.earthing_system == "TT":
            action = "add_rcd"
        elif can_upsize:
            action = "increase_section"
        elif ctx.lower_curve(line):
            action = "change_curve"
        else:
            action = "add_rcd"
    elif thermal_ok is False:
        action = "increase_section"
    check = ShortCircuitCheck(
        ik_max_origin_ka=round(ik_max / 1000, 4),
        ik_min_end_ka=round(ik_min / 1000, 4),
        breaking_ok=breaking_ok,
        disconnection_ok=disconnection_ok,
        thermal_ok=thermal_ok,
        loop_impedance_ohm=round(abs(loop), 5),
    )
    return check, action, issues


def check_short_circuit(
    ws: SizingWorkspace,
    lines: Sequence[LineSizing],
    owner_ids: Sequence[str] | None = None,
    context: ShortCircuitContext | None = None,
) -> tuple[list[ShortCircuitResult], list[BusbarFault], list[Issue]]:
    """3.6 cho các tuyến (lọc ``owner_ids``) và Ik tại thanh cái mọi tủ."""
    ctx = context or ShortCircuitContext.build(ws, lines)
    by_owner = {line.owner_id: line for line in lines}
    wanted = set(owner_ids) if owner_ids is not None else None
    results: list[ShortCircuitResult] = []
    issues: list[Issue] = []
    for line in lines:
        if wanted is not None and line.owner_id not in wanted:
            continue
        check, action, line_issues = _check_line(ctx, line, by_owner)
        results.append(
            ShortCircuitResult(owner_id=line.owner_id, check=check, suggested_action=action)
        )
        issues.extend(line_issues)
    return results, busbar_faults(ctx, by_owner), issues
