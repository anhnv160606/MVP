"""F012 — ``engines/load/summary.py`` và tool ``panel_get_load_summary``."""

from __future__ import annotations

import math

import pytest

from engines.load.summary import summarize_loads
from tests.unit.engines.panel_context import T1, T2, context, device, rule
from tools.phase2.load_summary import PanelTopologyTools

S_TOTAL = 500 / 0.9 + 200 / 0.9 + 500 / 0.9 + 600 / 0.8


def buckets_by_key(output):
    return {tuple(sorted(b.key.items())): b for b in output.buckets}


def test_totals_and_default_grouping():
    output, missing = summarize_loads(context(), ["storey", "circuit_group"])
    assert missing == []
    assert output.total_p_installed_w == pytest.approx(2950.0)
    assert output.total_p_demand_w == pytest.approx(1800.0)
    assert output.total_ib_a == pytest.approx(S_TOTAL / 230.0)
    keys = buckets_by_key(output)
    assert len(keys) == 4  # công tắc không vào bucket
    pump = keys[(("circuit_group", "Bơm nước"), ("storey_id", T2))]
    assert pump.device_count == 1
    assert pump.p_demand_w == pytest.approx(600.0)
    assert pump.s_demand_va == pytest.approx(750.0)
    assert output.exceeds_supply_max_demand is None  # nguồn không khai công suất đăng ký


def test_missing_demand_factor_is_partial_not_one():
    ctx = context(rules=[rule("Ổ cắm", None), rule("Chiếu sáng", 1.0), rule("Bơm nước", 0.8)])
    output, missing = summarize_loads(ctx, ["storey", "circuit_group"])
    assert output.total_p_demand_w is None
    assert output.total_ib_a is None
    assert output.total_p_installed_w == pytest.approx(2950.0)
    assert [(m.entity_id, m.field, m.source) for m in missing] == [
        ("Ổ cắm", "demand_factor", "playbook")
    ]
    keys = buckets_by_key(output)
    sockets = keys[(("circuit_group", "Ổ cắm"), ("storey_id", T1))]
    assert sockets.p_demand_w is None  # không gán 1,0 → không bằng Pb
    assert sockets.unknown_device_ids == ["dev-001"]
    lights = keys[(("circuit_group", "Chiếu sáng"), ("storey_id", T1))]
    assert lights.p_demand_w == pytest.approx(200.0)

    result = PanelTopologyTools(ctx).panel_get_load_summary()
    assert result.status == "partial"
    assert result.missing_data[0].field == "demand_factor"


def test_missing_rule_and_missing_power():
    devices = [device(1, T1, 0, 0, group="Không có quy tắc"), device(2, T1, 1, 0, p_w=None)]
    output, missing = summarize_loads(context(devices=devices), ["circuit_group"])
    fields = {(m.entity_id, m.field) for m in missing}
    assert fields == {("Không có quy tắc", "demand_factor"), ("dev-002", "p_w")}
    assert output.total_p_installed_w is None
    assert output.total_p_demand_w is None


def test_load_centers_weighted_by_demand_with_installed_fallback():
    output, _ = summarize_loads(context(), ["storey"])
    centers = {(c.scope, c.scope_id): c for c in output.load_centers}
    t1 = centers[("storey", T1)]
    assert t1.weight_w == pytest.approx(700.0)
    assert t1.point_m.x == pytest.approx((0 * 500 + 4 * 200) / 700)
    assert centers[("building", None)].weight_w == pytest.approx(1800.0)
    assert [c.scope for c in output.load_centers] == ["building", "storey", "storey"]

    ctx = context(rules=[rule("Ổ cắm", None), rule("Chiếu sáng", 1.0), rule("Bơm nước", 0.8)])
    output, _ = summarize_loads(ctx, ["storey"])
    t1 = {(c.scope, c.scope_id): c for c in output.load_centers}[("storey", T1)]
    assert t1.weight_w == pytest.approx(1200.0)  # Pb của ổ cắm (thiếu Ptt) + Ptt chiếu sáng
    assert t1.point_m.x == pytest.approx(800 / 1200)


@pytest.mark.parametrize(("max_kw", "expected"), [(1.0, True), (5.0, False), (None, None)])
def test_supply_max_demand(max_kw, expected):
    output, _ = summarize_loads(context(max_kw=max_kw), ["storey"])
    assert output.exceeds_supply_max_demand is expected


def test_three_phase_design_current():
    output, _ = summarize_loads(context(phases=3), ["load_class"])
    assert output.total_ib_a == pytest.approx(S_TOTAL / (math.sqrt(3) * 400.0))
    assert [b.key for b in output.buckets] == [{"load_class_id": "LPT-OC"}]


def test_power_factor_missing_only_drops_apparent_power():
    rules = [rule("Ổ cắm", 0.5, pf=None), rule("Chiếu sáng", 1.0), rule("Bơm nước", 0.8)]
    output, missing = summarize_loads(context(rules=rules), ["space"])
    assert output.total_p_demand_w == pytest.approx(1800.0)
    assert output.total_ib_a is None
    assert {m.field for m in missing} == {"power_factor"}


def test_deterministic_and_group_by_dedup():
    a, _ = summarize_loads(context(), ["storey", "storey", "circuit_group"])
    shuffled = context(devices=list(reversed(context().devices)))
    b, _ = summarize_loads(shuffled, ["storey", "circuit_group"])
    assert a == b
