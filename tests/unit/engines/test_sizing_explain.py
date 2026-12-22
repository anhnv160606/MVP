"""F027 — ``explain_entity`` (engines/sizing/explain.py): các bước tính đã thế số."""

from __future__ import annotations

import pytest

from engines.sizing.explain import explain_entity
from tests.unit.engines.test_sizing_validation import payload_of, valid_ws


def test_line_explanation_substitutes_numbers_and_lists_sources():
    ws = valid_ws()
    payload = payload_of(ws)
    c1 = next(line for line in payload.lines if line.owner_id == "C1")
    out = explain_entity(ws, payload, "line", "C1")
    text = "\n".join(out.calculation_steps)
    assert f"Ib = {c1.ib_a:.2f} A" in text
    assert f"In = {c1.protection.in_a:g} A" in text
    assert f"{c1.voltage_drop.du_own_pct:.3f} %" in text  # ΔU% đã thế số
    assert "ΔU% = 100 × b × (R·L·cosφ + X·L·sinφ) × Ib / U0 = 100 × 2 ×" in text
    assert "HE_SO_CAT_TUC_THOI_B" in text  # mạch chiếu sáng đường cong B
    codes = {p.code for p in out.parameters_used}
    assert {"RHO_CU_LAM_VIEC_OHM_MM2_M", "RHO_CU_20_OHM_MM2_M", "HE_SO_CAT_TUC_THOI_B"} <= codes
    assert out.catalog_items_used == sorted({c1.cable.catalog_id, c1.protection.catalog_id})
    # tra được theo sizing_id
    by_id = explain_entity(ws, payload, "line", c1.sizing_id)
    assert by_id.calculation_steps == out.calculation_steps


def test_panel_rcd_and_containment_explanations():
    ws = valid_ws()
    payload = payload_of(ws)
    panel = explain_entity(ws, payload, "panel", "P1")
    text = "\n".join(panel.calculation_steps)
    assert "ceil(5 × (1 + 20/100)) = 6" in text and "TI_LE_CHON_LOC × In" in text
    assert {p.code for p in panel.parameters_used} == {"TI_LE_CHON_LOC", "DU_PHONG_MO_DUN_PCT"}
    rcd = explain_entity(ws, payload, "rcd_group", "G1")
    assert any("RCBO từng mạch" in s for s in rcd.calculation_steps)
    tray = explain_entity(ws, payload, "containment", "K1")
    assert any("HE_SO_LAP_DAY_ONG_PCT" in s for s in tray.calculation_steps)
    assert tray.catalog_items_used == [tray.entity["catalog_id"]]


def test_unknown_entity_is_rejected():
    ws = valid_ws()
    payload = payload_of(ws)
    with pytest.raises(ValueError):
        explain_entity(ws, payload, "line", "khong-co")
    with pytest.raises(ValueError):
        explain_entity(ws, payload, "feeder", "F1")


def test_tt_explanation_points_to_rcd_not_cable_or_cb():
    """V17: hệ TT không có RCD → giải thích phải chỉ ra RCD, không so Ia với In."""
    from tests.unit.engines.sizing_fixture import with_supply

    ws = with_supply(valid_ws(), earthing_system="TT", earth_resistance_ohm=30.0)
    payload = payload_of(ws)
    no_rcd = next(line for line in payload.lines if not line.protection.idn_ma)
    text = "\n".join(explain_entity(ws, payload, "line", no_rcd.owner_id).calculation_steps)
    assert "hệ TT" in text and "mạch không có RCD" in text
    assert "đưa mạch vào một nhóm RCD" in text
    assert "Ia" not in text.split("9.")[-1]


def test_tt_explanation_with_rcd_substitutes_touch_voltage():
    from tests.unit.engines.sizing_fixture import with_supply

    ws = with_supply(valid_ws(), earthing_system="TT", earth_resistance_ohm=30.0)
    payload = payload_of(ws)
    with_rcd = next(line for line in payload.lines if line.protection.idn_ma)
    text = "\n".join(explain_entity(ws, payload, "line", with_rcd.owner_id).calculation_steps)
    assert "RA × IΔn = 30" in text and "≤ 50 V" in text
