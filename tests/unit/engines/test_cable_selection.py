"""F024 — bước 3.4 ``select_cable_protection`` (engines/sizing/cable.py, protection.py)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode, Severity
from engines.sizing.cable import pe_section_mm2, select_cable_protection
from tests.unit.engines import sizing_fixture as fx
from tools.phase3.sizing_tools import SizingTools


def lines_of(ws, **kwargs):
    lines, issues = select_cable_protection(ws, **kwargs)
    return {line.owner_id: line for line in lines}, issues


def test_ib_le_in_le_iz_on_sample():
    lines, issues = lines_of(fx.workspace())
    assert issues == []
    assert set(lines) == {"F1", "C1", "C2", "C3"}
    for line in lines.values():
        o = line.overload
        assert o.ok
        assert o.ib_a <= o.in_a <= o.iz_a
        assert o.i2_a <= 1.45 * o.iz_a + 1e-9
        assert o.iz_a == pytest.approx(o.iz_a)
        assert line.voltage_drop.ok is False and line.short_circuit.loop_impedance_ohm == 0


def test_expected_selection_values():
    lines, _ = lines_of(fx.workspace())
    c3 = lines["C3"]  # Ib 18, min_in 16 → In 20; E k=0,94×0,88 → Iz_yc 24,2 → 2,5 mm² (30 A)
    assert (c3.protection.kind, c3.protection.in_a, c3.protection.curve) == ("mcb", 20, "C")
    assert c3.cable.phase_mm2 == 2.5
    assert c3.overload.iz_a == pytest.approx(30 * 0.94 * 0.88)
    f1 = lines["F1"]  # Ib 32 → In 32; B2 35 °C 0,94 → Iz_yc 34,0 → 6 mm² (38 A)
    assert (f1.protection.in_a, f1.cable.phase_mm2) == (32, 6)
    assert f1.installation.governing_segment_id == "F1-s"


def test_rule_minimum_section_and_curve():
    lines, _ = lines_of(fx.workspace())
    c1 = lines["C1"]  # chiếu sáng Ib 5 → 6 A đường cong B, 1,5 mm² đủ
    assert (c1.protection.in_a, c1.protection.curve, c1.cable.phase_mm2) == (6, "B", 1.5)
    c2 = lines["C2"]  # Iz chỉ cần 1,5 mm² nhưng min_phase ổ cắm 2,5
    assert c2.cable.phase_mm2 == 2.5


def test_per_circuit_rcbo_group_gets_rcbo():
    lines, _ = lines_of(fx.workspace())
    prot = lines["C2"].protection
    assert (prot.kind, prot.poles, prot.in_a, prot.idn_ma, prot.rcd_type) == (
        "rcbo",
        2,
        16,
        30,
        "A",
    )


def test_neutral_and_pe():
    lines, _ = lines_of(fx.workspace())
    cable = lines["F1"].cable
    assert cable.neutral_mm2 == cable.phase_mm2 == cable.pe_mm2 == 6
    assert cable.x_ohm_per_km == pytest.approx(0.08)  # từ LAMBDA_MAC_DINH_OHM_M
    assert (pe_section_mm2(10), pe_section_mm2(25), pe_section_mm2(50)) == (10, 16, 25)


def test_override_upsizes_section():
    lines, _ = lines_of(fx.workspace(), owner_ids=["C3"], min_phase_mm2_override={"C3": 6})
    assert set(lines) == {"C3"}
    assert lines["C3"].cable.phase_mm2 == 6
    assert lines["C3"].overload.ok


def test_deterministic_ids_and_meta():
    a, _ = select_cable_protection(fx.workspace())
    b, _ = select_cable_protection(fx.workspace())
    assert a == b
    assert len({line.sizing_id for line in a}) == 4
    assert [line.owner_id for line in a] == ["F1", "C1", "C2", "C3"]


def test_missing_iz_rows_reports_playbook_missing_data():
    rows = [r for r in fx.ampacity() if r["ma_phuong_phap"] != "E"]
    lines, issues = lines_of(fx.workspace(snapshot_overrides={"ampacity": rows}))
    assert set(lines) == {"F1"}
    assert {i.code for i in issues} == {ErrorCode.PLAYBOOK_MISSING_DATA}
    assert {i.entity_id for i in issues} == {"C1", "C2", "C3"}
    assert issues[0].data["table"] == "kha_nang_mang_dong_cap"


def test_empty_iz_table_blocks_tool():
    ws = fx.workspace(snapshot_overrides={"ampacity": []})
    result = SizingTools(ws).sizing_select_cable_protection()
    assert result.status == "blocked"
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert result.missing_data[0].entity_id == "kha_nang_mang_dong_cap"


def test_cable_catalog_without_specs_reports_missing():
    items = [i for i in fx.catalog() if i.category != "cable"]
    items += [
        fx.cable(s).model_copy(update={"specs": {**fx.cable(s).specs, "r20_ohm_km": None}})
        for s in (1.5, 2.5, 4, 6, 10, 16)
    ]
    lines, issues = lines_of(fx.workspace(snapshot_overrides={"catalog": items}))
    assert lines == {}
    assert all(i.code == ErrorCode.PLAYBOOK_MISSING_DATA for i in issues)
    assert issues[0].data["table"] == "danh_muc_day_cap"


def test_no_section_large_enough_reports_overload_failure():
    # Ib 60 → In 63; Iz_yc = 63 / 0,94 = 67 A → B2 16 mm² (69 A) vẫn đạt
    lines, _ = lines_of(fx.workspace(feeder_ib=60), owner_ids=["F1"])
    assert lines["F1"].cable.phase_mm2 == 16
    # bảng B2 chỉ tới 10 mm² (52 A) → không tiết diện nào đạt
    rows = [
        r for r in fx.ampacity() if not (r["ma_phuong_phap"] == "B2" and r["tiet_dien_mm2"] > 10)
    ]
    ws = fx.workspace(feeder_ib=60, snapshot_overrides={"ampacity": rows})
    lines, issues = lines_of(ws, owner_ids=["F1"])
    assert lines == {}
    assert issues[0].code == ErrorCode.OVERLOAD_COORDINATION_FAILED
    assert issues[0].data["iz_required_a"] == pytest.approx(63 / 0.94, abs=1e-3)
    # Ib vượt mọi CB trong catalog
    lines, issues = lines_of(fx.workspace(feeder_ib=70), owner_ids=["F1"])
    assert lines == {}
    assert issues[0].code == ErrorCode.OVERLOAD_COORDINATION_FAILED
    assert issues[0].data["required_in_a"] == 70


def test_missing_ib_and_rule():
    circuits = [
        fx.circuit("C1", fx.LIGHTING, "lighting", None),
        fx.circuit("C3", "Lạ", "socket", 10),
    ]
    lines, issues = lines_of(fx.workspace(circuits=circuits))
    assert set(lines) == {"F1"}
    codes = {i.entity_id: i.code for i in issues}
    assert codes == {
        "C1": ErrorCode.OVERLOAD_COORDINATION_FAILED,
        "C3": ErrorCode.PLAYBOOK_MISSING_DATA,
    }


def test_unrouted_owner_is_warning():
    circuits = [*fx.panels().circuits, fx.circuit("C9", fx.SOCKET, "socket", 10)]
    lines, issues = lines_of(fx.workspace(circuits=circuits))
    assert "C9" not in lines
    issue = next(i for i in issues if i.entity_id == "C9")
    assert (issue.code, issue.severity) == (ErrorCode.NO_ROUTE, Severity.WARNING)


def test_tool_select_cable_protection():
    result = SizingTools(fx.workspace()).sizing_select_cable_protection(owner_ids=["C1"])
    assert result.status == "ok"
    assert [line.owner_id for line in result.data.lines] == ["C1"]
