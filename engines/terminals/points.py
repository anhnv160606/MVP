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
from engines.ceiling import ceiling_host
from engines.devices.slots import faces_room, wall_length, wall_point
from engines.textmatch import matches_any
from engines.validation.placements import (
    APPLIANCE_PROPERTY,
    TERMINAL_PROPERTY,
    reference_z,
    select_mounting_rule,
)

TERMINAL_POINT_TYPE = "junction_box"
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
    first_classes: Iterable[str] = (),
) -> list[Equipment]:
    """Phần tử IFC (có phòng và điểm đặt) khớp quy tắc nhận diện có lớp đầu cuối đủ điều kiện.
    Quy tắc xét theo ``rule_id``; phần tử khớp quy tắc đầu tiên. ``first_classes`` xét trước: "Dàn nóng
    điều hòa" khớp cả "dàn nóng" lẫn "điều hòa" nhưng là dàn nóng (M13)."""
    first = set(first_classes)
    eligible = eligible_terminal_classes(mounting_rules)
    rules = sorted(
        (r for r in object_rules if r.terminal_class_id in eligible),
        key=lambda r: (r.terminal_class_id not in first, r.rule_id),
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
        info = device.properties.get(APPLIANCE_PROPERTY)
        beside = info if isinstance(info, dict) else {}
        found.append(
            Equipment(
                equipment_id=device.device_id,
                source="agent",
                name=device.proposed_id,
                space_id=device.space_id,
                position=device.position_m,
                terminal_class_id=device.terminal_class_id,
                requirement_id=device.requirement_id,
                host_id=device.host_id,
                placement_rule_id=beside.get("rule"),
                terminal_offset_m=beside.get("terminal_offset_m"),
                terminal_direction=beside.get("terminal_direction"),
                outside=bool(beside.get("outside")),
                linked_ids=list(device.linked_device_ids),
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


def _beside(item: Equipment, geometry: SpaceGeometry) -> tuple[str, Point3, float] | None:
    """(host, vị trí, góc) điểm chờ nằm cạnh máy engine đặt, cùng cao độ (F051). Kỹ sư dời máy thì điểm
    chờ đi theo; phía đã chọn ra ngoài phòng → phía còn lại → ngay tại máy."""
    if not item.terminal_offset_m or not item.terminal_direction or item.host_id is None:
        return None
    pos, offset = item.position, item.terminal_offset_m
    dx, dy = item.terminal_direction
    wall = next((w for w in geometry.walls if w.wall_id == item.host_id), None)
    if wall is None:  # gắn trần
        for sign in (1, -1):
            x, y = pos.x + dx * offset * sign, pos.y + dy * offset * sign
            if _inside(geometry, x, y):
                return item.host_id, Point3(x=round(x, ROUND_M), y=round(y, ROUND_M), z=pos.z), 0.0
        return item.host_id, pos, 0.0
    if item.outside:  # M13: dàn nóng treo mặt ngoài, điểm chờ cùng mặt tường đó
        yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x)) % 360
        x, y = round(pos.x + dx * offset, ROUND_M), round(pos.y + dy * offset, ROUND_M)
        return wall.wall_id, Point3(x=x, y=y, z=pos.z), round(yaw, 1)
    length = wall_length(wall)
    ux, uy = (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length
    at = (pos.x - wall.start.x) * ux + (pos.y - wall.start.y) * uy
    first = 1 if dx * ux + dy * uy >= 0 else -1
    yaw = round(math.degrees(math.atan2(uy, ux)) % 360, 1)
    for sign in (first, -first):
        target = at + sign * offset
        if not 0 <= target <= length or not faces_room(geometry, wall, target):
            continue
        point = wall_point(geometry, wall, target, pos.z)
        if math.hypot(point.x - pos.x, point.y - pos.y) >= offset / 2:
            return wall.wall_id, point, yaw
    return wall.wall_id, pos, yaw


def _on_room_face(pos: Point3, geometry: SpaceGeometry, z: float) -> tuple[Point3, str, float]:
    """(vị trí, host, góc) điểm chờ trên tường gần thiết bị nhất, ở **mặt tường phía trong phòng**
    (N6). Đường tường trong IFC là trục/mặt ngoài: chiếu thẳng lên đó với tường ngoài sẽ ra ngoài nhà,
    nên chỉ xét đoạn tường giáp phòng rồi bắt điểm vào biên mặt bằng phòng."""
    candidates = []
    for w in geometry.walls:
        x, y, distance = _project(pos.x, pos.y, w.start.x, w.start.y, w.end.x, w.end.y)
        length = wall_length(w)
        at = 0.0 if length == 0 else math.hypot(x - w.start.x, y - w.start.y)
        candidates.append((not faces_room(geometry, w, at), round(distance, 6), w.wall_id, w, at))
    *_, wall, at = min(candidates, key=lambda c: c[:3])
    point = wall_point(geometry, wall, at, z)
    yaw = math.degrees(math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x))
    return Point3(x=point.x, y=point.y, z=round(z, ROUND_M)), wall.wall_id, yaw


def _inside(geometry: SpaceGeometry, x: float, y: float) -> bool:
    inside = False
    points = geometry.footprint
    for a, b in zip(points, [*points[1:], points[0]], strict=True):
        if (a.y > y) != (b.y > y) and x < (b.x - a.x) * (y - a.y) / (b.y - a.y) + a.x:
            inside = not inside
    return inside


def place_terminal_points(
    equipment: Sequence[Equipment],
    geometries: Mapping[str, SpaceGeometry],
    space_types: Mapping[str, str | None],
    mounting_rules: Sequence[MountingHeightRule],
    terminal_classes: Sequence[TerminalClass],
    ceiling_hosts: Mapping[str, Iterable[str]] | None = None,
) -> tuple[list[TerminalPointSpec], list[Issue]]:
    """Một điểm chờ cho mỗi thiết bị; không đặt được → issue (thiết bị đó không có điểm chờ).
    Quy tắc gắn trần (quạt hút, F051) → điểm chờ trên trần tại thiết bị."""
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
        beside = _beside(item, geometry)
        at = (item.position.x, item.position.y)
        z = reference_z(rule, geometry, at)
        if beside is not None:
            host_id, position, yaw = beside
        elif z is None:
            issues.append(_issue(item.equipment_id, "Không tính được cao độ điểm chờ (thiếu trần)"))
            continue
        elif rule.mounting == "tran":
            host = ceiling_host(geometry, (ceiling_hosts or {}).get(item.space_id, ()), *at)
            if host is None:
                issues.append(_issue(item.equipment_id, "Phòng không có trần để đặt điểm chờ"))
                continue
            host_id, yaw = host, 0.0
            position = Point3(
                x=round(item.position.x, ROUND_M),
                y=round(item.position.y, ROUND_M),
                z=round(z, ROUND_M),
            )
        else:
            position, host_id, yaw = _on_room_face(item.position, geometry, z)
        terminal = classes.get(item.terminal_class_id)
        specs.append(
            TerminalPointSpec(
                key=point_key(item.equipment_id),
                serves=item.equipment_id,
                source=item.source,
                space_id=item.space_id,
                host_id=host_id,
                position=position,
                yaw_deg=round(yaw % 360, 1),
                terminal_class_id=item.terminal_class_id,
                load_class_id=terminal.load_class_id if terminal else None,
                requirement_id=item.requirement_id,
                rule_ids=[*item.rule_ids, rule.rule_id],
                placement_rule_id=item.placement_rule_id if beside is not None else None,
                outside=item.outside and beside is not None,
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
