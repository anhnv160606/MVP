"""Đưa thiết bị mới vào mạch khi ``devices`` được duyệt lại (§11.1, M20). Engine thuần, tất định.

Mạch nhận thêm phải cùng tầng, cùng nhóm, cùng yêu cầu RCD, còn chỗ và không có trường khóa; chọn mạch gần
nhất. Không có thì mở mạch mới trong tủ đang cấp cho tầng đó. Mạch cũ không bị đánh số lại.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from contracts.common import Severity
from contracts.panels import (
    Circuit,
    LoadDevice,
    Panel,
    PanelDesignContext,
    PanelEngineNote,
    PanelPlanPayload,
)
from contracts.reconcile import ReconcileEntity
from engines.circuits.split import (
    CircuitDraft,
    SharedKey,
    Unit,
    classify_devices,
    fits,
    rcd_key,
    shared_drafts,
)
from engines.location.panel_location import StoreyGeometry
from engines.panels.assign import make_circuit
from engines.panels.plan import start_point
from engines.panels.pool import is_kept
from engines.reconcile.merge import PanelReconcile


@dataclass
class Attached:
    payload: PanelPlanPayload
    changed: list[str] = field(default_factory=list)  # circuit_id nhận thêm thiết bị
    created: list[str] = field(default_factory=list)  # circuit_id mở mới
    panel_ids: set[str] = field(default_factory=set)
    notes: list[PanelEngineNote] = field(default_factory=list)


def panel_for_storey(
    context: PanelDesignContext, payload: PanelPlanPayload, storey_id: str
) -> Panel:
    """Tủ đang cấp nhiều mạch nhất cho tầng; chưa có thì tủ tầng, rồi tủ tổng."""
    storey_of = {d.device_id: d.storey_id for d in context.devices}
    served: dict[str, int] = {}
    for circuit in payload.circuits:
        if any(storey_of.get(i) == storey_id for i in circuit.device_ids):
            served[circuit.panel_id] = served.get(circuit.panel_id, 0) + 1
    return min(
        (p for p in payload.panels if p.role != "sub"),
        key=lambda p: (
            -served.get(p.panel_id, 0),
            p.storey_id != storey_id or p.role != "storey",
            p.role != "main",
            p.panel_id,
        ),
    )


def attach_new_devices(
    context: PanelDesignContext,
    payload: PanelPlanPayload,
    device_ids: Sequence[str],
    geometry_of: Callable[[str], StoreyGeometry | None] = lambda _: None,
) -> Attached:
    devices = {d.device_id: d for d in context.devices}
    wanted = [devices[i] for i in sorted(set(device_ids)) if i in devices]
    circuits = {c.circuit_id: c for c in payload.circuits}
    rules = {r.circuit_group: r for r in context.circuit_rules}
    circuit_of = {i: c.circuit_id for c in payload.circuits for i in c.device_ids}
    result = Attached(payload)
    changed: set[str] = set()

    def members(circuit: Circuit) -> list[LoadDevice]:
        found = [devices[i] for i in circuit.device_ids if i in devices]
        return [d for d in found if d.requires_supply]

    def join(circuit: Circuit, unit: Unit) -> None:
        ids = [d.device_id for d in unit]
        circuits[circuit.circuit_id] = circuit.model_copy(
            update={"device_ids": [*circuit.device_ids, *ids]}
        )
        changed.add(circuit.circuit_id)
        circuit_of.update(dict.fromkeys(ids, circuit.circuit_id))

    # Dàn nóng/dàn lạnh mới đi theo mạch của máy dẫn đã có mạch.
    rest = []
    for device in wanted:
        leader = circuits.get(circuit_of.get(device.circuit_with_device_id or "", ""))
        if leader is not None and not is_kept(leader.meta):
            join(leader, [device])
        else:
            rest.append(device)

    found = classify_devices(context, rest)
    result.notes += found.notes
    overflow: dict[SharedKey, list[Unit]] = {}
    for key in sorted(found.shared, key=SharedKey.sort_key):
        for unit in sorted(found.shared[key], key=lambda u: u[0].device_id):
            here = unit[0].position_m
            options = []
            for circuit in circuits.values():
                loads = members(circuit)
                if (
                    not loads
                    or circuit.dedicated
                    or is_kept(circuit.meta)
                    or circuit.circuit_group != key.circuit_group
                    or {d.storey_id for d in loads} != {key.storey_id}
                    or {rcd_key(context, d) for d in loads} != {key.rcd}
                    or not fits(rules[key.circuit_group], [*loads, *unit])
                ):
                    continue
                distance = min(
                    math.hypot(here.x - d.position_m.x, here.y - d.position_m.y) for d in loads
                )
                options.append((round(distance, 6), circuit.circuit_id))
            if options:
                join(circuits[min(options)[1]], unit)
            else:
                overflow.setdefault(key, []).append(unit)

    main = next(p for p in payload.panels if p.role == "main")
    starts = {}
    for storey_id in sorted({k.storey_id for k in overflow}):
        if main.location is None:
            first = next(k for k in overflow if k.storey_id == storey_id)
            p = overflow[first][0][0].position_m
            starts[storey_id] = (p.x, p.y)
        else:
            starts[storey_id] = start_point(main, storey_id, geometry_of(storey_id))
    opened, notes = shared_drafts(context, overflow, starts)
    result.notes += notes
    for draft in [*found.dedicated, *opened]:
        new = _open(context, payload, list(circuits.values()), draft)
        circuits[new.circuit_id] = new
        result.created.append(new.circuit_id)
    result.changed = sorted(changed)
    result.panel_ids = {circuits[i].panel_id for i in [*result.changed, *result.created]}
    assigned = {i for c in circuits.values() for i in c.device_ids}
    result.payload = payload.model_copy(
        update={
            "circuits": list(circuits.values()),
            "unassigned_device_ids": sorted(
                d.device_id
                for d in context.devices
                if d.requires_supply and d.device_id not in assigned
            ),
        }
    )
    return result


def _open(
    context: PanelDesignContext,
    payload: PanelPlanPayload,
    circuits: Sequence[Circuit],
    draft: CircuitDraft,
) -> Circuit:
    panel = panel_for_storey(context, payload, draft.storey_id)
    number = 1 + max((c.number for c in circuits if c.panel_id == panel.panel_id), default=0)
    return make_circuit(context, panel, draft, number)


def attach_to_reconcile(
    context: PanelDesignContext,
    result: PanelReconcile,
    geometry_of: Callable[[str], StoreyGeometry | None] = lambda _: None,
) -> PanelReconcile:
    """Gán thiết bị còn thiếu mạch của một lượt đối soát và cập nhật báo cáo."""
    if not result.payload.unassigned_device_ids:
        return result
    attached = attach_new_devices(
        context, result.payload, result.payload.unassigned_device_ids, geometry_of
    )
    left = set(attached.payload.unassigned_device_ids)
    changed = set(attached.changed)
    entities = [
        e
        if e.entity_type != "circuit" or e.entity_id not in changed
        else ReconcileEntity(
            entity_type="circuit",
            entity_id=e.entity_id,
            status="affected",
            reason="nhận thêm thiết bị mới",
        )
        for e in result.report.entities
    ]
    entities += [
        ReconcileEntity(
            entity_type="circuit", entity_id=i, status="new", reason="mở mạch cho thiết bị mới"
        )
        for i in attached.created
    ]
    notes = [
        *(n for n in result.payload.engine_notes if n.severity != Severity.ERROR),
        *attached.notes,
    ]
    return PanelReconcile(
        payload=attached.payload.model_copy(update={"engine_notes": notes}),
        report=result.report.model_copy(
            update={"entities": entities, "unassigned_ids": sorted(left)}
        ),
        affected_panel_ids=result.affected_panel_ids | attached.panel_ids,
        removed_reasons=result.removed_reasons,
    )
