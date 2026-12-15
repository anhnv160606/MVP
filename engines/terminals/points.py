"""Bộ sinh điểm chờ tất định (docs/architecture.md §10.6, F039).

* Thiết bị cần điểm chờ (``Equipment``): phần tử IFC kiến trúc khớp ``quy_tac_doi_tuong`` (từ khóa trên
  Name/ObjectType/tên kiểu) có lớp đầu cuối **có quy tắc cao độ riêng cho junction_box**, và mọi
  ``appliance`` Agent đặt.
* Điểm chờ: tường bao phòng gần thiết bị nhất (khoảng cách mặt bằng), điểm chiếu vuông góc của thiết bị
  lên đoạn tường; cao độ theo ``quy_tac_cao_do_lap_dat`` (junction_box, lớp đầu cuối).
* Kiểm tra: mỗi thiết bị cần điểm chờ có **đúng một** điểm chờ (``TERMINAL_POINT_MISSING``).

Engine thuần, không I/O; mọi số liệu từ playbook.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence

from contracts.common import ErrorCode, Issue, Point3, Severity
from contracts.placement import Equipment, PlacedDevice, TerminalPointSpec
from contracts.playbook import MountingHeightRule, ObjectRule, TerminalClass
from contracts.project import SpaceGeometry
from contracts.questionnaire import InventoryElement
from engines.textmatch import matches_any
from engines.validation.placements import reference_z, select_mounting_rule

TERMINAL_POINT_TYPE = "junction_box"
TERMINAL_PROPERTY = "terminal_point"  # properties[...] = {"serves": id, "source": "ifc"|"agent"}
ROUND_M = 3


def point_key(equipment_id: str) -> str:
    return f"tp-{equipment_id}"


def eligible_terminal_classes(rules: Iterable[MountingHeightRule]) -> set[str]:
    return {
        r.terminal_class_id
        for r in rules
        if r.device_type == TERMINAL_POINT_TYPE and r.terminal_class_id is not None
    }


def match_ifc_equipment(
    elements: Sequence[tuple[InventoryElement, Point3 | None]],
    object_rules: Sequence[ObjectRule],
    mounting_rules: Sequence[MountingHeightRule],
) -> list[Equipment]:
    """Phần tử IFC (có phòng và điểm đặt) khớp quy tắc nhận diện có lớp đầu cuối đủ điều kiện.
    Quy tắc xét theo ``rule_id``; phần tử khớp quy tắc đầu tiên."""
    eligible = eligible_terminal_classes(mounting_rules)
    rules = sorted(
        (r for r in object_rules if r.terminal_class_id in eligible), key=lambda r: r.rule_id
    )
    found: list[Equipment] = []
    for element, position in sorted(elements, key=lambda e: e[0].element_id):
        if element.space_id is None or position is None:
            continue
        texts = (element.name, element.object_type, element.type_name)
        rule = next((r for r in rules if matches_any(r.keywords, *texts)), None)
        if rule is None or rule.terminal_class_id is None:
            continue
        found.append(
            Equipment(
                equipment_id=element.element_id,
                source="ifc",
                name=element.name or element.type_name,
                space_id=element.space_id,
                position=position,
                terminal_class_id=rule.terminal_class_id,
                rule_ids=[rule.rule_id],
            )
        )
    return found


def agent_equipment(devices: Sequence[PlacedDevice]) -> tuple[list[Equipment], list[Issue]]:
    """``appliance`` Agent/kỹ sư đặt → Equipment; thiếu lớp đầu cuối → lỗi (không đoán)."""
    found: list[Equipment] = []
    issues: list[Issue] = []
    for device in sorted(devices, key=lambda d: d.device_id):
        if device.device_type != "appliance":
            continue
        if device.terminal_class_id is None:
            issues.append(
                _issue(
                    device.device_id,
                    f"{device.proposed_id}: thiết bị chưa có terminal_class_id nên không sinh được điểm chờ",
                    proposed_id=device.proposed_id,
                )
            )
            continue
        found.append(
            Equipment(
                equipment_id=device.device_id,
                source="agent",
                name=device.proposed_id,
                space_id=device.space_id,
                position=device.position_m,
                terminal_class_id=device.terminal_class_id,
                requirement_id=device.requirement_id,
            )
        )
    return found, issues


def _issue(entity_id: str, message: str, **data: object) -> Issue:
    return Issue(
        code=ErrorCode.TERMINAL_POINT_MISSING,
        severity=Severity.ERROR,
        message=message,
        entity_type="equipment",
        entity_id=entity_id,
        data=data,
    )


def _project(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> tuple[float, float, float]:
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    x, y = ax + t * dx, ay + t * dy
    return x, y, math.hypot(px - x, py - y)


def place_terminal_points(
    equipment: Sequence[Equipment],
    geometries: Mapping[str, SpaceGeometry],
    space_types: Mapping[str, str | None],
    mounting_rules: Sequence[MountingHeightRule],
    terminal_classes: Sequence[TerminalClass],
) -> tuple[list[TerminalPointSpec], list[Issue]]:
    """Một điểm chờ cho mỗi thiết bị; không đặt được → issue (thiết bị đó không có điểm chờ)."""
    classes = {c.terminal_class_id: c for c in terminal_classes}
    specs: list[TerminalPointSpec] = []
    issues: list[Issue] = []
    for item in sorted(equipment, key=lambda e: e.equipment_id):
        geometry = geometries.get(item.space_id)
        if geometry is None or not geometry.walls:
            issues.append(
                _issue(
                    item.equipment_id,
                    f"Phòng {item.space_id} không có hình học tường",
                    source=item.source,
                )
            )
            continue
        rule = select_mounting_rule(
            mounting_rules,
            TERMINAL_POINT_TYPE,
            item.terminal_class_id,
            space_types.get(item.space_id),
        )
        if rule is None or rule.terminal_class_id != item.terminal_class_id:
            issues.append(
                Issue(
                    code=ErrorCode.PLAYBOOK_MISSING_DATA,
                    severity=Severity.ERROR,
                    message=f"Playbook thiếu quy tắc cao độ điểm chờ (junction_box) cho {item.terminal_class_id}",
                    entity_type="equipment",
                    entity_id=item.equipment_id,
                    data={
                        "table": "quy_tac_cao_do_lap_dat",
                        "terminal_class_id": item.terminal_class_id,
                    },
                )
            )
            continue
        z = reference_z(rule, geometry)
        if z is None:
            issues.append(_issue(item.equipment_id, "Không tính được cao độ điểm chờ (thiếu trần)"))
            continue
        pos = item.position
        best = min(
            (
                (*_project(pos.x, pos.y, w.start.x, w.start.y, w.end.x, w.end.y), w)
                for w in geometry.walls
            ),
            key=lambda c: (round(c[2], 6), c[3].wall_id),
        )
        x, y, _distance, wall = best
        yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x))
        terminal = classes.get(item.terminal_class_id)
        specs.append(
            TerminalPointSpec(
                key=point_key(item.equipment_id),
                serves=item.equipment_id,
                source=item.source,
                space_id=item.space_id,
                host_id=wall.wall_id,
                position=Point3(x=round(x, ROUND_M), y=round(y, ROUND_M), z=round(z, ROUND_M)),
                yaw_deg=round(yaw % 360, 1),
                terminal_class_id=item.terminal_class_id,
                load_class_id=terminal.load_class_id if terminal else None,
                requirement_id=item.requirement_id,
                rule_ids=[*item.rule_ids, rule.rule_id],
            )
        )
    return specs, issues


def serves_of(device: PlacedDevice) -> str | None:
    value = device.properties.get(TERMINAL_PROPERTY)
    if isinstance(value, dict):
        serves = value.get("serves")
        return serves if isinstance(serves, str) else None
    return None


def check_terminal_points(
    devices: Sequence[PlacedDevice], required: Iterable[str], removed_ids: Iterable[str] = ()
) -> list[Issue]:
    """Mỗi id trong ``required`` có đúng một điểm chờ (junction_box mang properties.terminal_point).
    Điểm chờ kỹ sư đã xóa (``removed_ids``, F047) chỉ cảnh báo, không chặn duyệt."""
    removed = set(removed_ids)
    counts: dict[str, int] = {}
    for device in devices:
        serves = serves_of(device)
        if device.device_type == TERMINAL_POINT_TYPE and serves:
            counts[serves] = counts.get(serves, 0) + 1
    issues = []
    for equipment_id in sorted(set(required)):
        count = counts.get(equipment_id, 0)
        if count == 0 and point_key(equipment_id) in removed:
            issues.append(
                _issue(
                    equipment_id,
                    f"Thiết bị {equipment_id} chưa có điểm cấp điện: kỹ sư đã xóa điểm chờ",
                    count=0,
                    removed_by_engineer=True,
                ).model_copy(update={"severity": Severity.WARNING})
            )
        elif count != 1:
            issues.append(
                _issue(
                    equipment_id,
                    f"Thiết bị {equipment_id} có {count} điểm chờ (yêu cầu đúng 1)",
                    count=count,
                )
            )
    return issues
