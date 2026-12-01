"""F024 — bước 3.3 ``assign_installation`` (engines/sizing/installation.py)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from engines.circuits.common import PlaybookBlocked
from engines.sizing.installation import assign_installation, grouped_counts
from tests.unit.engines import sizing_fixture as fx
from tools.phase3.sizing_tools import SizingTools


def by_route(ws, route_ids=None):
    conditions, issues = assign_installation(ws, route_ids)
    return {c.route_id: c for c in conditions}, issues


def test_governing_segment_has_smallest_k_total():
    conds, issues = by_route(fx.workspace())
    assert issues == []
    c1 = conds["R-C1"]
    # tray trên trần: E, 35 °C (0,94) × 3 mạch chung máng (0,82) < ống âm tường 30 °C (1,0)
    assert c1.governing_segment_id == "C1-b"
    assert c1.method == "E"
    assert c1.ambient_c == 35
    assert c1.grouped_circuits == 3
    assert c1.k_temperature == pytest.approx(0.94)
    assert c1.k_grouping == pytest.approx(0.82)
    assert c1.k_total == pytest.approx(0.94 * 0.82)


def test_grouping_counts_only_overlapping_routes():
    counts = grouped_counts(fx.routing().routes)
    assert counts["C1-b"] == 3  # chồng C2 (x 0..4) và C3 (x 5..6)
    assert counts["C2-b"] == 2  # chỉ chồng C1
    assert counts["C3-b"] == 2  # chỉ chồng C1
    assert counts["C1-a"] == 1 and counts["F1-s"] == 1
    conds, _ = by_route(fx.workspace(), ["R-C3"])
    assert conds["R-C3"].k_grouping == pytest.approx(0.88)


def test_single_containment_route_k_grouping_one():
    conds, _ = by_route(fx.workspace(), ["R-F1"])
    f1 = conds["R-F1"]
    assert (f1.method, f1.grouped_circuits, f1.k_grouping) == ("B2", 1, 1.0)
    assert f1.k_total == pytest.approx(0.94)


def test_worst_insulation_chosen():
    # catalog có cả PVC và XLPE; PVC cho hệ số nhiệt nhỏ hơn → thiên an toàn
    conds, _ = by_route(fx.workspace())
    assert {c.insulation for c in conds.values()} == {"PVC"}


def test_deterministic_rerun():
    a, _ = assign_installation(fx.workspace())
    b, _ = assign_installation(fx.workspace())
    assert a == b
    assert [c.route_id for c in a] == sorted(c.route_id for c in a)


def test_missing_method_row_reports_playbook_missing_data():
    methods = [m for m in fx.install_methods() if m["ma_phuong_phap"] != "E"]
    ws = fx.workspace(snapshot_overrides={"install_methods": methods})
    conds, issues = by_route(ws)
    assert set(conds) == {"R-F1"}  # mọi mạch nhánh đi máng trên trần → thiếu phương pháp
    assert {i.code for i in issues} == {ErrorCode.PLAYBOOK_MISSING_DATA}
    assert {i.entity_id for i in issues} == {"R-C1", "R-C2", "R-C3"}
    assert issues[0].data["table"] == "phuong_phap_lap_dat"


def test_missing_ambient_reports_playbook_missing_data():
    rules = [
        dict(r, nhiet_do_moi_truong_c=None) if r["vung"] == "shaft" else r
        for r in fx.ambient_rules()
    ]
    conds, issues = by_route(fx.workspace(snapshot_overrides={"routing_rules": rules}))
    assert "R-F1" not in conds
    issue = next(i for i in issues if i.entity_id == "R-F1")
    assert issue.code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert issue.data["table"] == "quy_tac_tuyen_day"


def test_ambient_above_table_reports_missing():
    rules = [dict(r, nhiet_do_moi_truong_c=45) for r in fx.ambient_rules()]
    conds, issues = by_route(fx.workspace(snapshot_overrides={"routing_rules": rules}))
    assert conds == {}
    assert all(i.data["table"] == "he_so_hieu_chinh_nhiet_do" for i in issues)


def test_empty_grouping_table_blocks():
    ws = fx.workspace(snapshot_overrides={"grouping_factors": []})
    with pytest.raises(PlaybookBlocked) as error:
        assign_installation(ws)
    assert error.value.missing[0].entity_id == "he_so_nhom_mach"
    result = SizingTools(ws).sizing_assign_installation()
    assert result.status == "blocked"
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA


def test_unknown_route_rejected():
    with pytest.raises(ValueError):
        assign_installation(fx.workspace(), ["nope"])


def test_tool_returns_conditions():
    result = SizingTools(fx.workspace()).sizing_assign_installation(route_ids=["R-C1"])
    assert result.status == "ok"
    assert [c.route_id for c in result.data.conditions] == ["R-C1"]
