"""M20 — đưa thiết bị mới vào mạch khi đối soát (engines/panels/attach.py)."""

from __future__ import annotations

from contracts.playbook import RcdRule
from engines.panels.attach import attach_new_devices
from engines.panels.plan import build_panel_plan
from tests.unit.engines.panel_context import T1, T2, device
from tests.unit.engines.plan_fixture import ROOM, breakers, geometry_of, house, main_draft


def small(n, storey, x, p_w=100.0, **update):
    found = device(n, storey, x, 1.0, p_w=p_w)
    return found.model_copy(update={"space_id": ROOM[storey], **update})


def planned(*devices, **updates):
    ctx = house({}, extra=devices, **updates)
    built = build_panel_plan(ctx, main_draft(ctx), "auto", geometry_of, breakers())
    return ctx, built.payload


def grown(ctx, *new):
    return ctx.model_copy(update={"devices": [*ctx.devices, *new]})


def owner(plan, device_id):
    return next(c for c in plan.circuits if device_id in c.device_ids)


def test_new_device_joins_the_nearest_circuit_with_room():
    # 1900 + 1900 W thành hai mạch; mạch gần nhất còn chỗ cho 100 W.
    ctx, plan = planned(small(1, T1, 1.0, 1900.0), small(2, T1, 8.0, 1900.0))
    result = attach_new_devices(grown(ctx, small(3, T1, 7.5)), plan, ["dev-003"])
    assert owner(result.payload, "dev-003").circuit_id == owner(plan, "dev-002").circuit_id
    assert result.created == [] and result.payload.unassigned_device_ids == []


def test_full_or_other_storey_opens_a_new_circuit_without_renumbering():
    ctx, plan = planned(small(1, T1, 1.0, 1950.0))
    bigger = grown(ctx, small(2, T1, 1.5), small(3, T2, 1.0))
    result = attach_new_devices(bigger, plan, ["dev-002", "dev-003"])
    before = {c.circuit_id: (c.number, c.name) for c in plan.circuits}
    after = {c.circuit_id: (c.number, c.name) for c in result.payload.circuits}
    assert before.items() <= after.items()
    assert len(result.created) == 2 and result.changed == []
    assert owner(result.payload, "dev-002") != owner(result.payload, "dev-003")
    assert owner(result.payload, "dev-003").number > max(n for n, _ in before.values())
    again = attach_new_devices(bigger, plan, ["dev-003", "dev-002"])
    assert again.payload == result.payload


def test_locked_circuit_takes_no_more_devices():
    ctx, plan = planned(small(1, T1, 1.0))
    target = owner(plan, "dev-001")
    meta = target.meta.model_copy(update={"locked_fields": ["phases"]})
    locked = plan.model_copy(
        update={
            "circuits": [
                c.model_copy(update={"meta": meta}) if c is target else c for c in plan.circuits
            ]
        }
    )
    result = attach_new_devices(grown(ctx, small(2, T1, 1.1)), locked, ["dev-002"])
    assert owner(result.payload, "dev-001").device_ids == ["dev-001"]
    assert len(result.created) == 1


def test_rcd_requirement_must_match():
    rule = RcdRule(
        rule_id="RCD-WC",
        circuit_group=None,
        space_type="wc",
        requirement="bat_buoc",
        idn_ma=10,
        rcd_type="A",
        implementation="per_circuit_rcbo",
        priority=20,
        verification_status="Cần xác minh",
    )
    ctx, plan = planned(small(1, T1, 1.0), rcd_rules=[rule])
    result = attach_new_devices(grown(ctx, small(2, T1, 1.1, space_type="wc")), plan, ["dev-002"])
    assert len(result.created) == 1 and result.changed == []


def test_follower_joins_its_leader_and_unknown_group_stays_unassigned():
    leader = small(1, T1, 1.0, dedicated_circuit=True)
    ctx, plan = planned(leader)
    new = grown(
        ctx,
        small(2, T1, 9.0, circuit_with_device_id="dev-001"),
        small(3, T1, 2.0, circuit_group=None),
    )
    result = attach_new_devices(new, plan, ["dev-002", "dev-003"])
    assert owner(result.payload, "dev-002").circuit_id == owner(plan, "dev-001").circuit_id
    assert result.payload.unassigned_device_ids == ["dev-003"]
    assert [n.entity_id for n in result.notes] == ["dev-003"]
