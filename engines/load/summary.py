"""Tổng hợp tải Phase 2 (docs/architecture.md §11.4 ``panel_get_load_summary``).

Engine thuần, tất định. Hệ số nhu cầu lấy từ ``CircuitRule.demand_factor`` (quy_tac_phan_mach)
theo ``circuit_group`` của thiết bị; hệ số công suất từ thiết bị, nếu thiếu thì
``CircuitRule.default_power_factor``. Thiếu ``p_w`` hoặc ``demand_factor`` → tổng tương ứng là
``None`` và ghi ``missing_data``; **không** gán 1,0 mặc định.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from contracts.common import MissingData, Point3
from contracts.panels import (
    GroupBy,
    LoadBucket,
    LoadCenter,
    LoadDevice,
    LoadSummaryOutput,
    PanelDesignContext,
)
from contracts.playbook import CircuitRule, SupplyProfile

_KEY_NAMES: dict[str, str] = {
    "storey": "storey_id",
    "space": "space_id",
    "circuit_group": "circuit_group",
    "load_class": "load_class_id",
}
_UNSET = "(không xác định)"


@dataclass(frozen=True)
class DeviceLoad:
    """Tải tính toán của một thiết bị; ``None`` = thiếu số liệu."""

    device: LoadDevice
    p_installed_w: float | None
    demand_factor: float | None
    p_demand_w: float | None
    power_factor: float | None
    s_demand_va: float | None

    @property
    def center_weight_w(self) -> float | None:
        """Trọng số tâm tải: Ptt, thiếu Ptt thì Pb (§11.4)."""
        return self.p_demand_w if self.p_demand_w is not None else self.p_installed_w


def supply_devices(devices: Iterable[LoadDevice]) -> list[LoadDevice]:
    """Thiết bị tiêu thụ (bỏ công tắc), sắp theo ``device_id`` để tất định."""
    return sorted((d for d in devices if d.requires_supply), key=lambda d: d.device_id)


def device_loads(
    devices: Iterable[LoadDevice], circuit_rules: Sequence[CircuitRule]
) -> tuple[list[DeviceLoad], list[MissingData]]:
    rules = {r.circuit_group: r for r in circuit_rules}
    loads: list[DeviceLoad] = []
    missing: list[MissingData] = []
    for device in supply_devices(devices):
        rule = rules.get(device.circuit_group or "")
        if device.p_w is None:
            missing.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="p_w",
                    source="upstream",
                    reason="Thiết bị chưa có công suất đặt",
                )
            )
        factor = rule.demand_factor if rule else None
        if factor is None:
            missing.append(
                MissingData(
                    entity_type="circuit_rule",
                    entity_id=device.circuit_group,
                    field="demand_factor",
                    source="playbook",
                    reason=(
                        "quy_tac_phan_mach chưa có hệ số nhu cầu cho nhóm mạch này"
                        if rule
                        else "Không có quy_tac_phan_mach cho nhóm mạch của thiết bị"
                    ),
                )
            )
        pf = device.power_factor
        if pf is None and rule is not None:
            pf = rule.default_power_factor
        p_demand = device.p_w * factor if device.p_w is not None and factor is not None else None
        if pf is None and p_demand is not None:
            missing.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="power_factor",
                    source="playbook",
                    reason="Thiếu hệ số công suất (thiết bị và quy_tac_phan_mach)",
                )
            )
        s_demand = p_demand / pf if p_demand is not None and pf else None
        loads.append(DeviceLoad(device, device.p_w, factor, p_demand, pf, s_demand))
    return loads, dedupe_missing(missing)


def dedupe_missing(items: Iterable[MissingData]) -> list[MissingData]:
    unique: dict[tuple[str | None, str | None, str], MissingData] = {}
    for item in items:
        unique.setdefault((item.entity_type, item.entity_id, item.field), item)
    return list(unique.values())


def sum_or_none(values: Iterable[float | None]) -> float | None:
    total = 0.0
    for value in values:
        if value is None:
            return None
        total += value
    return total


def design_current_a(s_va: float | None, supply: SupplyProfile) -> float | None:
    """Ib từ công suất biểu kiến: 1 pha S/U0; 3 pha S/(√3·Un)."""
    if s_va is None:
        return None
    if supply.phases == 3:
        return s_va / (math.sqrt(3) * supply.un_v)
    return s_va / supply.u0_v


def load_center(loads: Iterable[DeviceLoad]) -> tuple[Point3, float] | None:
    """Trọng tâm có trọng số; bỏ thiết bị không có trọng số. ``None`` nếu tổng trọng số 0."""
    total = sx = sy = sz = 0.0
    for load in loads:
        weight = load.center_weight_w
        if weight is None or weight <= 0:
            continue
        p = load.device.position_m
        total += weight
        sx += p.x * weight
        sy += p.y * weight
        sz += p.z * weight
    if total <= 0:
        return None
    return Point3(x=sx / total, y=sy / total, z=sz / total), total


def _key_value(device: LoadDevice, group: str) -> str:
    value = {
        "storey": device.storey_id,
        "space": device.space_id,
        "circuit_group": device.circuit_group,
        "load_class": device.load_class_id,
    }[group]
    return value if value is not None else _UNSET


def _bucket(key: dict[str, str], loads: list[DeviceLoad]) -> LoadBucket:
    unknown = sorted(
        load.device.device_id
        for load in loads
        if load.p_installed_w is None or load.p_demand_w is None
    )
    return LoadBucket(
        key=key,
        device_count=len(loads),
        p_installed_w=sum_or_none(load.p_installed_w for load in loads),
        p_demand_w=sum_or_none(load.p_demand_w for load in loads),
        s_demand_va=sum_or_none(load.s_demand_va for load in loads),
        unknown_device_ids=unknown,
    )


def summarize_loads(
    context: PanelDesignContext, group_by: Sequence[GroupBy]
) -> tuple[LoadSummaryOutput, list[MissingData]]:
    """Tổng hợp tải theo ``group_by``. Trả (output, missing_data)."""
    groups = list(dict.fromkeys(group_by))  # bỏ trùng, giữ thứ tự
    loads, missing = device_loads(context.devices, context.circuit_rules)

    grouped: dict[tuple[str, ...], list[DeviceLoad]] = {}
    for load in loads:
        grouped.setdefault(tuple(_key_value(load.device, g) for g in groups), []).append(load)
    buckets = [
        _bucket({_KEY_NAMES[g]: value for g, value in zip(groups, key, strict=True)}, items)
        for key, items in sorted(grouped.items())
    ]

    centers: list[LoadCenter] = []
    building = load_center(loads)
    if building is not None:
        centers.append(
            LoadCenter(scope="building", scope_id=None, point_m=building[0], weight_w=building[1])
        )
    for storey in sorted(context.storeys, key=lambda s: (s.elevation_m, s.storey_id)):
        found = load_center(x for x in loads if x.device.storey_id == storey.storey_id)
        if found is not None:
            centers.append(
                LoadCenter(
                    scope="storey", scope_id=storey.storey_id, point_m=found[0], weight_w=found[1]
                )
            )

    total_p_demand = sum_or_none(load.p_demand_w for load in loads)
    total_s = sum_or_none(load.s_demand_va for load in loads)
    max_demand_kw = context.supply.max_demand_kw
    exceeds = (
        total_p_demand > max_demand_kw * 1000.0
        if total_p_demand is not None and max_demand_kw is not None
        else None
    )
    output = LoadSummaryOutput(
        total_p_installed_w=sum_or_none(load.p_installed_w for load in loads),
        total_p_demand_w=total_p_demand,
        total_ib_a=design_current_a(total_s, context.supply),
        buckets=buckets,
        load_centers=centers,
        exceeds_supply_max_demand=exceeds,
    )
    return output, missing
