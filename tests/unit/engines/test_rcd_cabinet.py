"""F026 — bước 3.7 ``select_rcd_and_cabinets()`` (engines/sizing/cabinet.py, §13.5)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode, Severity
from contracts.panels import RcdGroup
from contracts.sizing import SizingWorkspace
from engines.circuits.common import PlaybookBlocked
from engines.sizing.cabinet import select_rcd_and_cabinets
from engines.sizing.runner import run_sizing, run_sizing_loop
from tests.unit.engines import sizing_fixture as fx
from tools.phase3.sizing_tools import SizingTools


def _ws_c3(ib: float, c1_rcd: str | None = None, c3_rcd: str | None = None) -> SizingWorkspace:
    return fx.workspace(
        circuits=[
            fx.circuit("C1", fx.LIGHTING, "lighting", 5.0, c1_rcd),
            fx.circuit("C2", fx.SOCKET, "socket", 14.0, "G1"),
            fx.circuit("C3", fx.SOCKET, "socket", ib, c3_rcd),
        ]
    )


def _with_shared_group(ws: SizingWorkspace, required_type: str = "A") -> SizingWorkspace:
    group = RcdGroup(
        rcd_group_id="G2",
        panel_id="P1",
        name="RCD2",
        circuit_ids=["C1", "C3"],
        implementation="shared_rccb",
        required_idn_ma=30,
        required_type=required_type,  # type: ignore[arg-type]
        reason="test",
        rule_ids=[],
        meta=fx.meta(),
    )
    panels = ws.panels.model_copy(update={"rcd_groups": [*ws.panels.rcd_groups, group]})
    return ws.model_copy(update={"panels": panels})


def _codes(issues, entity: str) -> list[str]:  # type: ignore[no-untyped-def]
    return [i.code for i in issues if i.entity_id == entity]


def test_cabinet_keeps_module_spare() -> None:
    result = run_sizing(fx.workspace())
    (sel,) = result.panel_selections
    # CB tổng 1 + C1 1 + C2 (RCBO) 2 + C3 1 = 5 module; dự phòng 20 % → cần 6.
    assert sel.modules_used == 5
    assert sel.modules_available == 6
    assert sel.cabinet_catalog_id == "TU-1P-6M-SUR-63A"  # tủ 5 module có trong catalog bị loại
    assert sel.spare_pct == pytest.approx(20.0)
    assert sel.main_protection.catalog_id == "MCB-1P-32A"  # In ≥ Ib feeder 32 A, ≥ 1,6 × 20 A
    assert sel.cabinet_dimensions_m.width_m == pytest.approx(0.168)
    assert sel.busbar_ik_max_ka > 0
    assert not {ErrorCode.CABINET_NOT_FOUND, ErrorCode.SELECTIVITY_NOT_MET} & set(
        i.code for i in result.unresolved
    )


def test_no_cabinet_large_enough_gives_cabinet_not_found() -> None:
    small = [i for i in fx.catalog() if i.catalog_id not in {"TU-1P-6M-SUR-63A"}]
    small = [i for i in small if not i.catalog_id.startswith(("TU-1P-8M", "TU-1P-12M"))]
    ws = fx.with_playbook(fx.workspace(), catalog=small)
    result = run_sizing(ws)
    assert result.panel_selections == []
    (issue,) = [i for i in result.unresolved if i.code == ErrorCode.CABINET_NOT_FOUND]
    assert issue.severity == Severity.ERROR and issue.entity_id == "P1"
    assert issue.data["modules_required"] == 6
    tool = SizingTools(ws).sizing_select_rcd_and_cabinets()
    assert tool.status == "partial" and tool.data is not None
    assert ErrorCode.CABINET_NOT_FOUND in _codes(tool.issues, "P1")


def test_cabinet_busbar_must_carry_main_breaker() -> None:
    weak = [i for i in fx.catalog() if i.category != "cabinet"] + [fx.cabinet(12, busbar_a=25)]
    result = run_sizing(fx.with_playbook(fx.workspace(), catalog=weak))
    assert result.panel_selections == []
    assert ErrorCode.CABINET_NOT_FOUND in _codes(result.unresolved, "P1")


def test_shared_rccb_sized_from_upstream_breaker_and_counted_in_modules() -> None:
    ws = _with_shared_group(_ws_c3(18.0, c1_rcd="G2", c3_rcd="G2"))
    result = run_sizing(ws)
    by_group = {s.rcd_group_id: s for s in result.rcd_selections}
    g2 = by_group["G2"]
    assert g2.ok and g2.protection is not None
    # In_RCCB ≥ max(In CB tổng 32 A, (5 + 18) × 0,7, In lớn nhất 20 A) → 40 A.
    assert g2.protection.kind == "rccb" and g2.protection.in_a == 40
    assert g2.protection.idn_ma == 30 and g2.protection.rcd_type == "A"
    assert g2.upstream_in_a == 32 and g2.sum_downstream_in_a == pytest.approx(26)
    # RCBO của G1 được kiểm tra, không thêm RCCB.
    assert by_group["G1"].ok and by_group["G1"].protection is None
    (sel,) = result.panel_selections
    assert sel.modules_used == 7  # thêm RCCB 2 module → cần 9 → tủ 12
    assert sel.modules_available == 12


def test_rccb_with_required_type_missing_is_reported() -> None:
    ws = _with_shared_group(_ws_c3(18.0, c1_rcd="G2", c3_rcd="G2"), required_type="F")
    result = run_sizing(ws)
    g2 = next(s for s in result.rcd_selections if s.rcd_group_id == "G2")
    assert not g2.ok and g2.protection is None
    assert ErrorCode.DISCONNECTION_NOT_ASSURED in _codes(result.unresolved, "G2")


def test_missing_rcd_simultaneity_parameter_blocks() -> None:
    ws = _with_shared_group(_ws_c3(18.0, c1_rcd="G2", c3_rcd="G2"))
    ws = fx.with_playbook(ws, parameters=fx.parameters(HE_SO_DONG_THOI_NHOM_RCD=None))
    with pytest.raises(PlaybookBlocked):
        run_sizing(ws)
    tool = SizingTools(ws).sizing_select_rcd_and_cabinets()
    assert tool.status == "blocked"
    assert [m.entity_id for m in tool.missing_data] == ["HE_SO_DONG_THOI_NHOM_RCD"]


def test_feeder_breaker_raised_for_selectivity() -> None:
    ws = _ws_c3(30.0)  # C3 → MCB 32 A → CB phía trên ≥ 1,6 × 32 = 51,2 A
    tool = SizingTools(ws).sizing_select_rcd_and_cabinets(["P1"])
    assert tool.data is not None
    (f1,) = tool.data.feeder_protection_updates
    assert f1.owner_id == "F1" and f1.protection.in_a == 63
    assert f1.cable.phase_mm2 == 16  # Iz ≥ In mới
    assert f1.overload.ok and f1.voltage_drop.ok and f1.voltage_drop.du_own_pct > 0
    (sel,) = tool.data.panel_selections
    assert sel.main_protection.in_a == 63
    assert ErrorCode.SELECTIVITY_NOT_MET not in {i.code for i in tool.issues}
    final = {line.owner_id: line for line in run_sizing(ws).lines}
    assert final["F1"].protection.in_a == 63 and final["F1"].cable.phase_mm2 == 16


def test_selectivity_not_met_is_warning() -> None:
    result = run_sizing(_ws_c3(40.0))  # cần ≥ 64 A, catalog tối đa 63 A
    sel = {i.entity_id: i for i in result.unresolved if i.code == ErrorCode.SELECTIVITY_NOT_MET}
    assert set(sel) == {"P1", "F1"}
    assert all(i.severity == Severity.WARNING for i in sel.values())
    assert result.panel_selections and result.panel_selections[0].main_protection.in_a == 32
    assert result.feeder_protection_updates == []


def test_locked_feeder_breaker_not_changed() -> None:
    ws = _ws_c3(30.0)
    loop = run_sizing_loop(ws)
    lines = [
        line.model_copy(
            update={"meta": line.meta.model_copy(update={"locked_fields": ["protection"]})}
        )
        if line.owner_id == "F1"
        else line
        for line in loop.lines
    ]
    result = select_rcd_and_cabinets(ws, lines, busbars=loop.busbars)
    assert result.feeder_protection_updates == []
    assert ErrorCode.SELECTIVITY_NOT_MET in _codes(result.issues, "F1")


def test_unknown_panel_id_rejected() -> None:
    ws = fx.workspace()
    with pytest.raises(ValueError):
        select_rcd_and_cabinets(ws, run_sizing_loop(ws).lines, ["P9"])


def test_rerun_is_deterministic() -> None:
    ws = _with_shared_group(_ws_c3(18.0, c1_rcd="G2", c3_rcd="G2"))
    a, b = run_sizing(ws), run_sizing(ws)
    assert a.panel_selections == b.panel_selections
    assert a.rcd_selections == b.rcd_selections
