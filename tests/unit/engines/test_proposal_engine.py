"""M42 — ``engines/proposals``: từng loại vấn đề và phương án của nó (dữ liệu dựng tay)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from contracts.common import Issue, Point3, Stage
from contracts.panels import Circuit, PanelPlanPayload
from engines.circuits.common import PlaybookBlocked
from engines.proposals.plans import plans_for
from engines.proposals.problems import (
    DETOUR_RATIO,
    Design,
    Thresholds,
    find_problems,
    shortest_m,
)
from tests.unit.engines.panel_context import T1, meta, panel, param

LIMITS = Thresholds(
    detour_ratio=1.5, near_limit_pct=90, move_radius_m=1.5, min_cable_m=2, min_drop_pct=0.3
)


def at(x: float, y: float, z: float = 0.4) -> Point3:
    return Point3(x=x, y=y, z=z)


def device(key, x, y, kind="outlet", locked=(), power=1000.0, **links):
    return SimpleNamespace(
        device_id=key,
        name=key,
        device_type=kind,
        storey_id=T1,
        position_m=at(x, y),
        meta=meta(locked),
        requires_supply=kind != "switch",
        p_w=power if kind != "switch" else None,
        controls_device_ids=links.get("controls", []),
        linked_device_ids=links.get("linked", []),
    )


def circuit(key, devices, panel_id="P1", locked=()):
    return Circuit(
        circuit_id=key,
        name=key,
        number=1,
        panel_id=panel_id,
        kind="socket",
        circuit_group="Ổ cắm",
        device_ids=devices,
        phases=["L1"],
        p_installed_w=1000.0 * len(devices),
        demand_factor=0.5,
        p_demand_w=500.0,
        power_factor=0.9,
        ib_a=2.4,
        rcd_group_id=None,
        dedicated=False,
        meta=meta(locked),
    )


def placed(key, x, y, role="main", locked=()):
    base = panel(key, role)
    location = SimpleNamespace(position_m=at(x, y, 1.5))
    return base.model_copy(update={"location": location, "meta": meta(locked)})


def design(devices, circuits, panels=None, lengths=None, drops=None, issues=()):
    plan = PanelPlanPayload.model_construct(
        panels=panels or [placed("P1", 0, 0)], circuits=circuits, feeders=[], rcd_groups=[]
    )
    routes = [
        SimpleNamespace(
            owner_id=c.circuit_id,
            stops=list(c.device_ids),
            length_geometric_m=lengths[c.circuit_id],
        )
        for c in circuits
        if c.circuit_id in (lengths or {})
    ]
    lines = [
        SimpleNamespace(
            owner_id=k, voltage_drop=SimpleNamespace(du_total_pct=used, limit_pct=limit)
        )
        for k, (used, limit) in (drops or {}).items()
    ]
    return Design({d.device_id: d for d in devices}, plan, routes, lines, list(issues))


def codes(d):
    return [p.issue.code for p in find_problems(d, LIMITS)]


def test_thresholds_come_only_from_the_playbook():
    with pytest.raises(PlaybookBlocked) as blocked:
        Thresholds.of([param(DETOUR_RATIO, 1.5)])
    assert len(blocked.value.missing) == 4


def test_detour_needs_both_the_ratio_and_a_length_worth_saving():
    devices = [device("a", 5, 0)]
    shortest = shortest_m([at(0, 0, 1.5), at(5, 0)])
    assert shortest == pytest.approx(6.1)
    make = lambda length: design(devices, [circuit("C1", ["a"])], lengths={"C1": length})  # noqa: E731
    assert codes(make(shortest * 1.5)) == []
    assert codes(make(shortest * 1.5 + 0.1)) == ["ROUTE_DETOUR"]
    near = design([device("a", 0.5, 0)], [circuit("C1", ["a"])], lengths={"C1": 3.4})
    assert 3.4 / shortest_m([at(0, 0, 1.5), at(0.5, 0)]) > 1.5 and codes(near) == []


def test_situation_changes_only_with_the_rounded_level_or_the_members():
    def key(length, devices=("a",)):
        points = [device(d, 5, 0) for d in devices]
        d = design(points, [circuit("C1", list(devices))], lengths={"C1": length})
        return find_problems(d, LIMITS)[0].situation_hash

    assert key(12.2) == key(12.25) != key(15.0)
    assert key(12.2) != key(12.2, ("a", "b"))


def test_voltage_from_ninety_percent_and_worst_problem_wins():
    devices = [device("a", 5, 0), device("b", 6, 0)]
    one = [circuit("C1", ["a", "b"])]
    assert codes(design(devices, one, drops={"C1": (4.49, 5)})) == []
    near = design(devices, one, drops={"C1": (4.5, 5)}, lengths={"C1": 50})
    (found,) = find_problems(near, LIMITS)  # mạch vừa vòng vừa gần giới hạn chỉ nêu một lần
    assert found.issue.code == "VOLTAGE_DROP_NEAR_LIMIT" and found.issue.severity == "warning"
    assert "gần giới hạn" in found.issue.message
    over = find_problems(design(devices, one, drops={"C1": (5.2, 5)}), LIMITS)[0]
    assert over.issue.severity == "error" and "vượt giới hạn" in over.issue.message


def test_no_route_and_overload_come_from_the_validated_issues():
    issues = [
        Issue(code="CIRCUIT_OVERLOADED", severity="error", message="quá tải", entity_id="C2"),
        Issue(code="NO_ROUTE", severity="error", message="x", entity_id="C1"),
        Issue(code="NO_ROUTE", severity="error", message="x", entity_id="feeder-lạ"),
    ]
    devices = [device("a", 5, 0), device("b", 6, 0)]
    d = design(devices, [circuit("C1", ["a"]), circuit("C2", ["b"])], issues=issues)
    assert codes(d) == ["NO_ROUTE", "CIRCUIT_OVERLOADED"]


def moves(d):
    (found,) = find_problems(d, LIMITS)
    return plans_for(d, found, LIMITS)


def test_outlet_moves_toward_its_neighbours_within_the_radius():
    # b nằm lệch 3 m khỏi đường a → c
    devices = [device("a", 2, 0), device("b", 4, 3), device("c", 6, 0)]
    plans = moves(design(devices, [circuit("C1", ["a", "b", "c"])], lengths={"C1": 40}))
    best = plans[0]
    (op,) = best.operations[0].operations
    assert (best.stage, op.entity_id, op.path) == (Stage.DEVICES, "b", "form")
    assert op.value == {"x_m": 4.0, "y_m": 1.5} and best.estimate_m == 3.0
    for item in plans:
        move = item.operations[0].operations[0]
        old = next(d for d in devices if d.device_id == move.entity_id).position_m
        far = ((move.value["x_m"] - old.x) ** 2 + (move.value["y_m"] - old.y) ** 2) ** 0.5
        assert far <= LIMITS.move_radius_m + 1e-3 and item.estimate_m > 0


def test_locked_outlets_lights_and_switches_are_never_moved():
    devices = [
        device("a", 4, 3, locked=("position_m",)),
        device("b", 5, 3, kind="light"),
        device("c", 6, 3, kind="switch"),
    ]
    assert moves(design(devices, [circuit("C1", ["a", "b", "c"])], lengths={"C1": 60})) == []


def split(devices, one):
    issue = Issue(code="CIRCUIT_OVERLOADED", severity="error", message="quá tải", entity_id="C1")
    return moves(design(devices, [one], issues=[issue]))


def test_split_takes_the_far_half_and_keeps_controlled_lights_together():
    devices = [
        device("a", 1, 0),
        device("s", 2, 0, kind="switch", controls=["d"]),
        device("b", 3, 0),
        device("c", 4, 0),
        device("d", 5, 0, kind="light"),
    ]
    (only,) = split(devices, circuit("C1", ["a", "s", "b", "c", "d"]))
    (op,) = only.operations[0].operations
    assert (op.op, op.entity_type) == ("add", "circuit")
    far = op.value["device_ids"]
    assert ("s" in far) == ("d" in far) and len(far) < 5
    assert op.value["panel_id"] == "P1" and op.value["circuit_group"] == "Ổ cắm"


def test_a_circuit_that_cannot_be_split_gives_no_plan():
    pair = [device("a", 1, 0, linked=["b"]), device("b", 2, 0)]
    assert split(pair, circuit("C1", ["a", "b"])) == []
    two = [device("a", 1, 0), device("b", 2, 0)]
    assert split(two, circuit("C1", ["a", "b"], locked=("device_ids",))) == []
    assert len(split(two, circuit("C1", ["a", "b"]))) == 1


def test_only_an_unlocked_storey_panel_is_moved_to_its_loads():
    devices = [device("a", 9, 0), device("b", 9, 1), device("c", 0, 0)]
    circuits = [circuit("C1", ["a"]), circuit("C2", ["b"])]
    far = design(devices, circuits, [placed("P1", 0, 0, role="storey")])
    (found,) = find_problems(far, LIMITS)
    assert found.issue.code == "PANEL_OFF_CENTER"
    best = plans_for(far, found, LIMITS)[0]
    (op,) = best.operations[0].operations
    assert (op.entity_type, op.entity_id, op.path) == ("panel", "P1", "form")
    assert op.value["x_m"] == 9.0
    assert codes(design(devices, circuits, [placed("P1", 0, 0)])) == []  # tủ tổng
    held = placed("P1", 0, 0, role="storey", locked=("location",))
    assert codes(design(devices, circuits, [held])) == []
    assert codes(design(devices, circuits, [placed("P1", 9, 0, role="storey")])) == []
