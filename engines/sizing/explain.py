"""``sizing_explain_entity`` (§12.6): giải thích một kết quả sizing bằng các bước tính đã thế số.

Chỉ đọc ``SizingPayload`` đã lưu và ``SizingWorkspace`` (playbook đã ghim); không tính lại phương án.
Công thức theo §13 (cùng công thức với engine 3.4–3.8); số in ra là số đã lưu trong payload hoặc
tính lại từ đúng tham số playbook đã ghim. Hàm thuần.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from contracts.playbook import DesignParameter
from contracts.sizing import (
    ContainmentSizing,
    ExplainEntityOutput,
    LineSizing,
    PanelSelection,
    RcdSelection,
    SizingPayload,
    SizingWorkspace,
)
from engines.circuits.common import PlaybookBlocked
from engines.sizing.cable import OVERLOAD_RATIO
from engines.sizing.containment import DIAMETER_RATIO, FILL_CONDUIT, FILL_TRAY, cable_area_mm2
from engines.sizing.network import supply_profile
from engines.sizing.short_circuit import (
    C_MAX,
    C_MIN,
    EARTH_RESISTANCE,
    INSTANT_TRIP,
    RHO_SHORT_CIRCUIT,
    TOUCH_VOLTAGE_LIMIT_V,
)
from engines.sizing.voltage_drop import RHO_20, RHO_WORKING, VoltageDropContext

SELECTIVITY_RATIO = "TI_LE_CHON_LOC"
MODULE_SPARE = "DU_PHONG_MO_DUN_PCT"
RCD_SIMULTANEITY = "HE_SO_DONG_THOI_NHOM_RCD"


def _ok(flag: bool | None) -> str:
    return "đạt" if flag else ("chưa kiểm tra" if flag is None else "KHÔNG đạt")


def _params(ws: SizingWorkspace, codes: Iterable[str]) -> list[DesignParameter]:
    out = []
    for code in dict.fromkeys(codes):
        parameter = ws.playbook.parameters.get(code)
        if parameter is not None:
            out.append(parameter)
    return out


def _value(ws: SizingWorkspace, code: str) -> float | None:
    parameter = ws.playbook.parameters.get(code)
    return parameter.value_num if parameter is not None else None


# --- tuyến ------------------------------------------------------------------------------------


def _explain_line(
    ws: SizingWorkspace, payload: SizingPayload, line: LineSizing
) -> tuple[list[str], list[str]]:
    c, p, ins = line.cable, line.protection, line.installation
    o, vd, sc = line.overload, line.voltage_drop, line.short_circuit
    codes: list[str] = []
    steps = [
        f"1. Dòng tính toán: Ib = {line.ib_a:.2f} A ({line.owner_type} {line.owner_id}, pha "
        f"{'/'.join(line.phases)}, L = {line.length_m:.2f} m).",
        f"2. Điều kiện lắp đặt (đoạn {ins.governing_segment_id}): phương pháp {ins.method}, "
        f"{ins.ambient_c:g} °C → k_t = {ins.k_temperature:g}; {ins.grouped_circuits} mạch chung → "
        f"k_g = {ins.k_grouping:g}; k = k_t × k_g × k_khác = {ins.k_temperature:g} × "
        f"{ins.k_grouping:g} × {ins.k_other:g} = {ins.k_total:.3f}.",
        f"3. Thiết bị bảo vệ {p.kind.upper()} {p.catalog_id}: In = {p.in_a:g} A ≥ Ib = "
        f"{line.ib_a:.2f} A, {p.poles} cực"
        + (f", đường cong {p.curve}" if p.curve else "")
        + (f", IΔn {p.idn_ma} mA loại {p.rcd_type}" if p.idn_ma else "")
        + ".",
    ]
    iz_table = o.iz_a / ins.k_total if ins.k_total > 0 else 0.0
    steps.append(
        f"4. Cáp {c.designation} ({c.catalog_id}), {c.phase_mm2:g} mm²: Iz = Iz_bảng × k = "
        f"{iz_table:.1f} × {ins.k_total:.3f} = {o.iz_a:.1f} A."
    )
    steps.append(
        f"5. Quá tải: Ib {o.ib_a:.2f} ≤ In {o.in_a:g} ≤ Iz {o.iz_a:.1f} A và I2 = {o.i2_a:.1f} A ≤ "
        f"{OVERLOAD_RATIO:g} × Iz = {OVERLOAD_RATIO * o.iz_a:.1f} A → {_ok(o.ok)}."
    )
    try:
        ctx = VoltageDropContext.build(ws, payload.lines)
        cos_phi = ctx.power_factor(line)
        codes += [RHO_WORKING[c.material], RHO_20[c.material]]
        if cos_phi is not None:
            sin_phi = math.sqrt(max(0.0, 1 - cos_phi**2))
            b = 2 if len(line.phases) <= 1 else 1
            r = c.r20_ohm_per_km / 1000 * ctx.r_factor(c.material)
            x = c.x_ohm_per_km / 1000
            steps.append(
                f"6. Sụt áp: R = r20 × ρ_lv/ρ20 = {c.r20_ohm_per_km:g}/1000 × "
                f"{ctx.r_factor(c.material):.4f} = {r:.6f} Ω/m, X = {x:.6f} Ω/m; ΔU% = 100 × b × "
                f"(R·L·cosφ + X·L·sinφ) × Ib / U0 = 100 × {b} × ({r:.6f} × {line.length_m:.2f} × "
                f"{cos_phi:g} + {x:.6f} × {line.length_m:.2f} × {sin_phi:.3f}) × {line.ib_a:.2f} / "
                f"{ctx.u0_v:g} = {vd.du_own_pct:.3f} %."
            )
    except PlaybookBlocked:
        steps.append("6. Sụt áp: thiếu tham số playbook để thế số (xem PLAYBOOK_MISSING_DATA).")
    steps.append(
        f"7. ΔU tổng = ΔU thượng nguồn {vd.du_upstream_pct:.3f} % + {vd.du_own_pct:.3f} % = "
        f"{vd.du_total_pct:.3f} % ≤ giới hạn {vd.limit_pct:g} % → {_ok(vd.ok)}."
    )
    codes += [C_MAX, C_MIN, RHO_SHORT_CIRCUIT]
    icn = "?" if p.breaking_capacity_ka is None else f"{p.breaking_capacity_ka:g}"
    steps.append(
        f"8. Ngắn mạch: Ik max tại thanh cái = {sc.ik_max_origin_ka:.3f} kA; Icn/Icu = {icn} kA "
        f"→ {_ok(sc.breaking_ok)}. Ik min cuối tuyến = {sc.ik_min_end_ka:.4f} kA "
        f"(|Z vòng| = {sc.loop_impedance_ohm:.4f} Ω, nguồn {supply_profile(ws).earthing_system})."
    )
    supply = supply_profile(ws)
    if supply.earthing_system == "TT":
        # V17: hệ TT không cắt bằng Ia của CB mà bằng RCD (RA·IΔn ≤ 50 V); trước đây bước này
        # in so sánh Ik min với Ia nên kỹ sư tưởng lỗi do dòng ngắn mạch.
        ra = supply.earth_resistance_ohm
        if ra is None:
            codes.append(EARTH_RESISTANCE)
            ra = _value(ws, EARTH_RESISTANCE)
        ra_text = "?" if ra is None else f"{ra:g}"
        if not p.idn_ma:
            steps.append(
                "9. Cắt tự động (hệ TT): bảo vệ chạm vỏ dựa vào RCD, nhưng mạch không có RCD → "
                f"{_ok(sc.disconnection_ok)}. Sửa: đưa mạch vào một nhóm RCD ở bước tủ điện "
                "(không phải tăng tiết diện hay đổi CB)."
            )
        else:
            touch = "?" if ra is None else f"{ra * p.idn_ma / 1000:.2f}"
            steps.append(
                f"9. Cắt tự động (hệ TT): RA × IΔn = {ra_text} Ω × {p.idn_ma / 1000:g} A = "
                f"{touch} V ≤ {TOUCH_VOLTAGE_LIMIT_V:g} V → {_ok(sc.disconnection_ok)}."
            )
    elif p.curve is not None:
        code = INSTANT_TRIP[p.curve]
        codes.append(code)
        factor = _value(ws, code)
        if factor is not None:
            ia = factor * p.in_a
            steps.append(
                f"9. Cắt tự động: Ia = {code} × In = {factor:g} × {p.in_a:g} = {ia:.0f} A; "
                f"Ik min = {sc.ik_min_end_ka * 1000:.0f} A"
                + (f", RCD IΔn {p.idn_ma} mA" if p.idn_ma else "")
                + f" → {_ok(sc.disconnection_ok)}."
            )
    else:
        steps.append(f"9. Cắt tự động (RCD) → {_ok(sc.disconnection_ok)}.")
    steps.append(
        f"10. Bền nhiệt k²S² ≥ I²t (k = {c.k_thermal:g}, S = {c.phase_mm2:g} mm²) → "
        f"{_ok(sc.thermal_ok)}; số lần tăng tiết diện/In: {line.iterations}."
    )
    if line.meta.locked_fields:
        steps.append(f"Trường kỹ sư đã khóa: {', '.join(line.meta.locked_fields)}.")
    return steps, codes


def _explain_rcd(
    ws: SizingWorkspace, selection: RcdSelection
) -> tuple[list[str], list[str], list[str]]:
    group = next(
        (g for g in ws.panels.rcd_groups if g.rcd_group_id == selection.rcd_group_id), None
    )
    steps = []
    if group is not None:
        steps.append(
            f"1. Nhóm {group.name} ({group.implementation}), {len(group.circuit_ids)} mạch: IΔn yêu "
            f"cầu {group.required_idn_ma} mA, loại ≥ {group.required_type}."
        )
    steps.append(
        f"2. In thượng nguồn = {selection.upstream_in_a:g} A; Σ In phía dưới = "
        f"{selection.sum_downstream_in_a:g} A."
    )
    catalog: list[str] = []
    if selection.protection is not None:
        pr = selection.protection
        catalog.append(pr.catalog_id)
        steps.append(
            f"3. RCCB {pr.catalog_id}: In = {pr.in_a:g} A, IΔn = {pr.idn_ma} mA, loại "
            f"{pr.rcd_type}, {pr.poles} cực → {_ok(selection.ok)}."
        )
    else:
        steps.append(f"3. RCBO từng mạch (kiểm tra IΔn/loại từng mạch) → {_ok(selection.ok)}.")
    return steps, [RCD_SIMULTANEITY], catalog


def _explain_panel(
    ws: SizingWorkspace, payload: SizingPayload, selection: PanelSelection
) -> tuple[list[str], list[str]]:
    main = selection.main_protection
    ratio, spare = _value(ws, SELECTIVITY_RATIO), _value(ws, MODULE_SPARE)
    by_owner = {line.owner_id: line for line in payload.lines}
    downstream = [
        by_owner[c.circuit_id].protection.in_a
        for c in ws.panels.circuits
        if c.panel_id == selection.panel_id and c.circuit_id in by_owner
    ] + [
        by_owner[f.feeder_id].protection.in_a
        for f in ws.panels.feeders
        if f.upstream_panel_id == selection.panel_id and f.feeder_id in by_owner
    ]
    largest = max(downstream, default=0.0)
    steps = [
        f"1. CB tổng {main.catalog_id} ({main.kind.upper()} {main.poles} cực): In = {main.in_a:g} A"
        + (
            f"; chọn lọc: In ≥ {SELECTIVITY_RATIO} × In lớn nhất phía dưới = {ratio:g} × "
            f"{largest:g} = {ratio * largest:g} A"
            if ratio is not None
            else ""
        )
        + ".",
        f"2. Ik max thanh cái = {selection.busbar_ik_max_ka:.3f} kA; Icn/Icu CB tổng = "
        f"{main.breaking_capacity_ka} kA.",
    ]
    if spare is not None:
        required = math.ceil(selection.modules_used * (1 + spare / 100) - 1e-9)
        steps.append(
            f"3. Mô đun: dùng {selection.modules_used:g}; cần ceil({selection.modules_used:g} × "
            f"(1 + {spare:g}/100)) = {required}; tủ {selection.cabinet_catalog_id} có "
            f"{selection.modules_available} → dự phòng {selection.spare_pct:g} %."
        )
    d = selection.cabinet_dimensions_m
    steps.append(f"4. Kích thước tủ thật: {d.width_m:.3f} × {d.height_m:.3f} × {d.depth_m:.3f} m.")
    if selection.meta.locked_fields:
        steps.append(f"Trường kỹ sư đã khóa: {', '.join(selection.meta.locked_fields)}.")
    return steps, [SELECTIVITY_RATIO, MODULE_SPARE]


def _explain_containment(
    ws: SizingWorkspace, payload: SizingPayload, sizing: ContainmentSizing
) -> tuple[list[str], list[str]]:
    lines = [line for line in payload.lines if line.sizing_id in set(sizing.cable_sizing_ids)]
    fill_code = FILL_CONDUIT if sizing.kind == "conduit" else FILL_TRAY
    parts = " + ".join(
        f"{cable_area_mm2(line):.1f} ({line.owner_id})"
        for line in sorted(lines, key=lambda x: x.owner_id)
    )
    steps = [
        f"1. Cáp trong {sizing.kind} {sizing.containment_id}: {len(lines)} tuyến; diện tích "
        f"π·D²/4 × số sợi: {parts or '—'} mm² (tính tại đoạn nhiều cáp nhất).",
        f"2. Cỡ {sizing.size_label} ({sizing.catalog_id}): lấp đầy {sizing.fill_pct:.2f} % ≤ "
        f"{fill_code} = {sizing.fill_limit_pct:g} % → {_ok(sizing.fill_pct <= sizing.fill_limit_pct + 1e-6)}.",
    ]
    codes = [fill_code]
    if sizing.kind == "conduit":
        codes.append(DIAMETER_RATIO)
        ratio = _value(ws, DIAMETER_RATIO)
        d_max = max((line.cable.outer_diameter_mm for line in lines), default=0.0)
        if ratio is not None:
            steps.append(
                f"3. Đường kính trong ≥ {DIAMETER_RATIO} × D_max = {ratio:g} × {d_max:g} = "
                f"{ratio * d_max:.1f} mm."
            )
    if sizing.meta.locked_fields:
        steps.append(f"Trường kỹ sư đã khóa: {', '.join(sizing.meta.locked_fields)}.")
    return steps, codes


def explain_entity(
    ws: SizingWorkspace, payload: SizingPayload, entity_type: str, entity_id: str
) -> ExplainEntityOutput:
    """``entity_type`` ∈ line (sizing_id hoặc owner_id), rcd_group, panel, containment."""
    catalog: list[str]
    if entity_type == "line":
        line = next((x for x in payload.lines if entity_id in (x.sizing_id, x.owner_id)), None)
        if line is None:
            raise ValueError(f"Không có tuyến {entity_id} trong draft sizing")
        steps, codes = _explain_line(ws, payload, line)
        entity = line.model_dump(mode="json")
        catalog = [line.cable.catalog_id, line.protection.catalog_id]
    elif entity_type == "rcd_group":
        rcd = next((x for x in payload.rcd_selections if x.rcd_group_id == entity_id), None)
        if rcd is None:
            raise ValueError(f"Không có nhóm RCD {entity_id} trong draft sizing")
        steps, codes, catalog = _explain_rcd(ws, rcd)
        entity = rcd.model_dump(mode="json")
    elif entity_type == "panel":
        panel = next((x for x in payload.panel_selections if x.panel_id == entity_id), None)
        if panel is None:
            raise ValueError(f"Không có tủ {entity_id} trong draft sizing")
        steps, codes = _explain_panel(ws, payload, panel)
        entity = panel.model_dump(mode="json")
        catalog = [panel.main_protection.catalog_id, panel.cabinet_catalog_id]
    elif entity_type == "containment":
        run = next((x for x in payload.containment_sizings if x.containment_id == entity_id), None)
        if run is None:
            raise ValueError(f"Không có ống/máng {entity_id} trong draft sizing")
        steps, codes = _explain_containment(ws, payload, run)
        entity = run.model_dump(mode="json")
        catalog = [run.catalog_id]
    else:
        raise ValueError("entity_type hợp lệ: line, rcd_group, panel, containment")
    return ExplainEntityOutput(
        entity=entity,
        calculation_steps=steps,
        parameters_used=_params(ws, codes),
        catalog_items_used=sorted(set(catalog)),
    )
