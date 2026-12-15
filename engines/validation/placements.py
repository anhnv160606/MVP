"""Kiểm tra phương án đặt thiết bị (docs/architecture.md §10.3 ``placement_validate``).

Engine thuần: chỉ nhận contract (thiết bị, hình học phòng, quy tắc cao độ từ snapshot playbook,
yêu cầu bảng hỏi). Không hard-code giá trị kỹ thuật: cao độ, dung sai lấy từ
``MountingHeightRule``; khoảng cách tối thiểu chỉ kiểm khi được truyền trong ``rules``. Hằng
``GEOMETRY_TOL_M`` là dung sai mô hình hóa hình học (điểm nằm trên mặt tường/biên phòng).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import JsonValue

from contracts.common import ErrorCode, Issue, Severity
from contracts.placement import PlacedDevice
from contracts.playbook import (
    APPROVED_STATUS,
    ApplianceRule,
    MountingHeightRule,
    OutletRoomRule,
    OutletRule,
)
from contracts.project import Opening, SpaceGeometry
from contracts.questionnaire import LoadRequirement

GEOMETRY_TOL_M = 0.05
OUTLET_PROPERTY = "outlet"  # properties["outlet"] = {"rule": ma_quy_tac quy_tac_o_cam, ...} (F045)
# properties["appliance"] = {"rule": ma_quy_tac quy_tac_dat_thiet_bi, ...} (F051)
APPLIANCE_PROPERTY = "appliance"
# properties["terminal_point"] = {"serves": id, "source": "ifc"|"agent", "rule"?: quy_tac_dat_thiet_bi}
TERMINAL_PROPERTY = "terminal_point"
CHECKED_RULES = [
    "placement.space",
    "placement.host",
    "placement.mounting_height",
    "placement.openings",
    "placement.references",
    "placement.requirements",
]


@dataclass
class PlacementInputs:
    """Ngữ cảnh kiểm tra (đã ghim theo model/playbook/questionnaire của lượt chạy)."""

    geometries: Mapping[str, SpaceGeometry]
    openings: Mapping[str, Sequence[Opening]]
    ceiling_hosts: Mapping[str, set[str]]  # space_id → GlobalId trần/sàn trên hợp lệ
    space_types: Mapping[str, str | None]
    mounting_rules: Sequence[MountingHeightRule]
    requirements: Sequence[LoadRequirement] = ()
    rules: Mapping[str, JsonValue] = field(default_factory=dict)
    outlet_rules: Sequence[OutletRule] = ()  # F045: cao độ ổ cắm theo nội thất
    outlet_room_rules: Sequence[OutletRoomRule] = ()  # F045: cao độ ổ bổ sung theo loại phòng
    appliance_rules: Sequence[ApplianceRule] = ()  # F051: cách lắp, cao độ thiết bị engine đặt
    unplaced: Mapping[str, str] = field(
        default_factory=dict
    )  # F051: yêu cầu → lý do không đặt được


def select_mounting_rule(
    rules: Iterable[MountingHeightRule],
    device_type: str,
    terminal_class_id: str | None,
    space_type: str | None,
) -> MountingHeightRule | None:
    """Quy tắc cụ thể nhất: (loại, lớp đầu cuối, phòng) > (loại, lớp, *) > (loại, *, phòng) > (loại, *, *)."""
    best: tuple[int, str] | None = None
    chosen: MountingHeightRule | None = None
    for rule in rules:
        if rule.device_type != device_type:
            continue
        if rule.terminal_class_id is not None and rule.terminal_class_id != terminal_class_id:
            continue
        if rule.space_type is not None and rule.space_type != space_type:
            continue
        score = (2 if rule.terminal_class_id else 0) + (1 if rule.space_type else 0)
        key = (-score, rule.rule_id)
        if best is None or key < best:
            best, chosen = key, rule
    return chosen


def reference_z(rule: MountingHeightRule, geometry: SpaceGeometry) -> float | None:
    """Cao độ thế giới mong đợi của tâm thiết bị; None nếu thiếu hình học (trần)."""
    if rule.mounting == "tran":
        top = geometry.ceiling_z_m or geometry.slab_above_bottom_z_m
        return top
    if rule.height_m is None:
        return None
    return geometry.floor_z_m + rule.height_m


def _distance_to_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _inside_or_on(geometry: SpaceGeometry, x: float, y: float) -> bool:
    points = [(p.x, p.y) for p in geometry.footprint]
    inside = False
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % len(points)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
        if _distance_to_segment(x, y, x1, y1, x2, y2) <= GEOMETRY_TOL_M:
            return True
    return inside


def _issue(
    device: PlacedDevice | None,
    check: str,
    message: str,
    *,
    severity: Severity = Severity.ERROR,
    code: ErrorCode = ErrorCode.PLACEMENT_INVALID,
    rule_id: str | None = None,
    **data: JsonValue,
) -> Issue:
    return Issue(
        code=code,
        severity=severity,
        message=message,
        entity_type="device" if device else "requirement",
        entity_id=device.device_id if device else None,
        rule_id=rule_id,
        data={"check": check, **({"proposed_id": device.proposed_id} if device else {}), **data},
    )


def _outlet_height(device: PlacedDevice, inputs: PlacementInputs) -> float | None:
    """Cao độ ổ cắm do quy tắc F045 quyết định (``properties.outlet.rule`` → quy_tac_o_cam, không có
    rule → ``room_rule`` → cao độ ổ bổ sung của phòng); None = theo quy tắc cao độ lắp đặt."""
    info = device.properties.get(OUTLET_PROPERTY)
    if device.device_type != "outlet" or not isinstance(info, dict):
        return None
    rule_id, room_id = info.get("rule"), info.get("room_rule")
    if rule_id:
        rule = next((r for r in inputs.outlet_rules if r.rule_id == rule_id), None)
        return rule.height_m if rule else None
    room = next((r for r in inputs.outlet_room_rules if r.rule_id == room_id), None)
    return room.fill_height_m if room else None


def placed_appliance_rule(
    device: PlacedDevice, rules: Sequence[ApplianceRule]
) -> ApplianceRule | None:
    """Quy tắc F051 đã đặt thiết bị (hoặc điểm chờ cạnh nó); None: theo quy tắc cao độ lắp đặt. Kỹ sư đổi
    lớp đầu cuối thì quy tắc cũ hết hiệu lực."""
    key = {"appliance": APPLIANCE_PROPERTY, "junction_box": TERMINAL_PROPERTY}.get(
        device.device_type
    )
    info = device.properties.get(key) if key else None
    if not isinstance(info, dict) or not info.get("rule"):
        return None
    return next(
        (
            r
            for r in rules
            if r.rule_id == info["rule"] and r.terminal_class_id == device.terminal_class_id
        ),
        None,
    )


def _check_device(
    device: PlacedDevice, inputs: PlacementInputs, seen_rules: dict[str, MountingHeightRule]
) -> list[Issue]:
    issues: list[Issue] = []
    geometry = inputs.geometries.get(device.space_id)
    if geometry is None:
        return [_issue(device, "space", f"Phòng {device.space_id} không có trong model/hình học")]
    pos = device.position_m
    if not _inside_or_on(geometry, pos.x, pos.y):
        issues.append(
            _issue(device, "space", f"{device.proposed_id} nằm ngoài phòng {device.space_id}")
        )

    rule = select_mounting_rule(
        inputs.mounting_rules,
        device.device_type,
        device.terminal_class_id,
        inputs.space_types.get(device.space_id),
    )
    if rule is None:
        issues.append(
            _issue(
                device,
                "mounting_height",
                f"Playbook thiếu quy tắc cao độ cho loại thiết bị {device.device_type}",
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
            )
        )
        return issues
    seen_rules[rule.rule_id] = rule
    appliance = placed_appliance_rule(device, inputs.appliance_rules)
    if appliance is not None:  # F051: cách lắp và cao độ theo quy tắc engine đã dùng
        rule = rule.model_copy(
            update={
                "rule_id": appliance.rule_id,
                "mounting": appliance.mounting,
                "height_m": appliance.height_m,
                "verification_status": appliance.verification_status,
                "assumption_note": appliance.assumption_note,
            }
        )
        seen_rules[rule.rule_id] = rule

    walls = {wall.wall_id: wall for wall in geometry.walls}
    if rule.mounting == "tuong":
        wall = walls.get(device.host_id)
        if wall is None:
            issues.append(
                _issue(
                    device,
                    "host",
                    f"{device.proposed_id}: host {device.host_id} không phải tường bao phòng",
                )
            )
        else:
            distance = _distance_to_segment(
                pos.x, pos.y, wall.start.x, wall.start.y, wall.end.x, wall.end.y
            )
            if distance > wall.thickness_m + GEOMETRY_TOL_M:
                issues.append(
                    _issue(
                        device,
                        "host",
                        f"{device.proposed_id} cách tường host {distance:.2f} m (không nằm trên mặt tường)",
                        distance_m=round(distance, 3),
                    )
                )
    elif rule.mounting == "tran":
        if device.host_id not in inputs.ceiling_hosts.get(device.space_id, set()):
            issues.append(
                _issue(
                    device,
                    "host",
                    f"{device.proposed_id}: host {device.host_id} không phải trần/sàn trên của phòng",
                )
            )
    expected = reference_z(rule, geometry)
    outlet_height = _outlet_height(device, inputs)
    if outlet_height is not None:  # F045: ổ theo nội thất/loại phòng có cao độ riêng
        expected = geometry.floor_z_m + outlet_height
    if expected is None:
        issues.append(
            _issue(
                device,
                "mounting_height",
                f"Phòng {device.space_id} không có trần/sàn trên để đặt {device.proposed_id}",
                code=ErrorCode.GEOMETRY_MISSING,
                severity=Severity.WARNING,
            )
        )
    elif abs(pos.z - expected) > rule.tolerance_m + 1e-9:
        # F047: cao độ do chính kỹ sư nhập (position_m bị khóa) lệch playbook → cảnh báo, vẫn duyệt được.
        by_engineer = "position_m" in device.meta.locked_fields
        issues.append(
            _issue(
                device,
                "mounting_height",
                f"{device.proposed_id} ở cao độ {pos.z - geometry.floor_z_m:.2f} m so với sàn; "
                f"quy tắc {rule.rule_id} yêu cầu {expected - geometry.floor_z_m:.2f} ± {rule.tolerance_m} m"
                + (" (kỹ sư đã đặt cao độ này)" if by_engineer else ""),
                severity=Severity.WARNING if by_engineer else Severity.ERROR,
                rule_id=rule.rule_id,
                expected_z_m=round(expected, 4),
            )
        )

    for opening in inputs.openings.get(device.space_id, ()):
        box = opening.bbox
        margin = GEOMETRY_TOL_M
        if (
            box.min.x - margin <= pos.x <= box.max.x + margin
            and box.min.y - margin <= pos.y <= box.max.y + margin
            and box.min.z <= pos.z <= box.max.z
        ):
            issues.append(
                _issue(
                    device,
                    "openings",
                    f"{device.proposed_id} trùng {opening.kind} {opening.element_id}",
                    opening_id=opening.element_id,
                )
            )
    return issues


def validate_placements(devices: Sequence[PlacedDevice], inputs: PlacementInputs) -> list[Issue]:
    """Trả danh sách issue (thứ tự tất định). ``valid`` = không có issue ``error``."""
    issues: list[Issue] = []
    seen_rules: dict[str, MountingHeightRule] = {}
    ids = {d.device_id for d in devices}
    by_id = {d.device_id: d for d in devices}
    proposed = [d.proposed_id for d in devices]
    for duplicate in sorted({p for p in proposed if proposed.count(p) > 1}):
        issues.append(
            _issue(None, "references", f"proposed_id trùng: {duplicate}", proposed_id=duplicate)
        )
    requirement_ids = {r.requirement_id for r in inputs.requirements}
    for device in devices:
        issues += _check_device(device, inputs, seen_rules)
        for target in device.controls_device_ids:
            if target not in ids or by_id[target].device_type != "light":
                issues.append(
                    _issue(
                        device,
                        "references",
                        f"{device.proposed_id} điều khiển thiết bị không phải đèn: {target}",
                    )
                )
        if device.requirement_id is not None and device.requirement_id not in requirement_ids:
            issues.append(
                _issue(
                    device,
                    "references",
                    f"{device.proposed_id}: requirement_id không có trong bảng hỏi",
                )
            )

    separation = inputs.rules.get("min_separation_m")
    if isinstance(separation, int | float) and not isinstance(separation, bool) and separation > 0:
        ordered = sorted(devices, key=lambda d: d.device_id)
        for i, first in enumerate(ordered):
            for second in ordered[i + 1 :]:
                a, b = first.position_m, second.position_m
                distance = math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))
                if distance < separation:
                    issues.append(
                        _issue(
                            first,
                            "min_separation",
                            f"{first.proposed_id} và {second.proposed_id} cách nhau {distance:.2f} m < {separation} m",
                            severity=Severity.WARNING,
                            other_device_id=second.device_id,
                        )
                    )

    placed: dict[str, int] = {}
    for device in devices:
        point = device.properties.get(TERMINAL_PROPERTY)
        if isinstance(point, dict) and point.get("source") == "agent":
            continue  # điểm chờ của một thiết bị đã đếm, không phải thiết bị thứ hai
        if device.requirement_id:
            placed[device.requirement_id] = placed.get(device.requirement_id, 0) + 1
    for requirement in inputs.requirements:
        if requirement.space_id is None:
            continue
        count = placed.get(requirement.requirement_id, 0)
        if count < requirement.count:
            why = inputs.unplaced.get(requirement.requirement_id)
            issues.append(
                _issue(
                    None,
                    "requirements",
                    f"Yêu cầu {requirement.requirement_id} ({requirement.load_class_id}) mới có {count}/{requirement.count} thiết bị"
                    + (f"; engine không đặt được: {why}" if why else ""),
                    severity=Severity.WARNING,
                    code=ErrorCode.REQUIREMENT_UNPLACED,
                    requirement_id=requirement.requirement_id,
                )
            )

    for rule_id, rule in sorted(seen_rules.items()):
        if rule.verification_status != APPROVED_STATUS:
            data: dict[str, JsonValue] = {"verification_status": rule.verification_status}
            if rule.assumption_note:
                data["assumption_note"] = rule.assumption_note
            issues.append(
                Issue(
                    code=ErrorCode.PLAYBOOK_UNVERIFIED,
                    severity=Severity.WARNING,
                    message=f"Quy tắc cao độ {rule_id} chưa được phê duyệt",
                    entity_type="playbook_rule",
                    entity_id=rule_id,
                    rule_id=rule_id,
                    data=data,
                )
            )
    return issues


def has_errors(issues: Iterable[Issue]) -> bool:
    return any(issue.severity == Severity.ERROR for issue in issues)
