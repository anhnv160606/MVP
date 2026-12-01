"""F025 — bước 3.6 ngắn mạch (engines/sizing/short_circuit.py, §13.4)."""

from __future__ import annotations

import math

import pytest

from contracts.common import ErrorCode
from contracts.sizing import ShortCircuitResult, SizingWorkspace
from engines.circuits.common import PlaybookBlocked
from engines.sizing.cable import select_cable_protection
from engines.sizing.network import phase_impedance
from engines.sizing.short_circuit import check_short_circuit, source_impedance
from tests.unit.engines import sizing_fixture as fx
from tools.phase3.sizing_tools import SizingTools


def _run(ws: SizingWorkspace):  # type: ignore[no-untyped-def]
    lines, _ = select_cable_protection(ws)
    results, busbars, issues = check_short_circuit(ws, lines)
    by: dict[str, ShortCircuitResult] = {r.owner_id: r for r in results}
    return {line.owner_id: line for line in lines}, by, busbars, issues


def _codes(issues, owner: str) -> list[str]:  # type: ignore[no-untyped-def]
    return [i.code for i in issues if i.entity_id == owner and i.severity == "error"]


def test_busbar_ik_max_matches_hand_calculation() -> None:
    lines, results, busbars, _ = _run(fx.workspace())
    zs = 1.05 * 230 / (2 * 6000)  # nguồn 1 pha Ik 6 kA → |Zs| mỗi pha
    zf = phase_impedance(lines["F1"])
    expected = 1.05 * 230 / abs(2 * complex(0, zs) + 2 * zf)
    assert busbars[0].panel_id == "P1"
    assert busbars[0].ik_max_ka == pytest.approx(expected / 1000, abs=1e-4)
    assert results["C1"].check.ik_max_origin_ka == busbars[0].ik_max_ka
    assert results["F1"].check.ik_max_origin_ka == pytest.approx(6.0, abs=1e-4)  # điểm đấu nối
    assert all(r.check.breaking_ok for r in results.values())


def test_tn_disconnection_with_curve_and_suggested_actions() -> None:
    _lines, results, _, issues = _run(fx.workspace())
    c1 = results["C1"].check  # MCB B6: Ia = 5 × 6 = 30 A
    assert c1.disconnection_ok and c1.ik_min_end_ka * 1000 > 30
    assert results["C1"].suggested_action == "none"

    ws = fx.with_route_length(fx.workspace(), "R-C3", 200.0)
    _lines, results, _, issues = _run(ws)
    c3 = results["C3"]  # MCB C20: Ia = 200 A
    assert not c3.check.disconnection_ok and c3.check.ik_min_end_ka * 1000 < 200
    assert c3.suggested_action == "increase_section"
    assert ErrorCode.DISCONNECTION_NOT_ASSURED in _codes(issues, "C3")

    capped = fx.with_playbook(ws, parameters=fx.parameters(TIET_DIEN_TOI_DA_MACH_NHANH_MM2=2.5))
    _lines, results, _, _ = _run(capped)
    assert results["C3"].suggested_action == "add_rcd"
    rules = [
        r.model_copy(update={"allowed_curves": ["B", "C"]}) if r.circuit_group == fx.SOCKET else r
        for r in capped.playbook.circuit_rules
    ]
    _lines, results, _, _ = _run(fx.with_playbook(capped, circuit_rules=rules))
    assert results["C3"].suggested_action == "change_curve"


def test_tt_requires_rcd_and_touch_voltage() -> None:
    ws = fx.with_supply(fx.workspace(), earthing_system="TT", earth_resistance_ohm=100.0)
    _lines, results, _, issues = _run(ws)
    assert results["C2"].check.disconnection_ok  # RCBO 30 mA: 100 × 0,03 = 3 V ≤ 50 V
    for owner in ("C1", "C3", "F1"):  # không có RCD
        assert not results[owner].check.disconnection_ok
        assert results[owner].suggested_action == "add_rcd"
        assert ErrorCode.DISCONNECTION_NOT_ASSURED in _codes(issues, owner)

    ws = fx.with_supply(fx.workspace(), earthing_system="TT", earth_resistance_ohm=2000.0)
    _lines, results, _, issues = _run(ws)
    assert not results["C2"].check.disconnection_ok  # 2000 × 0,03 = 60 V > 50 V
    issue = next(i for i in issues if i.entity_id == "C2" and i.code == "DISCONNECTION_NOT_ASSURED")
    assert issue.data["touch_voltage_v"] == pytest.approx(60.0)


def test_tt_shared_rccb_group_and_ra_parameter_fallback() -> None:
    ws = fx.with_supply(fx.workspace(), earthing_system="TT")
    lines, _ = select_cable_protection(ws)
    with pytest.raises(PlaybookBlocked):  # thiếu RA ở nguồn và tham số
        check_short_circuit(ws, lines)
    ws = fx.with_playbook(ws, parameters=fx.parameters(DIEN_TRO_NOI_DAT_RA_OHM=30.0))
    group = ws.panels.rcd_groups[0].model_copy(
        update={"circuit_ids": ["C3"], "implementation": "shared_rccb", "rcd_group_id": "G2"}
    )
    circuits = [
        c.model_copy(update={"rcd_group_id": "G2"}) if c.circuit_id == "C3" else c
        for c in ws.panels.circuits
    ]
    panels = ws.panels.model_copy(
        update={"rcd_groups": [*ws.panels.rcd_groups, group], "circuits": circuits}
    )
    _lines, results, _, _ = _run(ws.model_copy(update={"panels": panels}))
    assert results["C3"].check.disconnection_ok  # RCCB chung 30 mA: 30 × 0,03 = 0,9 V


def test_breaking_capacity_insufficient() -> None:
    ws = fx.with_supply(fx.workspace(), ik3_ka=10.0)
    _lines, results, busbars, issues = _run(ws)
    assert busbars[0].ik_max_ka > 6
    assert not results["C1"].check.breaking_ok
    assert results["C1"].suggested_action == "increase_breaking_capacity"
    assert ErrorCode.BREAKING_CAPACITY_INSUFFICIENT in _codes(issues, "C1")


def test_thermal_withstand_uses_catalog_i2t() -> None:
    _lines, results, _, issues = _run(fx.workspace())
    assert results["C1"].check.thermal_ok is None  # thiếu I²t → cảnh báo
    warning = next(i for i in issues if i.entity_id == "C1" and i.severity == "warning")
    assert warning.code == ErrorCode.PLAYBOOK_MISSING_DATA
    # k²S² của 1,5 mm² Cu/PVC = (115 × 1,5)² ≈ 29 756 A²s
    catalog = fx.with_device_specs(fx.catalog(), "MCB-1P-6A", i2t_a2s=50000)
    _lines, results, _, issues = _run(fx.with_playbook(fx.workspace(), catalog=catalog))
    assert results["C1"].check.thermal_ok is False
    assert results["C1"].suggested_action == "increase_section"
    assert ErrorCode.THERMAL_WITHSTAND_FAILED in _codes(issues, "C1")
    catalog = fx.with_device_specs(fx.catalog(), "MCB-1P-6A", i2t_a2s=10000)
    _lines, results, _, _ = _run(fx.with_playbook(fx.workspace(), catalog=catalog))
    assert results["C1"].check.thermal_ok is True


def test_device_without_curve_reports_missing_data() -> None:
    _lines, results, _, issues = _run(fx.workspace())
    # MCB feeder: catalog không ghi đường cong, không có CircuitRule → không xác định Ia.
    assert not results["F1"].check.disconnection_ok
    assert ErrorCode.PLAYBOOK_MISSING_DATA in _codes(issues, "F1")


def test_source_impedance_variants() -> None:
    three = fx.supply(phases=3, un_v=400.0, ik3_ka=10.0)
    src = source_impedance(three, 1.05)
    assert abs(src.z_max) == pytest.approx(1.05 * 400 / (math.sqrt(3) * 10000))
    assert src.z_max.real == 0 and src.z_min.imag == 0  # |Zs| → thuần kháng / thuần trở
    rx = source_impedance(fx.supply(ik3_ka=None, r_source_mohm=10.0, x_source_mohm=20.0), 1.05)
    assert rx.z_max == rx.z_min == complex(0.01, 0.02)
    tr = source_impedance(
        fx.supply(phases=3, un_v=400.0, ik3_ka=None, transformer_kva=250.0, uk_pct=4.0), 1.05
    )
    assert abs(tr.z_max) == pytest.approx(0.04 * 400**2 / 250000)


def test_missing_supply_short_circuit_data_blocks_tool() -> None:
    ws = fx.with_supply(fx.workspace(), ik3_ka=None)
    result = SizingTools(ws).sizing_check_short_circuit()
    assert result.status == "blocked"
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert result.issues[0].entity_id == "SP1"
    ok = SizingTools(fx.workspace()).sizing_check_short_circuit(owner_ids=["C2"])
    assert ok.data is not None
    assert [r.owner_id for r in ok.data.results] == ["C2"]
    assert [b.panel_id for b in ok.data.busbars] == ["P1"]
