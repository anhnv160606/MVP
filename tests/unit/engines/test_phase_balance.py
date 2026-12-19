"""F013: ``balance_phases`` (engines/circuits/phase_balance.py)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from contracts.panels import BalancePhasesInput
from engines.circuits.phase_balance import balance_phases
from tests.unit.engines.panel_context import circuit, context, feeder, panel, param

K = [param("HE_SO_DONG_THOI_TU_TONG", 1.0), param("HE_SO_DONG_THOI_TU_TANG", 1.0)]


def _ctx(phases: int, limit: float | None = 15.0):
    extra = [param("LECH_PHA_MAX_PCT", limit)] if limit is not None else []
    return context(phases=phases).model_copy(update={"parameters": K + extra})


def _run(ctx, circuits, phases=3, panels=None, feeders=None):
    request = BalancePhasesInput(
        circuits=circuits,
        panels=panels or [panel("P", phases=phases)],
        feeders=feeders or [feeder("P", phases=phases)],
    )
    return balance_phases(ctx, request)


def _phases(output):
    return {c.circuit_id: c.phases for c in output.circuits}


def test_single_phase_supply_puts_every_circuit_on_l1():
    circuits = [circuit(1, phases=("L2",)), circuit(2, p_demand=3000.0), circuit(3)]
    output, missing, issues = _run(_ctx(1), circuits, phases=1)
    assert all(p == ["L1"] for p in _phases(output).values())
    (load,) = output.phase_loads
    assert load.l1_w == 5000.0 and load.l2_w == load.l3_w == 0.0 and load.unbalance_pct == 0.0
    assert missing == [] and issues == []


def test_greedy_descending_assignment_on_three_phase_panel():
    circuits = [
        circuit(1, p_demand=1000.0),
        circuit(2, p_demand=3000.0),
        circuit(3, p_demand=2000.0),
        circuit(4, p_demand=2000.0),
    ]
    output, _, issues = _run(_ctx(3, limit=40.0), circuits)
    assert _phases(output) == {
        "c-P-02": ["L1"],
        "c-P-03": ["L2"],
        "c-P-04": ["L3"],
        "c-P-01": ["L2"],  # hòa L2/L3 -> L2
    }
    (load,) = output.phase_loads
    assert (load.l1_w, load.l2_w, load.l3_w) == (3000.0, 3000.0, 2000.0)
    assert load.unbalance_pct == pytest.approx(37.5)
    assert issues == []  # 37,5 % <= 40 %
    (f,) = output.feeders
    assert f.ib_a == pytest.approx(3000.0 / (230.0 * 0.9))  # pha nặng nhất


def test_locked_phases_are_not_rebalanced():
    unlocked = [circuit(n, p_demand=3000.0) for n in (1, 2, 3)]
    output, _, _ = _run(_ctx(3), unlocked)
    assert _phases(output)["c-P-01"] == ["L1"]

    locked = [circuit(1, p_demand=3000.0, phases=("L3",), locked=("phases",)), *unlocked[1:]]
    output, _, _ = _run(_ctx(3), locked)
    assert _phases(output) == {"c-P-01": ["L3"], "c-P-02": ["L1"], "c-P-03": ["L2"]}


def test_three_phase_circuit_and_unbalance_warning():
    circuits = [
        circuit(1, p_demand=3000.0, phases=("L1", "L2", "L3"), kind="dedicated"),
        circuit(2, p_demand=2000.0),
    ]
    output, _, issues = _run(_ctx(3), circuits)
    assert _phases(output)["c-P-01"] == ["L1", "L2", "L3"]
    (load,) = output.phase_loads
    assert (load.l1_w, load.l2_w, load.l3_w) == (3000.0, 1000.0, 1000.0)
    (issue,) = issues
    assert issue.code == ErrorCode.PHASE_UNBALANCED and issue.entity_id == "P"


def test_single_phase_sub_panel_is_one_load_at_parent():
    panels = [panel("P", phases=3), panel("S", role="sub", phases=1)]
    feeders = [feeder("P", phases=3), feeder("S", upstream="P", phases=1)]
    circuits = [
        circuit(1, p_demand=3000.0),
        circuit(2, p_demand=2500.0),
        circuit(1, panel_id="S", p_demand=2000.0),
    ]
    output, _, _ = _run(_ctx(3, limit=50.0), circuits, panels=panels, feeders=feeders)
    sub_feeder = [f for f in output.feeders if f.feeder_id == "f-S"][0]
    assert sub_feeder.phases == ["L3"]
    loads = {pl.panel_id: pl for pl in output.phase_loads}
    assert (loads["P"].l1_w, loads["P"].l2_w, loads["P"].l3_w) == (3000.0, 2500.0, 2000.0)


def test_missing_unbalance_limit_reported():
    _, missing, issues = _run(_ctx(3, limit=None), [circuit(1)])
    assert [m.entity_id for m in missing] == ["LECH_PHA_MAX_PCT"]
    assert issues == []


def test_swap_lowers_unbalance_that_greedy_leaves():
    """M20: xếp tải lớn trước cho 7000/5000/5000; đổi chỗ hai mạch giảm còn 6000/6000/5000."""
    circuits = [
        circuit(n, p_demand=p) for n, p in enumerate((4000, 4000, 3000, 3000, 2000, 1000), 1)
    ]
    output, _, _ = _run(_ctx(3), circuits)
    (load,) = output.phase_loads
    assert sorted((load.l1_w, load.l2_w, load.l3_w)) == [5000.0, 6000.0, 6000.0]
    tight = [circuit(n, p_demand=p) for n, p in enumerate((5000, 4000, 3000, 3000, 3000), 1)]
    output, _, _ = _run(_ctx(3), tight)
    (load,) = output.phase_loads
    values = (load.l1_w, load.l2_w, load.l3_w)
    assert max(values) - min(values) == 2000.0


def test_improvement_never_moves_a_locked_circuit():
    circuits = [
        circuit(1, p_demand=3000.0, phases=("L1",), locked=("phases",)),
        circuit(2, p_demand=3000.0, phases=("L1",), locked=("phases",)),
        circuit(3, p_demand=1000.0),
    ]
    output, _, _ = _run(_ctx(3), circuits)
    phases = _phases(output)
    assert phases["c-P-01"] == phases["c-P-02"] == ["L1"] and phases["c-P-03"] != ["L1"]


def test_circuits_without_power_are_spread_over_the_phases():
    circuits = [circuit(1, p_demand=5000.0), *(circuit(n, p_demand=None) for n in range(2, 8))]
    output, _, _ = _run(_ctx(3), circuits)
    spread = [p[0] for i, p in _phases(output).items() if i != "c-P-01"]
    assert sorted(spread) == ["L1", "L1", "L2", "L2", "L3", "L3"]
