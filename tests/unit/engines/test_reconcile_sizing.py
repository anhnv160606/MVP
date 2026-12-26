"""M35 — ``reconcile_sizing``: từng dòng của bảng phạm vi (docs/agent-flow.md §4.2) ở stage sizing."""

from __future__ import annotations

import tests.unit.engines.sizing_fixture as fx
from contracts.sizing import SizingWorkspace
from engines.reconcile.sizing import (
    FEEDER_FOR_CIRCUIT,
    NEW,
    OWN_INPUT,
    RULE,
    SHARED,
    UPSTREAM,
    reconcile_sizing,
)
from engines.sizing.runner import run_sizing
from tests.unit.engines.test_sizing_validation import valid_ws


def with_circuits(ws: SizingWorkspace, feeder_ib: float | None = None, **ib: float):
    """Đổi Ib của một số mạch (và feeder) như khi công suất thiết bị đổi."""
    panels = ws.panels
    return ws.model_copy(
        update={
            "panels": panels.model_copy(
                update={
                    "circuits": [
                        c.model_copy(update={"ib_a": ib.get(c.circuit_id, c.ib_a)})
                        for c in panels.circuits
                    ],
                    "feeders": [
                        f.model_copy(update={"ib_a": feeder_ib or f.ib_a}) for f in panels.feeders
                    ],
                }
            )
        }
    )


def lines_of(ws):
    return run_sizing(ws).lines


def statuses(outcome):
    return {e.entity_id: (e.status, e.reason) for e in outcome.report.entities}


def choice(line):
    return line.cable, line.protection


def by_owner(lines):
    return {line.owner_id: line for line in lines}


def test_nothing_changed_keeps_every_line_as_it_was():
    ws = valid_ws()
    before = lines_of(ws)
    outcome = reconcile_sizing(ws, before)
    assert outcome.result.lines == before
    assert {status for status, _ in statuses(outcome).values()} == {"unchanged"}
    assert outcome.report.changeset.is_empty


def test_moved_device_resizes_only_its_circuit():
    base = valid_ws()
    before = by_owner(lines_of(base))
    outcome = reconcile_sizing(fx.with_route_length(base, "R-C3", 60.0), list(before.values()))
    after = by_owner(outcome.result.lines)
    assert after["C3"].cable.phase_mm2 > before["C3"].cable.phase_mm2
    assert after["C3"].meta.origin == "reconcile"
    assert statuses(outcome)["C3"] == ("affected", OWN_INPUT)
    for owner in ("F1", "C1", "C2"):
        assert statuses(outcome)[owner] == ("unchanged", None)
        assert after[owner] == before[owner]
    assert [m.entity_id for m in outcome.report.changeset.modified] == ["C3"]


def test_power_change_resizes_the_circuit_and_its_feeder():
    base = valid_ws()
    before = by_owner(lines_of(base))
    outcome = reconcile_sizing(with_circuits(base, feeder_ib=45.0, C2=19.0), list(before.values()))
    after = by_owner(outcome.result.lines)
    assert {k for k, (s, _) in statuses(outcome).items() if s == "affected"} == {"F1", "C2"}
    assert after["C2"].protection.in_a == 20 and after["F1"].protection.in_a >= 45
    for owner in ("C1", "C3"):
        assert choice(after[owner]) == choice(before[owner])
        # Kiểm tra toàn hệ thống vẫn chạy: sụt áp cộng dồn theo feeder mới.
        assert after[owner].voltage_drop.du_upstream_pct == after["F1"].voltage_drop.du_own_pct


def test_sharing_a_tray_with_more_circuits_is_reported_as_such():
    """C2 đang đi một mình trong máng; C1 dời vào chung máng thì C2 không còn đủ Iz."""
    shared = with_circuits(valid_ws(), C2=24.0)
    routes = []
    for route in shared.routing.routes:
        segments = [
            s.model_copy(update={"containment_id": "T9"}) if s.segment_id == "C1-b" else s
            for s in route.segments
        ]
        routes.append(route.model_copy(update={"segments": segments}))
    alone = shared.model_copy(
        update={
            "routing": shared.routing.model_copy(
                update={
                    "routes": routes,
                    "containments": [
                        *shared.routing.containments,
                        fx.containment("T9", "tray", "above_ceiling", ["R-C1"]),
                    ],
                }
            )
        }
    )
    before = by_owner(lines_of(alone))
    assert before["C2"].cable.phase_mm2 == 2.5
    outcome = reconcile_sizing(shared, list(before.values()))
    after = by_owner(outcome.result.lines)
    assert after["C2"].cable.phase_mm2 == 4 and statuses(outcome)["C2"] == ("affected", SHARED)
    # C1 cũng đi chung thêm mạch nhưng vẫn đạt: giữ cáp, chỉ cập nhật hệ số.
    assert statuses(outcome)["C1"] == ("unchanged", None)
    assert choice(after["C1"]) == choice(before["C1"])
    assert after["C1"].installation.k_grouping < before["C1"].installation.k_grouping


def test_longer_feeder_rechecks_circuits_and_only_failing_ones_change():
    base = fx.with_route_length(valid_ws(), "R-C3", 25.0)
    before = by_owner(lines_of(base))
    outcome = reconcile_sizing(fx.with_route_length(base, "R-F1", 40.0), list(before.values()))
    result = statuses(outcome)
    assert result["F1"] == ("affected", OWN_INPUT)
    after = by_owner(outcome.result.lines)
    assert all(line.voltage_drop.ok for line in after.values())
    for owner in ("C1", "C2", "C3"):
        if result[owner][0] == "unchanged":
            assert choice(after[owner]) == choice(before[owner])
        else:
            assert result[owner] == ("affected", UPSTREAM)


def test_circuit_that_cannot_pass_alone_opens_its_feeder_and_stops():
    base = fx.with_route_length(valid_ws(), "R-F1", 30.0)
    before = lines_of(base)
    outcome = reconcile_sizing(fx.with_route_length(base, "R-C3", 400.0), before)
    result = statuses(outcome)
    assert result["C3"] == ("affected", OWN_INPUT)
    assert result["F1"] == ("affected", FEEDER_FOR_CIRCUIT)
    assert any(i.entity_id == "C3" for i in outcome.result.unresolved)  # vẫn báo là chưa đạt


def test_new_removed_and_regrouped_circuits():
    base = valid_ws()
    circuits = base.panels.circuits
    without = base.model_copy(
        update={"panels": base.panels.model_copy(update={"circuits": circuits[:2]})}
    )
    assert statuses(reconcile_sizing(without, lines_of(base)))["C3"][0] == "removed"
    assert statuses(reconcile_sizing(base, lines_of(without)))["C3"] == ("new", NEW)
    # C1 chuyển sang nhóm ổ cắm: cùng Ib, cùng tuyến nhưng quy tắc đòi cáp và CB khác.
    regrouped = [
        c.model_copy(update={"circuit_group": fx.SOCKET, "kind": "socket"})
        if c.circuit_id == "C1"
        else c
        for c in circuits
    ]
    moved = base.model_copy(
        update={"panels": base.panels.model_copy(update={"circuits": regrouped})}
    )
    outcome = reconcile_sizing(moved, lines_of(base))
    assert statuses(outcome)["C1"] == ("affected", RULE)
    assert by_owner(outcome.result.lines)["C1"].cable.phase_mm2 >= 2.5
