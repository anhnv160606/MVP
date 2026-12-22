"""F013: ``propose_circuits`` (engines/circuits/proposer.py) và ``calc_currents`` (currents.py)."""

from __future__ import annotations

import math

import pytest

from contracts.common import ErrorCode
from contracts.panels import (
    CalcCurrentsInput,
    LoadDevice,
    ProposeCircuitsInput,
    SuggestTopologyInput,
)
from engines.circuits.currents import calc_currents
from engines.circuits.proposer import propose_circuits
from engines.topology.suggest import suggest_topology
from tests.unit.engines.panel_context import (
    T1,
    T2,
    combine_param,
    context,
    default_devices,
    device,
    meta,
    param,
    rule,
)

SPARE = param("SO_MACH_DU_PHONG_MOI_TU", 1)
K_TANG = param("HE_SO_DONG_THOI_TU_TANG", 0.8)
K_TONG = param("HE_SO_DONG_THOI_TU_TONG", 0.9)


def _rules():
    pump = rule("Bơm nước", 0.8, 0.8).model_copy(update={"dedicated": True, "kind": "dedicated"})
    return [rule("Ổ cắm", 0.5), rule("Chiếu sáng", 1.0), pump]


def _devices() -> list[LoadDevice]:
    devices = default_devices()
    devices[4] = devices[4].model_copy(update={"controls_device_ids": ["dev-002"]})
    return devices


def _ctx(extra=(SPARE, K_TANG, K_TONG), devices=None, rules=None, phases=1):
    ctx = context(devices=devices or _devices(), rules=rules or _rules(), phases=phases)
    return ctx.model_copy(update={"parameters": combine_param("true") + list(extra)})


def _topology(ctx, mode="per_storey"):
    output, _ = suggest_topology(ctx, SuggestTopologyInput(mode=mode))
    return output.option


def _propose(ctx, mode="per_storey", **kwargs):
    option = _topology(ctx, mode)
    request = ProposeCircuitsInput(
        panels=option.panels, storey_to_panel=option.storey_to_panel, **kwargs
    )
    return option, *propose_circuits(ctx, request)


def test_every_supply_device_in_exactly_one_circuit_and_switch_follows_light():
    ctx = _ctx()
    option, output, missing, issues = _propose(ctx)
    assert missing == [] and issues == []
    assert output.unassigned_device_ids == []
    supply_ids = [d.device_id for d in ctx.devices if d.requires_supply]
    owners = {i: [c.circuit_id for c in output.circuits if i in c.device_ids] for i in supply_ids}
    assert all(len(v) == 1 for v in owners.values()), owners

    main_id = option.storey_to_panel[T1]
    main = [c for c in output.circuits if c.panel_id == main_id]
    assert [(c.number, c.kind, c.device_ids) for c in main] == [
        (1, "lighting", ["dev-002", "dev-005"]),  # công tắc theo mạch đèn
        (2, "socket", ["dev-001"]),
        (3, "spare", []),
    ]
    storey = [c for c in output.circuits if c.panel_id == option.storey_to_panel[T2]]
    assert [(c.kind, c.device_ids, c.dedicated) for c in storey] == [
        ("socket", ["dev-003"], False),
        ("dedicated", ["dev-004"], True),  # CircuitRule.dedicated
        ("spare", [], False),
    ]
    assert all(c.phases == ["L1"] for c in output.circuits)
    assert "quy_tac_phan_mach:Bơm nước" in output.applied_rules


def test_switch_of_dedicated_load_joins_that_dedicated_circuit():
    """M15: công tắc riêng của bình nóng lạnh (tải mạch riêng) đi cùng mạch với bình, không theo đèn."""
    devices = default_devices()
    heater_switch = device(5, T2, 2.5, 4.0, supply_=False)
    devices[4] = heater_switch.model_copy(update={"controls_device_ids": ["dev-004"]})
    _, output, missing, issues = _propose(_ctx(devices=devices))
    assert missing == [] and issues == []
    owners = [c for c in output.circuits if "dev-005" in c.device_ids]
    assert len(owners) == 1
    assert (owners[0].kind, owners[0].dedicated) == ("dedicated", True)
    assert sorted(owners[0].device_ids) == ["dev-004", "dev-005"]


def test_split_respects_max_p_w_and_keeps_rooms_together():
    rooms = ["A" * 22] * 3 + ["B" * 22] * 3 + ["C" * 22]
    devices = [
        device(i + 1, T1, float(i), 0.0, p_w=400.0).model_copy(update={"space_id": space})
        for i, space in enumerate(rooms)
    ]
    ctx = _ctx(devices=devices)
    _, output, _, issues = _propose(ctx, mode="centralized")
    sockets = [c for c in output.circuits if c.kind == "socket"]
    # A (1200 W) + B (1200 W) > 2000 W → tách; B + C = 1600 W vừa một mạch
    assert [sorted(c.device_ids) for c in sockets] == [
        ["dev-001", "dev-002", "dev-003"],
        ["dev-004", "dev-005", "dev-006", "dev-007"],
    ]
    assert issues == []


def test_room_larger_than_limit_is_split_per_device():
    devices = [device(i + 1, T1, float(i), 0.0, p_w=400.0) for i in range(6)]  # 2400 W cùng phòng
    _, output, _, _ = _propose(_ctx(devices=devices), mode="centralized")
    sockets = [c for c in output.circuits if c.kind == "socket"]
    assert [len(c.device_ids) for c in sockets] == [3, 3]  # ít mạch nhất rồi chia đều (M20)


def test_missing_spare_parameter_and_rule_reported():
    devices = [*_devices(), device(9, T1, 0.0, 0.0, group="Bếp từ", p_w=2000.0)]
    ctx = _ctx(extra=(K_TANG, K_TONG), devices=devices)
    _, output, missing, _ = _propose(ctx)
    assert all(c.kind != "spare" for c in output.circuits)
    assert output.unassigned_device_ids == ["dev-009"]  # không có quy_tac_phan_mach
    fields = {(m.entity_id, m.source) for m in missing}
    assert ("SO_MACH_DU_PHONG_MOI_TU", "playbook") in fields
    assert ("Bếp từ", "playbook") in fields


def test_three_phase_device_rejected_on_single_phase_supply():
    devices = [*_devices(), device(9, T1, 0.0, 0.0).model_copy(update={"phases_required": 3})]
    _, output, _, issues = _propose(_ctx(devices=devices))
    assert output.unassigned_device_ids == ["dev-009"]
    assert any(i.code == ErrorCode.DEVICE_UNASSIGNED and i.entity_id == "dev-009" for i in issues)


def test_three_phase_device_dedicated_on_three_phase_supply():
    devices = [*_devices(), device(9, T1, 0.0, 0.0).model_copy(update={"phases_required": 3})]
    _, output, _, _ = _propose(_ctx(devices=devices, phases=3))
    (c,) = [c for c in output.circuits if "dev-009" in c.device_ids]
    assert c.kind == "dedicated" and c.phases == ["L1", "L2", "L3"]


def test_service_group_mapping_and_determinism():
    ctx = _ctx()
    option = _topology(ctx)
    sub_id = option.storey_to_panel[T2]
    request = ProposeCircuitsInput(
        panels=option.panels,
        storey_to_panel=option.storey_to_panel,
        circuit_group_to_panel={"Ổ cắm": sub_id},
    )
    first, _, _ = propose_circuits(ctx, request)
    second, _, _ = propose_circuits(ctx, request)
    assert first == second
    (dev1,) = [c for c in first.circuits if "dev-001" in c.device_ids]
    assert dev1.panel_id == sub_id  # nhóm mạch ưu tiên hơn tầng

    bad = request.model_copy(update={"storey_to_panel": {T1: "khong-co"}})
    with pytest.raises(ValueError, match="không tồn tại"):
        propose_circuits(ctx, bad)


def test_device_filter_skips_spares():
    _, output, _, _ = _propose(_ctx(), device_ids=["dev-003"])
    assert [c.device_ids for c in output.circuits] == [["dev-003"]]


def test_calc_currents_circuits_and_feeders():
    ctx = _ctx()
    option, proposed, _, _ = _propose(ctx)
    request = CalcCurrentsInput(
        circuits=proposed.circuits, feeders=option.feeders, panels=option.panels
    )
    output, missing = calc_currents(ctx, request)
    assert missing == []
    by_devices = {tuple(c.device_ids): c for c in output.circuits}
    socket = by_devices[("dev-001",)]
    assert socket.p_installed_w == 1000.0 and socket.p_demand_w == pytest.approx(500.0)
    assert socket.ib_a == pytest.approx(500.0 / (230.0 * 0.9))
    pump = by_devices[("dev-004",)]
    assert pump.p_demand_w == pytest.approx(600.0) and pump.power_factor == pytest.approx(0.8)
    spare = [c for c in output.circuits if c.kind == "spare"][0]
    assert spare.p_demand_w == 0.0 and spare.ib_a == 0.0

    feeders = {f.downstream_panel_id: f for f in output.feeders}
    storey_feeder = feeders[option.storey_to_panel[T2]]
    assert storey_feeder.simultaneity_factor == 0.8
    assert storey_feeder.p_demand_w == pytest.approx((500.0 + 600.0) * 0.8)
    main_feeder = feeders[option.storey_to_panel[T1]]
    assert main_feeder.simultaneity_factor == 0.9
    assert main_feeder.p_demand_w == pytest.approx((500.0 + 200.0 + 880.0) * 0.9)
    s_va = (500.0 / 0.9 + 200.0 / 0.9) + (500.0 / 0.9 + 600.0 / 0.8) * 0.8
    pf = (500.0 + 200.0 + 880.0) / s_va
    assert main_feeder.power_factor == pytest.approx(pf)
    assert main_feeder.ib_a == pytest.approx(1422.0 / (230.0 * pf))


def test_calc_currents_missing_simultaneity_and_locked_demand_factor():
    ctx = _ctx(extra=(SPARE,))
    option, proposed, _, _ = _propose(ctx)
    circuits = [
        c.model_copy(update={"demand_factor": 0.3, "meta": meta(("demand_factor",))})
        if c.device_ids == ["dev-001"]
        else c
        for c in proposed.circuits
    ]
    output, missing = calc_currents(
        ctx, CalcCurrentsInput(circuits=circuits, feeders=option.feeders, panels=option.panels)
    )
    (locked,) = [c for c in output.circuits if c.device_ids == ["dev-001"]]
    assert locked.demand_factor == 0.3 and locked.p_demand_w == pytest.approx(300.0)
    assert all(f.p_demand_w is None and f.ib_a is None for f in output.feeders)
    codes = {m.entity_id for m in missing}
    assert {"HE_SO_DONG_THOI_TU_TANG", "HE_SO_DONG_THOI_TU_TONG"} <= codes


def test_three_phase_circuit_current_uses_line_voltage():
    devices = [*_devices(), device(9, T1, 0.0, 0.0).model_copy(update={"phases_required": 3})]
    ctx = _ctx(devices=devices, phases=3)
    option, proposed, _, _ = _propose(ctx)
    output, _ = calc_currents(
        ctx,
        CalcCurrentsInput(circuits=proposed.circuits, feeders=option.feeders, panels=option.panels),
    )
    (c,) = [c for c in output.circuits if "dev-009" in c.device_ids]
    assert c.ib_a == pytest.approx(500.0 / (math.sqrt(3) * 400.0 * 0.9))


def test_tool_pipeline_propose_calc_balance():
    from tools.phase2.circuits import PanelCircuitTools

    ctx = _ctx(extra=(K_TANG, K_TONG))  # thiếu SO_MACH_DU_PHONG_MOI_TU → partial
    option = _topology(ctx)
    tools = PanelCircuitTools(ctx)
    proposed = tools.panel_propose_circuits(option.panels, option.storey_to_panel)
    assert proposed.status == "partial" and proposed.data is not None
    calc = tools.panel_calc_currents(proposed.data.circuits, option.feeders, option.panels)
    assert calc.status == "ok" and calc.data is not None
    balanced = tools.panel_balance_phases(calc.data.circuits, option.panels, calc.data.feeders)
    assert balanced.data is not None
    assert all(c.phases == ["L1"] for c in balanced.data.circuits)


def test_outdoor_unit_shares_the_circuit_of_its_indoor_unit_on_another_storey():
    """M13: bộ điều hòa (dàn lạnh tầng 1, dàn nóng tầng 2) là một tải, một mạch riêng."""
    devices = _devices()
    group = devices[3].circuit_group
    update = {"circuit_group": group, "dedicated_circuit": True, "phases_required": 1}
    indoor = devices[3].model_copy(
        update={**update, "device_id": "ac-in", "storey_id": T1, "p_w": 50}
    )
    outdoor = devices[3].model_copy(
        update={
            **update,
            "device_id": "ac-out",
            "storey_id": T2,
            "p_w": 950,
            "circuit_with_device_id": "ac-in",
        }
    )
    _option, output, _missing, _issues = _propose(_ctx(devices=[*devices, indoor, outdoor]))
    (circuit,) = [c for c in output.circuits if "ac-in" in c.device_ids]
    assert sorted(circuit.device_ids) == ["ac-in", "ac-out"]
    assert sum("ac-out" in c.device_ids for c in output.circuits) == 1
