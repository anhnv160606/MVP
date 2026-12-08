"""F025 — bước 3.5 sụt áp cộng dồn (engines/sizing/voltage_drop.py, §13.3)."""

from __future__ import annotations

import math

import pytest

from contracts.common import ErrorCode
from contracts.panels import Feeder, Panel
from contracts.playbook import TerminalClass
from contracts.routing import ContainmentRun, Route
from contracts.sizing import SizingWorkspace
from engines.circuits.common import PlaybookBlocked
from engines.sizing.cable import select_cable_protection
from engines.sizing.voltage_drop import check_voltage_drop
from tests.unit.engines import sizing_fixture as fx
from tools.phase3.sizing_tools import SizingTools


def _check(ws: SizingWorkspace):  # type: ignore[no-untyped-def]
    lines, issues = select_cable_protection(ws)
    assert not [i for i in issues if i.severity == "error"]
    results, vd_issues = check_voltage_drop(ws, lines)
    return {line.owner_id: line for line in lines}, {r.owner_id: r for r in results}, vd_issues


def test_formula_matches_hand_calculation() -> None:
    lines, results, issues = _check(fx.workspace())
    c1 = lines["C1"]
    r_per_m = c1.cable.r20_ohm_per_km / 1000 * 0.0225 / 0.0178
    x_per_m = 0.00008
    cos, sin = 0.9, math.sqrt(1 - 0.81)
    du_v = 2 * (r_per_m * c1.length_m * cos + x_per_m * c1.length_m * sin) * 5.0
    assert results["C1"].check.du_own_pct == pytest.approx(100 * du_v / 230, abs=1e-4)
    assert results["C1"].check.du_own_pct == pytest.approx(0.5804, abs=1e-4)
    assert issues == []


def test_cumulative_from_source() -> None:
    _lines, results, _ = _check(fx.workspace())
    feeder = results["F1"].check
    assert feeder.du_upstream_pct == 0.0
    for cid in ("C1", "C2", "C3"):
        check = results[cid].check
        assert check.du_upstream_pct == pytest.approx(feeder.du_own_pct)
        assert check.du_total_pct == pytest.approx(check.du_own_pct + feeder.du_own_pct, abs=1e-4)


def _two_level(ws: SizingWorkspace) -> SizingWorkspace:
    """Thêm tủ P2 cấp từ P1 qua feeder F2; C3 chuyển sang P2."""
    p2 = ws.panels.panels[0].model_copy(update={"panel_id": "P2", "role": "sub", "name": "TĐ-2"})
    f2 = ws.panels.feeders[0].model_copy(
        update={"feeder_id": "F2", "upstream_panel_id": "P1", "downstream_panel_id": "P2"}
    )
    circuits = [
        c.model_copy(update={"panel_id": "P2"}) if c.circuit_id == "C3" else c
        for c in ws.panels.circuits
    ]
    panels = ws.panels.model_copy(
        update={
            "panels": [*ws.panels.panels, Panel.model_validate(p2.model_dump())],
            "feeders": [*ws.panels.feeders, Feeder.model_validate(f2.model_dump())],
            "circuits": circuits,
        }
    )
    seg = fx.seg("F2-s", fx.p(0, 2, 0), fx.p(0, 2, 3), "shaft", "TR2")
    route: Route = fx.route("R-F2", "feeder", "F2", [seg])
    tr2: ContainmentRun = fx.containment("TR2", "trunking", "in_shaft", ["R-F2"])
    routing = ws.routing.model_copy(
        update={
            "routes": [*ws.routing.routes, route],
            "containments": [*ws.routing.containments, tr2],
        }
    )
    return ws.model_copy(update={"panels": panels, "routing": routing})


def test_cumulative_through_feeder_chain() -> None:
    _lines, results, _ = _check(_two_level(fx.workspace()))
    f1, f2, c3 = results["F1"].check, results["F2"].check, results["C3"].check
    assert f2.du_upstream_pct == pytest.approx(f1.du_own_pct)
    assert c3.du_upstream_pct == pytest.approx(f1.du_own_pct + f2.du_own_pct, abs=1e-4)
    assert results["C1"].check.du_upstream_pct == pytest.approx(f1.du_own_pct)


def test_limits_lighting_other_and_terminal_class_priority() -> None:
    _lines, results, _ = _check(fx.workspace())
    assert results["C1"].check.limit_pct == 3  # SUT_AP_MAX_CHIEU_SANG_PCT
    assert results["C3"].check.limit_pct == 5  # SUT_AP_MAX_KHAC_PCT
    assert results["F1"].check.limit_pct == 3  # nhỏ nhất của các mạch phía sau
    terminal = TerminalClass(
        terminal_class_id="DC-OC",
        name="Ổ cắm",
        load_class_id="PT",
        supply_type="1P",
        circuit_group=fx.SOCKET,
        connection_point="o_cam",
        applicable_spaces=None,
        voltage_drop_limit_pct=4.0,
        verification_status=fx.CXM,
    )
    ws = fx.with_playbook(fx.workspace(), terminal_classes=[terminal])
    _lines, results, _ = _check(ws)
    assert results["C3"].check.limit_pct == 4.0


def test_failing_line_suggests_smallest_passing_section() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-C3", 60.0)
    _lines, results, issues = _check(ws)
    c3 = results["C3"]
    assert not c3.check.ok and c3.check.du_total_pct > 5
    assert c3.suggested_phase_mm2 == 6.0  # 4 mm² vẫn > 5 %
    issue = next(i for i in issues if i.entity_id == "C3")
    assert issue.code == ErrorCode.VOLTAGE_DROP_EXCEEDED
    assert issue.data["suggested_phase_mm2"] == 6.0


def test_beyond_max_section_is_unresolvable() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-C3", 200.0)
    _lines, results, issues = _check(ws)
    assert results["C3"].suggested_phase_mm2 is None
    issue = next(i for i in issues if i.entity_id == "C3")
    assert issue.code == ErrorCode.VOLTAGE_DROP_UNRESOLVABLE
    assert issue.data["max_phase_mm2"] == 10
    # Tiết diện tối đa lấy từ playbook: 60 m cần 6 mm² nhưng giới hạn 4 mm² → không giải được.
    ws = fx.with_playbook(
        fx.with_route_length(fx.workspace(), "R-C3", 60.0),
        parameters=fx.parameters(TIET_DIEN_TOI_DA_MACH_NHANH_MM2=4),
    )
    _lines, results, issues = _check(ws)
    assert results["C3"].suggested_phase_mm2 is None
    assert [i.code for i in issues if i.entity_id == "C3"] == [ErrorCode.VOLTAGE_DROP_UNRESOLVABLE]


def test_locked_cable_reports_error_without_suggestion_issue() -> None:
    ws = fx.with_route_length(fx.workspace(), "R-C3", 60.0)
    lines, _ = select_cable_protection(ws)
    lines = [
        line.model_copy(
            update={"meta": line.meta.model_copy(update={"locked_fields": ["cable.phase_mm2"]})}
        )
        if line.owner_id == "C3"
        else line
        for line in lines
    ]
    _results, issues = check_voltage_drop(ws, lines)
    issue = next(i for i in issues if i.entity_id == "C3")
    assert issue.code == ErrorCode.VOLTAGE_DROP_EXCEEDED
    assert issue.data["locked_fields"] == ["cable.phase_mm2"]


def test_missing_parameter_blocks() -> None:
    ws = fx.with_playbook(fx.workspace(), parameters=fx.parameters(SUT_AP_MAX_KHAC_PCT=None))
    lines, _ = select_cable_protection(ws)
    with pytest.raises(PlaybookBlocked):
        check_voltage_drop(ws, lines)
    result = SizingTools(ws).sizing_check_voltage_drop()
    assert result.status == "blocked"
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert result.issues[0].entity_id == "SUT_AP_MAX_KHAC_PCT"


def test_missing_power_factor_reports_playbook_missing_data() -> None:
    ws = fx.workspace()
    feeders = [f.model_copy(update={"power_factor": None}) for f in ws.panels.feeders]
    ws = ws.model_copy(update={"panels": ws.panels.model_copy(update={"feeders": feeders})})
    lines, _ = select_cable_protection(ws)
    results, issues = check_voltage_drop(ws, lines)
    assert "F1" not in {r.owner_id for r in results}
    codes = {(i.code, i.entity_id) for i in issues}
    assert (ErrorCode.PLAYBOOK_MISSING_DATA, "F1") in codes
    assert (ErrorCode.NO_ROUTE, "F1") in codes  # cảnh báo: cộng dồn phía sau thiếu F1


def test_tool_filters_owner_ids() -> None:
    result = SizingTools(fx.workspace()).sizing_check_voltage_drop(owner_ids=["C1"])
    assert result.status == "ok"
    assert result.data is not None
    assert [r.owner_id for r in result.data.results] == ["C1"]
    assert result.data.results[0].check.du_upstream_pct > 0
