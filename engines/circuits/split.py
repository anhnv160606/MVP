"""Chia mạch trong từng tầng (docs/architecture.md §11.1 bước 3–5, M20). Engine thuần, tất định.

``classify_devices`` tách mạch riêng và gom phần còn lại theo (tầng, nhóm mạch, yêu cầu RCD của phòng);
``order_rooms`` xếp phòng theo kiểu phòng gần nhất chưa đi; ``split_shared`` cắt chuỗi phòng thành ít
mạch nhất rồi tải đều nhất.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from contracts.common import ErrorCode, MissingData, Severity
from contracts.panels import CircuitKind, LoadDevice, PanelDesignContext, PanelEngineNote
from contracts.playbook import CircuitRule
from engines.circuits.rcd_groups import best_rcd_rule

Vec = tuple[float, float]
Unit = list[LoadDevice]  # thiết bị dẫn mạch + thiết bị bắt buộc đi chung (dàn nóng/dàn lạnh)
# (IΔn, loại RCD, cách thực hiện) của quy tắc bắt buộc; None = không bắt buộc RCD.
RcdKey = tuple[int | None, str | None, str] | None
KIND_ORDER: dict[str, int] = {"lighting": 0, "socket": 1, "dedicated": 2, "spare": 3}


@dataclass
class CircuitDraft:
    """Mạch chưa gán tủ."""

    storey_id: str
    rule: CircuitRule
    dedicated: bool
    devices: list[LoadDevice]
    room_label: str | None = None  # loại phòng có quy tắc RCD riêng, ví dụ "Nhà vệ sinh"
    index: int = 0

    @property
    def kind(self) -> CircuitKind:
        return "dedicated" if self.dedicated else self.rule.kind

    @property
    def three_phase(self) -> bool:
        return any(d.phases_required == 3 for d in self.devices)


@dataclass(frozen=True)
class SharedKey:
    storey_id: str
    circuit_group: str
    rcd: RcdKey

    def sort_key(self) -> tuple[str, str, str]:
        return self.storey_id, self.circuit_group, str(self.rcd)


@dataclass
class Classified:
    dedicated: list[CircuitDraft] = field(default_factory=list)
    shared: dict[SharedKey, list[Unit]] = field(default_factory=dict)
    unassigned: list[str] = field(default_factory=list)
    notes: list[PanelEngineNote] = field(default_factory=list)
    missing: list[MissingData] = field(default_factory=list)


def rcd_key(context: PanelDesignContext, device: LoadDevice) -> RcdKey:
    rule = best_rcd_rule(
        context.rcd_rules,
        device.circuit_group or "",
        device.space_type,
        context.supply.earthing_system,
    )
    if rule is None or rule.requirement != "bat_buoc":
        return None
    return rule.idn_ma, rule.rcd_type, rule.implementation


def _room_label(context: PanelDesignContext, devices: Sequence[LoadDevice]) -> str | None:
    labels = set()
    for device in devices:
        rule = best_rcd_rule(
            context.rcd_rules,
            device.circuit_group or "",
            device.space_type,
            context.supply.earthing_system,
        )
        bound = rule is not None and rule.requirement == "bat_buoc"
        labels.add(rule.space_type if bound and rule is not None else None)
    label = labels.pop() if len(labels) == 1 else None
    return context.space_labels.get(label, label) if label else None


def classify_devices(context: PanelDesignContext, devices: Sequence[LoadDevice]) -> Classified:
    """Mạch riêng khi playbook yêu cầu, thiết bị có cờ mạch riêng hoặc cần 3 pha; còn lại là mạch chung."""
    rules = {r.circuit_group: r for r in context.circuit_rules}
    storeys = {s.storey_id for s in context.storeys}
    result = Classified()

    def reject(device: LoadDevice, code: ErrorCode, message: str) -> None:
        result.unassigned.append(device.device_id)
        result.notes.append(
            PanelEngineNote(
                code=code,
                severity=Severity.ERROR,
                entity_type="device",
                entity_id=device.device_id,
                message=message,
            )
        )

    valid: dict[str, LoadDevice] = {}
    for device in sorted(devices, key=lambda d: d.device_id):
        group = device.circuit_group
        if group is None:
            reject(
                device,
                ErrorCode.PLAYBOOK_MISSING_DATA,
                "Thiết bị chưa có nhóm mạch nên chưa được gán mạch",
            )
        elif group not in rules:
            reject(
                device,
                ErrorCode.PLAYBOOK_MISSING_DATA,
                f"Nhóm mạch '{group}' chưa có quy tắc phân mạch nên thiết bị chưa được gán",
            )
        elif device.storey_id not in storeys:
            reject(device, ErrorCode.GEOMETRY_MISSING, "Thiết bị thuộc tầng không có trong model")
        elif device.phases_required == 3 and context.supply.phases != 3:
            reject(device, ErrorCode.DEVICE_UNASSIGNED, "Thiết bị 3 pha nhưng nguồn chỉ có 1 pha")
        else:
            valid[device.device_id] = device
            if device.p_w is None:
                result.missing.append(
                    MissingData(
                        entity_type="device",
                        entity_id=device.device_id,
                        field="p_w",
                        source="upstream",
                        reason="Thiết bị chưa có công suất đặt; không tính vào giới hạn max_p_w",
                    )
                )

    followers: dict[str, list[LoadDevice]] = {}
    for device in valid.values():
        if device.circuit_with_device_id in valid:
            followers.setdefault(str(device.circuit_with_device_id), []).append(device)
    for device in valid.values():
        if device.circuit_with_device_id in valid:
            continue
        rule = rules[str(device.circuit_group)]
        unit = [device, *followers.get(device.device_id, ())]
        if device.dedicated_circuit or rule.dedicated or any(d.phases_required == 3 for d in unit):
            result.dedicated.append(CircuitDraft(device.storey_id, rule, True, unit))
        else:
            key = SharedKey(device.storey_id, rule.circuit_group, rcd_key(context, device))
            result.shared.setdefault(key, []).append(unit)
    return result


# --- thứ tự phòng ------------------------------------------------------------------------------


def _centre(units: Sequence[Unit]) -> Vec:
    points = [unit[0].position_m for unit in units]
    return sum(p.x for p in points) / len(points), sum(p.y for p in points) / len(points)


def _nearest_chain(centres: Mapping[str, Vec], start: Vec) -> list[str]:
    """Luôn đi tới điểm gần nhất chưa đi; bằng nhau thì theo id."""
    left, here, order = dict(centres), start, []
    while left:
        key = min(
            left,
            key=lambda k: (round(math.hypot(left[k][0] - here[0], left[k][1] - here[1]), 6), k),
        )
        here = left.pop(key)
        order.append(key)
    return order


def order_rooms(units: Sequence[Unit], start: Vec) -> list[list[Unit]]:
    """Phòng theo thứ tự "gần nhất chưa đi" từ ``start``; trong phòng cũng xếp như vậy."""
    rooms: dict[str, list[Unit]] = {}
    for unit in units:
        rooms.setdefault(unit[0].space_id, []).append(unit)
    ordered = []
    here = start
    for space_id in _nearest_chain({k: _centre(v) for k, v in rooms.items()}, start):
        by_id = {u[0].device_id: u for u in rooms[space_id]}
        chain = _nearest_chain({k: _centre([u]) for k, u in by_id.items()}, here)
        ordered.append([by_id[k] for k in chain])
        here = _centre([by_id[chain[-1]]])
    return ordered


# --- cắt mạch chung -----------------------------------------------------------------------------


def fits(rule: CircuitRule, devices: Sequence[LoadDevice]) -> bool:
    if rule.max_points is not None and len(devices) > rule.max_points:
        return False
    return rule.max_p_w is None or power_w(devices) <= rule.max_p_w + 1e-9


def power_w(devices: Sequence[LoadDevice]) -> float:
    return sum(d.p_w for d in devices if d.p_w is not None)


def _best_cut(rule: CircuitRule, blocks: Sequence[list[LoadDevice]]) -> list[list[LoadDevice]]:
    """Mọi cách cắt chuỗi ``blocks`` liền kề: ít mạch nhất, rồi tổng bình phương tải nhỏ nhất (tải đều
    nhất). Đo tải bằng W khi mọi thiết bị có công suất, ngược lại bằng số điểm. Một khối tự vượt giới hạn
    vẫn được một mạch riêng."""
    known = all(d.p_w is not None for block in blocks for d in block)

    def cost(segment: list[LoadDevice]) -> tuple[int, int, int]:
        milliwatts = round(power_w(segment) * 1000) if known else 0
        return 1, milliwatts**2, len(segment) ** 2

    best: list[tuple[tuple[int, int, int], int]] = [((0, 0, 0), 0)]
    for end in range(1, len(blocks) + 1):
        options = []
        segment: list[LoadDevice] = []
        for begin in range(end - 1, -1, -1):
            segment = blocks[begin] + segment
            if begin < end - 1 and not fits(rule, segment):
                break
            a, b = best[begin][0], cost(segment)
            options.append(((a[0] + b[0], a[1] + b[1], a[2] + b[2]), begin))
        best.append(min(options))
    cuts, end = [], len(blocks)
    while end:
        begin = best[end][1]
        cuts.append([d for block in blocks[begin:end] for d in block])
        end = begin
    return cuts[::-1]


def split_shared(rule: CircuitRule, rooms: Sequence[Sequence[Unit]]) -> list[list[LoadDevice]]:
    """Cắt chuỗi phòng đã xếp thành các mạch. Phòng tự vượt giới hạn được cắt riêng trước."""
    blocks: list[list[LoadDevice]] = []
    for room in rooms:
        whole = [d for unit in room for d in unit]
        blocks += [whole] if fits(rule, whole) else _best_cut(rule, [list(u) for u in room])
    return _best_cut(rule, blocks)


def shared_drafts(
    context: PanelDesignContext, shared: Mapping[SharedKey, list[Unit]], starts: Mapping[str, Vec]
) -> tuple[list[CircuitDraft], list[PanelEngineNote]]:
    rules = {r.circuit_group: r for r in context.circuit_rules}
    drafts: list[CircuitDraft] = []
    notes: list[PanelEngineNote] = []
    for key in sorted(shared, key=SharedKey.sort_key):
        rule = rules[key.circuit_group]
        chunks = split_shared(rule, order_rooms(shared[key], starts[key.storey_id]))
        for index, chunk in enumerate(chunks):
            drafts.append(
                CircuitDraft(key.storey_id, rule, False, chunk, _room_label(context, chunk), index)
            )
            if not fits(rule, chunk):
                notes.append(
                    PanelEngineNote(
                        code=ErrorCode.CIRCUIT_OVERLOADED,
                        entity_type="device",
                        entity_id=chunk[0].device_id,
                        message=(
                            f"Thiết bị {power_w(chunk):g} W tự nó đã vượt giới hạn của nhóm mạch "
                            f"'{rule.circuit_group}'; nên có mạch riêng"
                        ),
                    )
                )
    return drafts, notes
