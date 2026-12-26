"""Phương án cho từng vấn đề (docs/agent-flow.md §5.4, M42): dời ổ cắm, tách mạch, dời tủ tầng.

Chỉ sinh thao tác dạng form giống kỹ sư bấm trên Workbench, xếp theo ước lượng. Vị trí có hợp lệ và có lợi
thật hay không do tính thử quyết định, nên ở đây không kiểm lại luật đặt thiết bị.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from contracts.common import DraftOperation, ErrorCode, Point3, Stage
from contracts.dry_run import StageOperations
from contracts.panels import Circuit
from contracts.placement import PlacedDevice
from engines.proposals.problems import Design, Problem, Thresholds, manhattan, panel_savings

MOVABLE = ("outlet",)  # đèn, công tắc, máy có vị trí theo phòng và cửa nên không tự dời
DIRECTIONS = tuple((math.cos(k * math.pi / 4), math.sin(k * math.pi / 4)) for k in range(8))
STEPS = (1.0, 0.5)  # phần của khoảng dời tối đa


@dataclass(frozen=True)
class Plan:
    summary: str
    stage: Stage
    operations: tuple[StageOperations, ...]
    estimate_m: float  # dây ước giảm, chỉ để xếp thứ tự thử


def _one(stage: Stage, operation: Mapping[str, object]) -> tuple[StageOperations, ...]:
    return (StageOperations(stage=stage, operations=[DraftOperation.model_validate(operation)]),)


def _held(device: PlacedDevice) -> bool:
    return bool({"position_m", "host_id"} & set(device.meta.locked_fields))


def move_operation(device_id: str, x_m: float, y_m: float, reason: str) -> dict[str, object]:
    return {
        "op": "set",
        "entity_type": "device",
        "entity_id": device_id,
        "path": "form",
        "value": {"x_m": round(x_m, 3), "y_m": round(y_m, 3)},
        "reason": reason,
    }


def move_outlets(design: Design, circuit: Circuit, reason: str, radius_m: float) -> list[Plan]:
    """Dời một ổ cắm về phía điểm trước và sau nó trên tuyến, trong khoảng dời cho phép."""
    start = design.panel_point(circuit.panel_id)
    stops = design.stop_points(circuit)
    if start is None:
        return []
    chain = [start, *(p for _, p in stops)]
    found = []
    for n, (device_id, at) in enumerate(stops, start=1):
        device = design.devices[device_id]
        if device.device_type not in MOVABLE or _held(device):
            continue
        near = [chain[n - 1], *chain[n + 1 : n + 2]]

        def cost(point: Point3, near: Sequence[Point3] = near) -> float:
            return sum(manhattan(point, other) for other in near)

        best: list[tuple[float, Point3]] = []
        for step in STEPS:
            for dx, dy in DIRECTIONS:
                reach = radius_m * step
                point = Point3(x=at.x + dx * reach, y=at.y + dy * reach, z=at.z)
                best.append((cost(at) - cost(point), point))
        best.sort(key=lambda b: (-round(b[0], 3), b[1].x, b[1].y))
        for saving, point in best[:2]:
            if saving > 0:
                found.append(
                    Plan(
                        summary=f"Dời {device.name or 'ổ cắm'} gần tuyến hơn",
                        stage=Stage.DEVICES,
                        operations=_one(
                            Stage.DEVICES, move_operation(device_id, point.x, point.y, reason)
                        ),
                        estimate_m=round(saving, 3),
                    )
                )
    return sorted(found, key=lambda p: -p.estimate_m)


def _bundles(design: Design, circuit: Circuit) -> list[list[str]]:
    """Nhóm không được tách: công tắc với đèn nó điều khiển, dàn nóng với dàn lạnh. Theo thứ tự đi dây."""
    order = [i for i, _ in design.stop_points(circuit)]
    order += [i for i in circuit.device_ids if i not in order]
    group = {i: i for i in order}

    def root(item: str) -> str:
        while group[item] != item:
            item = group[item]
        return item

    for item in order:
        device = design.devices.get(item)
        for other in [*device.controls_device_ids, *device.linked_device_ids] if device else []:
            if other in group:
                group[root(other)] = root(item)
    bundles: dict[str, list[str]] = {}
    for item in order:
        bundles.setdefault(root(item), []).append(item)
    return list(bundles.values())


def split_circuit(design: Design, circuit: Circuit, reason: str) -> list[Plan]:
    """Chuyển nửa xa tủ (theo công suất) sang một mạch mới cùng tủ, cùng nhóm mạch."""
    if {"device_ids", "panel_id"} & set(circuit.meta.locked_fields):
        return []
    bundles = _bundles(design, circuit)

    def load(items: Sequence[str]) -> float:
        found = [design.devices[i] for i in items if i in design.devices]
        return sum(d.p_w or 0.0 for d in found if d.requires_supply)

    live = [
        b
        for b in bundles
        if any(design.devices[i].requires_supply for i in b if i in design.devices)
    ]
    if len(live) < 2:
        return []
    total = load(circuit.device_ids)
    far: list[str] = []
    count = 0
    for bundle in reversed(live):
        half = load(far) * 2 >= total if total > 0 else count * 2 >= len(live)
        if far and (half or count == len(live) - 1):
            break
        far += bundle
        count += 1
    value = {
        "panel_id": circuit.panel_id,
        "circuit_group": circuit.circuit_group,
        "dedicated": circuit.dedicated,
        "device_ids": sorted(far, key=circuit.device_ids.index),
    }
    operation = {"op": "add", "entity_type": "circuit", "value": value, "reason": reason}
    return [
        Plan(
            summary=f"Tách {len(far)} thiết bị của mạch {circuit.name} sang một mạch mới",
            stage=Stage.PANELS,
            operations=_one(Stage.PANELS, operation),
            estimate_m=0.0,
        )
    ]


def move_panel(design: Design, panel_id: str, reason: str) -> list[Plan]:
    panel = design.panels[panel_id]
    return [
        Plan(
            summary=f"Dời tủ {panel.name} về gần tâm tải",
            stage=Stage.PANELS,
            operations=_one(
                Stage.PANELS,
                {
                    "op": "set",
                    "entity_type": "panel",
                    "entity_id": panel_id,
                    "path": "form",
                    "value": {"x_m": round(point.x, 3), "y_m": round(point.y, 3)},
                    "reason": reason,
                },
            ),
            estimate_m=saving,
        )
        for saving, point in panel_savings(design, panel)
    ]


def plans_for(design: Design, problem: Problem, limits: Thresholds) -> list[Plan]:
    """Phương án theo thứ tự nên thử."""
    reason = problem.issue.message[:500]
    if problem.panel_id is not None:
        found = move_panel(design, problem.panel_id, reason)
        return [p for p in found if p.estimate_m >= limits.min_cable_m]
    circuit = design.circuits[problem.circuit_id or ""]
    moves = move_outlets(design, circuit, reason, limits.move_radius_m)
    if problem.issue.code == ErrorCode.CIRCUIT_OVERLOADED:
        return split_circuit(design, circuit, reason)
    if problem.issue.code == ErrorCode.VOLTAGE_DROP_NEAR_LIMIT:
        return [*split_circuit(design, circuit, reason), *moves]
    return moves
