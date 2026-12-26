"""F018 — fingerprint đầu vào phụ thuộc (§5.3) và ChangeSet devices (§5.4 bước 2)."""

from __future__ import annotations

from contracts.common import Point3
from contracts.panels import PanelPlanPayload
from engines.reconcile.changeset import device_changeset
from engines.reconcile.fingerprint import (
    circuit_inputs,
    feeder_inputs,
    fingerprint,
    load_center,
    panel_inputs,
    plan_fingerprints,
)
from tests.unit.engines.panel_context import circuit, default_devices, feeder, panel


def by_id(devices):
    return {d.device_id: d for d in devices}


def test_circuit_fingerprint_ignores_position_and_order():
    devices = default_devices()
    c = circuit(1, device_ids=("dev-001", "dev-003"))
    moved = [
        d.model_copy(update={"position_m": Point3(x=9.0, y=9.0, z=d.position_m.z)}) for d in devices
    ]
    reordered = c.model_copy(update={"device_ids": ["dev-003", "dev-001"]})
    base = fingerprint(circuit_inputs(c, by_id(devices)))
    assert base == fingerprint(circuit_inputs(c, by_id(moved)))
    assert base == fingerprint(circuit_inputs(reordered, by_id(devices)))


def test_circuit_fingerprint_changes_with_device_power_or_removal():
    devices = default_devices()
    c = circuit(1, device_ids=("dev-001", "dev-003"))
    base = fingerprint(circuit_inputs(c, by_id(devices)))
    stronger = [
        d.model_copy(update={"p_w": 2000.0}) if d.device_id == "dev-001" else d for d in devices
    ]
    assert fingerprint(circuit_inputs(c, by_id(stronger))) != base
    removed = [d for d in devices if d.device_id != "dev-003"]
    assert circuit_inputs(c, by_id(removed))["devices"][1] == {
        "device_id": "dev-003",
        "missing": True,
    }
    assert fingerprint(circuit_inputs(c, by_id(removed))) != base


def test_feeder_fingerprint_depends_on_child_circuit_demand_only():
    f = feeder("P2", "P")
    child = circuit(1, panel_id="P2", p_demand=500.0)
    other = circuit(2, panel_id="P", p_demand=100.0)

    def of(*circuits, feeders=(f,)):
        return fingerprint(feeder_inputs(f, circuits, feeders))

    base = of(child, other)
    assert base == of(child, other.model_copy(update={"p_demand_w": 999.0}))
    assert base != of(child.model_copy(update={"p_demand_w": 600.0}), other)
    # M35: mạch của tủ cháu cũng là tải của feeder này; vòng lặp trong cây tủ không làm treo.
    chain = (f, feeder("P3", "P2"), feeder("P2", "P3"))
    grandchild = circuit(3, panel_id="P3", p_demand=200.0)
    deep = of(child, grandchild, feeders=chain)
    assert deep != of(child, grandchild.model_copy(update={"p_demand_w": 300.0}), feeders=chain)


def test_panel_load_center_rounded_to_decimetre():
    devices = default_devices()
    c = circuit(1, device_ids=("dev-001",))
    nudged = [
        d.model_copy(update={"position_m": Point3(x=0.04, y=0.0, z=d.position_m.z)})
        if d.device_id == "dev-001"
        else d
        for d in devices
    ]
    assert load_center("P", [c], by_id(devices)) == load_center("P", [c], by_id(nudged))
    p = panel("P")
    far = [
        d.model_copy(update={"position_m": Point3(x=1.0, y=0.0, z=d.position_m.z)})
        if d.device_id == "dev-001"
        else d
        for d in devices
    ]
    assert fingerprint(panel_inputs(p, [c], by_id(devices), "m")) != fingerprint(
        panel_inputs(p, [c], by_id(far), "m")
    )


def test_plan_fingerprints_cover_every_entity():
    payload = PanelPlanPayload(
        context_id="ctx-1",
        topology_mode="centralized",
        supply_profile_id="NC-1P",
        panels=[panel("P")],
        feeders=[feeder("P")],
        circuits=[circuit(1, device_ids=("dev-001",))],
        rcd_groups=[],
        phase_loads=[],
    )
    keys = set(plan_fingerprints(payload, default_devices(), "m"))
    assert keys == {("panels", "P"), ("feeders", "f-P"), ("circuits", "c-P-01")}


def test_device_changeset_added_removed_modified():
    old = default_devices()
    new = [d for d in old if d.device_id != "dev-002"]
    new = [d.model_copy(update={"p_w": 1500.0}) if d.device_id == "dev-001" else d for d in new]
    new.append(old[0].model_copy(update={"device_id": "dev-099"}))
    changes = device_changeset(old, new)
    assert changes.added == ["dev-099"] and changes.removed == ["dev-002"]
    assert [(m.entity_id, m.fields) for m in changes.modified] == [("dev-001", ["p_w"])]
    assert device_changeset(old, old).is_empty
