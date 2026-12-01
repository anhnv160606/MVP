"""Phụ tải sơ bộ theo phạm vi (docs/architecture.md §10.3 ``calc_preliminary_load``).

Engine thuần. Công suất lấy từ thiết bị đã đặt (``p_w``), hệ số nhu cầu từ ``LoadClass`` của
snapshot playbook. Thiếu số liệu → tổng tương ứng là ``None`` và liệt kê trong ``unknown_loads``
(không điền mặc định).
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import JsonValue

from contracts.common import MissingData
from contracts.placement import PlacedDevice, PreliminaryLoadOutput
from contracts.playbook import LoadClass


def _in_scope(device: PlacedDevice, scope_type: str, scope_id: str | None) -> bool:
    if scope_type == "building":
        return True
    if scope_type == "room":
        return device.space_id == scope_id
    if scope_type == "floor":
        return device.storey_id == scope_id
    raise ValueError("Phạm vi 'zone' chưa được định nghĩa trong payload devices")


def preliminary_load(
    devices: Sequence[PlacedDevice],
    load_classes: Sequence[LoadClass],
    scope_type: str,
    scope_id: str | None,
) -> PreliminaryLoadOutput:
    if scope_type != "building" and not scope_id:
        raise ValueError("scope_id bắt buộc với phạm vi room/floor")
    classes = {c.load_class_id: c for c in load_classes}
    unknowns: list[MissingData] = []
    groups: dict[str, dict[str, float | int | None]] = {}
    installed: float | None = 0.0
    demand: float | None = 0.0
    apparent: float | None = 0.0
    for device in sorted(devices, key=lambda d: d.device_id):
        if not device.requires_supply or not _in_scope(device, scope_type, scope_id):
            continue
        key = device.load_class_id or "unclassified"
        group = groups.setdefault(key, {"count": 0, "p_installed_w": 0.0})
        group["count"] = int(group["count"] or 0) + 1
        if device.p_w is None:
            unknowns.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="p_w",
                    source="questionnaire",
                    reason="Thiết bị chưa có công suất đặt",
                )
            )
            installed = demand = apparent = None
            group["p_installed_w"] = None
            continue
        if group["p_installed_w"] is not None:
            group["p_installed_w"] = float(group["p_installed_w"]) + device.p_w
        if installed is not None:
            installed += device.p_w
        load = classes.get(device.load_class_id or "")
        factor = load.demand_factor if load else None
        if factor is None:
            unknowns.append(
                MissingData(
                    entity_type="load_class",
                    entity_id=device.load_class_id,
                    field="demand_factor",
                    source="playbook",
                    reason="Lớp phụ tải chưa có hệ số nhu cầu trong playbook",
                )
            )
            demand = apparent = None
            continue
        if demand is not None:
            demand += device.p_w * factor
        pf = (
            device.power_factor
            if device.power_factor is not None
            else (load.power_factor if load else None)
        )
        if pf is None:
            unknowns.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="power_factor",
                    source="playbook",
                    reason="Thiếu hệ số công suất",
                )
            )
            apparent = None
        elif apparent is not None:
            apparent += device.p_w * factor / pf
    unique: dict[tuple[str | None, str], MissingData] = {}
    for item in unknowns:
        unique.setdefault((item.entity_id, item.field), item)
    by_class: list[dict[str, JsonValue]] = [
        {"load_class_id": key, **values} for key, values in sorted(groups.items())
    ]
    return PreliminaryLoadOutput(
        scope_type=scope_type,
        scope_id=scope_id,
        p_installed_w=installed,
        p_demand_w=demand,
        s_demand_va=apparent,
        by_load_class=by_class,
        unknown_loads=list(unique.values()),
    )
