"""Bước 3.5 ``sizing_check_voltage_drop`` (§12.6, §13.3): sụt áp cộng dồn từ điểm đấu nối nguồn.

- ``ΔU% = 100 × b × (R × L × cosφ + X × L × sinφ) × Ib / U0``; ``b = 2`` mạch 1 pha, ``b = 1`` mạch
  3 pha (theo U0). ``R`` = ``r20_ohm_per_km`` của catalog quy đổi về nhiệt độ làm việc bằng tỉ lệ
  ``RHO_<VL>_LAM_VIEC_OHM_MM2_M / RHO_<VL>_20_OHM_MM2_M``; ``X`` = ``x_ohm_per_km`` (catalog hoặc
  ``LAMBDA_MAC_DINH_OHM_M``, đã gán ở 3.4); ``L = route.length_total_m``; ``cosφ`` của mạch/feeder
  (mạch thiếu → ``CircuitRule.default_power_factor``).
- **Cộng dồn:** ``du_upstream`` = tổng ``du_own`` của chuỗi feeder từ nguồn tới tủ đầu tuyến.
- Giới hạn mạch nhánh: min ``lop_dau_cuoi.gioi_han_sut_ap_pct`` của các lớp đầu cuối cùng
  ``circuit_group`` → ``CircuitRule.voltage_drop_limit_pct`` → ``SUT_AP_MAX_CHIEU_SANG_PCT`` (mạch
  chiếu sáng) / ``SUT_AP_MAX_KHAC_PCT``. Feeder: giới hạn nhỏ nhất của các mạch phía sau.
- Không đạt → ``suggested_phase_mm2`` = tiết diện nhỏ nhất (trong các cáp 3.4 chọn được) đạt, không
  vượt ``TIET_DIEN_TOI_DA_MACH_NHANH_MM2`` / ``TIET_DIEN_TOI_DA_FEEDER_MM2``; không có →
  ``VOLTAGE_DROP_UNRESOLVABLE``; có → ``VOLTAGE_DROP_EXCEEDED`` (vòng lặp sẽ tăng tiết diện).

Thiếu tham số → ``PlaybookBlocked``. Hàm thuần.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from contracts.common import ErrorCode, Issue, Severity
from contracts.sizing import (
    CableSpec,
    LineSizing,
    SizingWorkspace,
    VoltageDropCheck,
    VoltageDropResult,
)
from engines.sizing.cable import cable_options
from engines.sizing.common import is_locked, missing, require_params
from engines.sizing.network import Network, supply_profile

LIMIT_LIGHTING = "SUT_AP_MAX_CHIEU_SANG_PCT"
LIMIT_OTHER = "SUT_AP_MAX_KHAC_PCT"
FEEDER_ALLOCATION = "SUT_AP_PHAN_BO_TRUC_PCT"
MAX_SECTION_BRANCH = "TIET_DIEN_TOI_DA_MACH_NHANH_MM2"
MAX_SECTION_FEEDER = "TIET_DIEN_TOI_DA_FEEDER_MM2"
RHO_WORKING = {"Cu": "RHO_CU_LAM_VIEC_OHM_MM2_M", "Al": "RHO_AL_LAM_VIEC_OHM_MM2_M"}
RHO_20 = {"Cu": "RHO_CU_20_OHM_MM2_M", "Al": "RHO_AL_20_OHM_MM2_M"}
TOL = 1e-9


@dataclass(frozen=True)
class VoltageDropContext:
    ws: SizingWorkspace
    net: Network
    params: dict[str, float]
    u0_v: float

    @classmethod
    def build(cls, ws: SizingWorkspace, lines: Sequence[LineSizing]) -> VoltageDropContext:
        materials = sorted({line.cable.material for line in lines})
        codes = [LIMIT_LIGHTING, LIMIT_OTHER, MAX_SECTION_BRANCH, MAX_SECTION_FEEDER]
        for material in materials:
            codes += [RHO_WORKING[material], RHO_20[material]]
        params = require_params(ws, codes)
        return cls(ws, Network.of(ws), params, supply_profile(ws).u0_v)

    def r_factor(self, material: str) -> float:
        return self.params[RHO_WORKING[material]] / self.params[RHO_20[material]]

    def max_section(self, line: LineSizing) -> float:
        code = MAX_SECTION_FEEDER if line.owner_type == "feeder" else MAX_SECTION_BRANCH
        return self.params[code]

    def power_factor(self, line: LineSizing) -> float | None:
        if line.owner_type == "feeder":
            return self.net.feeders[line.owner_id].power_factor
        circuit = self.net.circuits[line.owner_id]
        if circuit.power_factor is not None:
            return circuit.power_factor
        rule = next(
            (r for r in self.ws.playbook.circuit_rules if r.circuit_group == circuit.circuit_group),
            None,
        )
        return rule.default_power_factor if rule else None

    def circuit_limit(self, circuit_id: str) -> float:
        circuit = self.net.circuits[circuit_id]
        terminal = [
            t.voltage_drop_limit_pct
            for t in self.ws.playbook.terminal_classes
            if t.circuit_group == circuit.circuit_group and t.voltage_drop_limit_pct is not None
        ]
        if terminal:
            return min(terminal)
        rule = next(
            (r for r in self.ws.playbook.circuit_rules if r.circuit_group == circuit.circuit_group),
            None,
        )
        if rule is not None and rule.voltage_drop_limit_pct is not None:
            return rule.voltage_drop_limit_pct
        lighting = circuit.kind == "lighting" or (rule is not None and rule.kind == "lighting")
        return self.params[LIMIT_LIGHTING if lighting else LIMIT_OTHER]

    def limit(self, line: LineSizing) -> float:
        if line.owner_type == "circuit":
            return self.circuit_limit(line.owner_id)
        limits = [
            self.circuit_limit(c.circuit_id) for c in self.net.downstream_circuits(line.owner_id)
        ]
        return min(limits) if limits else self.params[LIMIT_OTHER]

    def du_own(self, line: LineSizing, cable: CableSpec | None = None) -> float | None:
        cos_phi = self.power_factor(line)
        if cos_phi is None:
            return None
        cable = cable or line.cable
        sin_phi = math.sqrt(max(0.0, 1 - cos_phi**2))
        b = 2 if len(line.phases) <= 1 else 1
        r = cable.r20_ohm_per_km / 1000 * self.r_factor(cable.material)
        x = cable.x_ohm_per_km / 1000
        du_v = b * (r * line.length_m * cos_phi + x * line.length_m * sin_phi) * line.ib_a
        return 100 * du_v / self.u0_v

    def _options(self, line: LineSizing) -> list[tuple[float, CableSpec]]:
        top = self.max_section(line)
        return [
            (section, spec)
            for section, _iz, spec in cable_options(self.ws, line)
            if section > line.cable.phase_mm2 + TOL and section <= top + TOL
        ]

    def suggest(self, line: LineSizing, upstream_pct: float, limit_pct: float) -> float | None:
        """Tiết diện nhỏ nhất (lớn hơn hiện tại, ≤ tối đa) để ``du_total ≤ limit``."""
        for section, spec in self._options(line):
            du = self.du_own(line, spec)
            if du is not None and upstream_pct + du <= limit_pct + TOL:
                return section
        return None

    def allocation_section(self, line: LineSizing, allocation_pct: float) -> float | None:
        """Feeder: tiết diện nhỏ nhất để ``du_own ≤ allocation``; không có → tiết diện tối đa."""
        options = self._options(line)
        for section, spec in options:
            du = self.du_own(line, spec)
            if du is not None and du <= allocation_pct + TOL:
                return section
        return options[-1][0] if options else None

    def next_section(self, line: LineSizing) -> float | None:
        options = self._options(line)
        return options[0][0] if options else None


def _issue(code: str, line: LineSizing, message: str, data: dict[str, Any]) -> Issue:
    return Issue(
        code=code,
        severity=Severity.ERROR,
        message=message,
        entity_type=line.owner_type,
        entity_id=line.owner_id,
        data=data,
    )


def check_voltage_drop(
    ws: SizingWorkspace,
    lines: Sequence[LineSizing],
    owner_ids: Sequence[str] | None = None,
    context: VoltageDropContext | None = None,
) -> tuple[list[VoltageDropResult], list[Issue]]:
    """3.5 cho các tuyến ``lines`` (lọc ``owner_ids``); feeder tính trước để cộng dồn."""
    ctx = context or VoltageDropContext.build(ws, lines)
    issues: list[Issue] = []
    own: dict[str, float] = {}
    for line in lines:
        du = ctx.du_own(line)
        if du is None:
            issues.append(
                missing(
                    "Thiếu hệ số công suất (cosφ) để tính sụt áp",
                    entity_type=line.owner_type,
                    entity_id=line.owner_id,
                    data={"field": "power_factor", "table": "quy_tac_phan_mach"},
                )
            )
            continue
        own[line.owner_id] = du
    wanted = set(owner_ids) if owner_ids is not None else None
    results: list[VoltageDropResult] = []
    warned: set[str] = set()
    for line in lines:
        if line.owner_id not in own or (wanted is not None and line.owner_id not in wanted):
            continue
        upstream = 0.0
        for feeder in ctx.net.upstream(line):
            if feeder.feeder_id in own:
                upstream += own[feeder.feeder_id]
            elif feeder.feeder_id not in warned:
                warned.add(feeder.feeder_id)
                issues.append(
                    Issue(
                        code=ErrorCode.NO_ROUTE,
                        severity=Severity.WARNING,
                        message="Feeder chưa có cáp (không có route/sizing): sụt áp cộng dồn "
                        "phía sau không gồm feeder này",
                        entity_type="feeder",
                        entity_id=feeder.feeder_id,
                    )
                )
        du_own = own[line.owner_id]
        limit = ctx.limit(line)
        total = upstream + du_own
        ok = total <= limit + TOL
        check = VoltageDropCheck(
            du_own_pct=round(du_own, 4),
            du_upstream_pct=round(upstream, 4),
            du_total_pct=round(total, 4),
            limit_pct=limit,
            ok=ok,
        )
        suggested = line.cable.phase_mm2 if ok else ctx.suggest(line, upstream, limit)
        results.append(
            VoltageDropResult(owner_id=line.owner_id, check=check, suggested_phase_mm2=suggested)
        )
        if ok:
            continue
        data: dict[str, Any] = {
            "du_total_pct": check.du_total_pct,
            "du_upstream_pct": check.du_upstream_pct,
            "limit_pct": limit,
            "phase_mm2": line.cable.phase_mm2,
            "max_phase_mm2": ctx.max_section(line),
        }
        if is_locked(line.meta.locked_fields, "cable"):
            data["locked_fields"] = list(line.meta.locked_fields)
            issues.append(
                _issue(
                    ErrorCode.VOLTAGE_DROP_EXCEEDED,
                    line,
                    f"Sụt áp {total:.2f}% > {limit:g}% nhưng cáp đã bị kỹ sư khóa",
                    data,
                )
            )
        elif suggested is None:
            issues.append(
                _issue(
                    ErrorCode.VOLTAGE_DROP_UNRESOLVABLE,
                    line,
                    f"Sụt áp {total:.2f}% > {limit:g}% kể cả với tiết diện tối đa "
                    f"{ctx.max_section(line):g} mm² (cần dời tủ hoặc tách mạch)",
                    data,
                )
            )
        else:
            data["suggested_phase_mm2"] = suggested
            issues.append(
                _issue(
                    ErrorCode.VOLTAGE_DROP_EXCEEDED,
                    line,
                    f"Sụt áp {total:.2f}% > {limit:g}%: cần tiết diện {suggested:g} mm²",
                    data,
                )
            )
    return results, issues
