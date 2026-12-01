"""F027 — SLD hoàn chỉnh ``render_final_sld`` (sld/renderer.py, §15.2): CB, cáp, ΔU%, Ik, vỏ tủ."""

from __future__ import annotations

from sld.renderer import FINAL_NOTE, render_final_sld, render_preliminary_sld
from tests.unit.engines.test_sizing_validation import payload_of, valid_ws


def test_final_sld_shows_devices_cables_voltage_drop_and_fault_levels():
    ws = valid_ws()
    sizing = payload_of(ws)
    pages = render_final_sld(ws.panels, sizing)
    assert [p.page_id for p in pages] == ["tree", "P1"]
    svg = pages[1].svg
    assert "SLD hoàn chỉnh — TĐ-T1" in svg and FINAL_NOTE in svg
    c3 = next(line for line in sizing.lines if line.owner_id == "C3")
    assert f"MCB C{c3.protection.in_a:g} 1P" in svg  # thiết bị: loại, đường cong, In, số cực
    assert f"Cu/PVC {c3.cable.phase_mm2:g}" in svg  # cáp
    assert f"{c3.voltage_drop.du_total_pct:.2f}" in svg  # ΔU% cộng dồn
    assert f"{c3.short_circuit.ik_max_origin_ka:.2f}" in svg  # Ik max
    for label in ("ΔU cộng dồn (%)", "Ik max (kA)", "Ik min (kA)", "Icn (kA)", "PP lắp"):
        assert label in svg
    panel = sizing.panel_selections[0]
    assert f"Vỏ tủ {panel.cabinet_catalog_id}" in svg
    assert f"Ik max {panel.busbar_ik_max_ka:.2f} kA" in svg  # thanh cái
    feeder = next(line for line in sizing.lines if line.owner_id == "F1")
    assert f"ΔU {feeder.voltage_drop.du_total_pct:.2f} %" in pages[0].svg  # cây tủ: feeder


def test_final_sld_is_deterministic_and_preliminary_unchanged():
    ws = valid_ws()
    sizing = payload_of(ws)
    shuffled = sizing.model_copy(update={"lines": list(reversed(sizing.lines))})
    assert [p.svg for p in render_final_sld(ws.panels, sizing)] == [
        p.svg for p in render_final_sld(ws.panels, shuffled)
    ]
    prelim = render_preliminary_sld(ws.panels)
    assert "SLD sơ bộ" in prelim[1].svg and "Ik max" not in prelim[1].svg


def test_line_without_sizing_prints_dash():
    ws = valid_ws()
    sizing = payload_of(ws)
    partial = sizing.model_copy(update={"lines": [x for x in sizing.lines if x.owner_id != "C3"]})
    svg = render_final_sld(ws.panels, partial)[1].svg
    assert svg.count(">—<") >= 8  # 8 hàng sizing của C3 (CB … Ik min) là "—"
