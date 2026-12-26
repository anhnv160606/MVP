"""Fingerprint đầu vào phụ thuộc của thực thể thiết kế (docs/architecture.md §5.3).

Mỗi loại thực thể có hàm ``*_inputs(entity, upstream)`` trả dict đầu vào; fingerprint là
``canonical_hash`` của dict đó. Thực thể có fingerprint mới bằng ``meta.inputs_fingerprint`` được
giữ nguyên khi đối soát. Stage ``panels``:

| Thực thể | Đầu vào |
|---|---|
| ``Circuit`` | tập ``device_ids``; mỗi device: ``load_class_id``, ``terminal_class_id``, ``p_w``,
  ``power_factor``, ``phases_required``, ``space_id``, ``storey_id`` |
| ``Feeder`` | ``p_demand_w``, ``phases`` của **mọi** mạch phía dưới (tủ con và các tủ sau nó) |
| ``RcdGroup`` | ``circuit_ids``, ``kind`` + ``space_type`` của các mạch |
| ``Panel`` (vị trí) | tâm tải các mạch tủ phục vụ (làm tròn 0,1 m), ``model_revision``, ``envelope_m`` |
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from contracts.common import canonical_hash
from contracts.panels import Circuit, Feeder, LoadDevice, Panel, PanelPlanPayload, RcdGroup

LOAD_CENTER_ROUND_M = 1  # số chữ số thập phân: 0,1 m (§5.3)
DEVICE_FIELDS = (
    "load_class_id",
    "terminal_class_id",
    "p_w",
    "power_factor",
    "phases_required",
    "space_id",
    "storey_id",
)


def fingerprint(inputs: Mapping[str, Any]) -> str:
    return canonical_hash(dict(inputs))


def _device(device_id: str, devices: Mapping[str, LoadDevice]) -> dict[str, Any]:
    device = devices.get(device_id)
    if device is None:
        return {"device_id": device_id, "missing": True}
    data = device.model_dump(mode="json")
    return {"device_id": device_id, **{f: data[f] for f in DEVICE_FIELDS}}


def circuit_inputs(circuit: Circuit, devices: Mapping[str, LoadDevice]) -> dict[str, Any]:
    ids = sorted(circuit.device_ids)
    return {"entity": "circuit", "device_ids": ids, "devices": [_device(i, devices) for i in ids]}


def panels_below(panel_id: str, feeders: Sequence[Feeder]) -> set[str]:
    """Tủ ``panel_id`` và mọi tủ nhận điện qua nó."""
    found, queue = {panel_id}, [panel_id]
    while queue:
        current = queue.pop()
        for feeder in feeders:
            child = feeder.downstream_panel_id
            if feeder.upstream_panel_id == current and child not in found:
                found.add(child)
                queue.append(child)
    return found


def feeder_inputs(
    feeder: Feeder, circuits: Sequence[Circuit], feeders: Sequence[Feeder]
) -> dict[str, Any]:
    below = panels_below(feeder.downstream_panel_id, feeders)
    children = sorted(
        (c for c in circuits if c.panel_id in below),
        key=lambda c: c.circuit_id,
    )
    return {
        "entity": "feeder",
        "circuits": [
            {"circuit_id": c.circuit_id, "p_demand_w": c.p_demand_w, "phases": sorted(c.phases)}
            for c in children
        ],
    }


def rcd_group_inputs(
    group: RcdGroup, circuits: Sequence[Circuit], devices: Mapping[str, LoadDevice]
) -> dict[str, Any]:
    by_id = {c.circuit_id: c for c in circuits}
    items = []
    for circuit_id in sorted(group.circuit_ids):
        circuit = by_id.get(circuit_id)
        if circuit is None:
            items.append({"circuit_id": circuit_id, "missing": True})
            continue
        space_types = sorted(
            {str(devices[i].space_type) for i in circuit.device_ids if i in devices}
        )
        items.append({"circuit_id": circuit_id, "kind": circuit.kind, "space_types": space_types})
    return {"entity": "rcd_group", "circuits": items}


def load_center(
    panel_id: str, circuits: Sequence[Circuit], devices: Mapping[str, LoadDevice]
) -> list[float] | None:
    """Tâm tải (trọng số ``p_w``, thiếu thì 1) các thiết bị trong mạch của tủ, làm tròn 0,1 m."""
    points: list[tuple[float, float, float, float]] = []
    for circuit in circuits:
        if circuit.panel_id != panel_id:
            continue
        for device_id in circuit.device_ids:
            device = devices.get(device_id)
            if device is None or not device.requires_supply:
                continue
            weight = device.p_w if device.p_w else 1.0
            p = device.position_m
            points.append((p.x, p.y, p.z, weight))
    total = sum(w for *_, w in points)
    if not points or total <= 0:
        return None
    return [
        round(sum(pt[axis] * pt[3] for pt in points) / total, LOAD_CENTER_ROUND_M)
        for axis in range(3)
    ]


def panel_inputs(
    panel: Panel,
    circuits: Sequence[Circuit],
    devices: Mapping[str, LoadDevice],
    model_revision: str,
) -> dict[str, Any]:
    return {
        "entity": "panel.location",
        "load_center_m": load_center(panel.panel_id, circuits, devices),
        "model_revision": model_revision,
        "envelope_m": panel.envelope_m.model_dump(mode="json"),
    }


def plan_fingerprints(
    payload: PanelPlanPayload, devices: Sequence[LoadDevice], model_revision: str
) -> dict[tuple[str, str], str]:
    """Fingerprint mọi thực thể của payload panels, khóa ``(section, id)``."""
    by_id = {d.device_id: d for d in devices}
    result: dict[tuple[str, str], str] = {}
    for circuit in payload.circuits:
        result[("circuits", circuit.circuit_id)] = fingerprint(circuit_inputs(circuit, by_id))
    for feeder in payload.feeders:
        result[("feeders", feeder.feeder_id)] = fingerprint(
            feeder_inputs(feeder, payload.circuits, payload.feeders)
        )
    for group in payload.rcd_groups:
        result[("rcd_groups", group.rcd_group_id)] = fingerprint(
            rcd_group_inputs(group, payload.circuits, by_id)
        )
    for panel in payload.panels:
        result[("panels", panel.panel_id)] = fingerprint(
            panel_inputs(panel, payload.circuits, by_id, model_revision)
        )
    return result
