"""Dàn nóng điều hòa liên kết với dàn lạnh (docs/architecture.md §10.14, M13). Thuần, tất định.

* Một dàn nóng mỗi dàn lạnh; ``shared=True`` (phiếu khảo sát chỉ chọn multi) → một dàn nóng cho cả nhà.
* Dàn nóng có sẵn (IFC, kỹ sư thêm) được ghép với dàn lạnh gần nhất trước khi đặt thêm.
* Vị trí theo quy tắc ``dan_nong`` hợp với câu trả lời ``KS.2_3.vi_tri_dan_nong``: trong phòng có tên khớp
  từ khóa của lựa chọn (ban công, logia, sân thượng), hoặc mặt ngoài tường ngoài của phòng có dàn lạnh.
  Không có chỗ → trả lý do, không đoán.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import JsonValue
from shapely.geometry import Polygon, box

from contracts.placement import OutdoorPlan, PlannedOutdoor
from contracts.playbook import ApplianceRule, FurnitureRule
from engines.devices.appliance_plan import (
    EPS,
    REASON_TEXT,
    STEP_M,
    AppliancePlanner,
    ApplianceSlot,
    RoomApplianceInputs,
    answer_values,
    applicable_rules,
)
from engines.devices.outlet_candidates import room_segment
from engines.devices.slots import ROUND_CM, faces_room, wall_labels, wall_length, wall_point
from engines.textmatch import matches_any

Point = tuple[float, float, float]
PlannerOf = Callable[[str], AppliancePlanner]


@dataclass(frozen=True)
class IndoorUnit:
    unit_id: str  # proposed_id hoặc GlobalId
    space_id: str
    at: Point


@dataclass(frozen=True)
class ExistingOutdoor:
    """Dàn nóng có trong IFC hoặc kỹ sư thêm; ``linked``: dàn lạnh kỹ sư đã nối."""

    unit_id: str
    at: Point
    linked: tuple[str, ...] = ()


@dataclass(frozen=True)
class OutdoorInputs:
    indoor: Sequence[IndoorUnit]
    existing: Sequence[ExistingOutdoor]
    rooms: Mapping[str, RoomApplianceInputs]
    answers: Mapping[tuple[str, str | None], JsonValue] = field(default_factory=dict)
    room_keywords: Mapping[str, Sequence[str]] = field(default_factory=dict)  # lựa chọn → từ khóa
    shared: bool = False


def outdoor_key(group: Sequence[IndoorUnit], shared: bool) -> str:
    return "DN:nha" if shared else f"DN:{group[0].unit_id}"


def pair_existing(
    indoor: Sequence[IndoorUnit], existing: Sequence[ExistingOutdoor], shared: bool
) -> dict[str, list[str]]:
    """Dàn nóng có sẵn → dàn lạnh: liên kết kỹ sư giữ nguyên, còn lại ghép cặp gần nhất trước."""
    known = {u.unit_id for u in indoor}
    links = {o.unit_id: [i for i in o.linked if i in known] for o in existing}
    linked = {i for ids in links.values() for i in ids}
    if shared and existing:
        first = min(existing, key=lambda o: (not links[o.unit_id], o.unit_id)).unit_id
        links[first] += sorted(known - linked)
        return links
    pairs = sorted(
        (round(math.dist(u.at, o.at), 3), o.unit_id, u.unit_id)
        for o in existing
        if not links[o.unit_id]
        for u in indoor
        if u.unit_id not in linked
    )
    for _distance, outdoor_id, unit_id in pairs:
        if not links[outdoor_id] and unit_id not in linked:
            links[outdoor_id].append(unit_id)
            linked.add(unit_id)
    return links


def plan_outdoor_units(
    inputs: OutdoorInputs,
    *,
    rules: Sequence[ApplianceRule],
    furniture_rules: Sequence[FurnitureRule],
    params: Mapping[str, float],
) -> OutdoorPlan:
    links = pair_existing(inputs.indoor, inputs.existing, inputs.shared)
    done = {i for ids in links.values() for i in ids}
    waiting = sorted((u for u in inputs.indoor if u.unit_id not in done), key=lambda u: u.unit_id)
    plan = OutdoorPlan(links={k: sorted(v) for k, v in links.items() if v})
    own = [r for r in rules if r.kind == "dan_nong"]
    if not waiting or not own:
        return plan
    groups = [waiting] if inputs.shared else [[u] for u in waiting]
    chosen = applicable_rules(own, own[0].terminal_class_id, inputs.answers, "")
    planners: dict[str, AppliancePlanner] = {}

    def planner(space_id: str) -> AppliancePlanner:
        if space_id not in planners:
            planners[space_id] = AppliancePlanner(inputs.rooms[space_id], furniture_rules, params)
        return planners[space_id]

    facade: list[Point] = []
    for group in groups:
        key = outdoor_key(group, inputs.shared)
        reasons: list[str] = []
        placed: PlannedOutdoor | None = None
        for rule in chosen:
            if rule.exterior_only:
                placed = _on_facade(inputs, planner, rule, key, group[0], facade)
                reasons.append("không còn chỗ trên mặt ngoài tường của phòng có dàn lạnh")
            else:
                placed = _in_rooms(inputs, planner, rule, key, group[0])
                reasons.append("không có ban công/logia/sân thượng còn chỗ")
            if placed is not None:
                break
        if placed is None:
            plan.unplaced[key] = "; ".join(dict.fromkeys(reasons)) or REASON_TEXT["loai_may"]
            continue
        plan.units.append(placed)
        plan.links[key] = sorted(u.unit_id for u in group)
    return plan


def _in_rooms(
    inputs: OutdoorInputs, planner: PlannerOf, rule: ApplianceRule, key: str, unit: IndoorUnit
) -> PlannedOutdoor | None:
    """Phòng khớp lựa chọn gần dàn lạnh nhất còn chỗ; trong phòng chọn chỗ gần dàn lạnh nhất."""
    answers = answer_values(inputs.answers, rule.question_id or "", "")
    allowed = [a for a in rule.allowed_answers if not answers or a in answers]
    keywords = [k for a in allowed for k in inputs.room_keywords.get(a, ())]
    rooms: list[tuple[float, str]] = []
    for space_id, room in inputs.rooms.items():
        space = room.space
        if not matches_any(keywords, space.name, space.long_name, space.space_type):
            continue
        center = Polygon([(p.x, p.y) for p in room.geometry.footprint]).centroid
        at = (center.x, center.y, room.geometry.floor_z_m)
        rooms.append((round(math.dist(unit.at, at), 2), space_id))
    for _distance, space_id in sorted(rooms):
        room_planner = planner(space_id)
        spots, _reasons = room_planner.wall_spots(
            rule, ApplianceSlot("DN", rule.terminal_class_id, None)
        )
        if not spots:
            continue
        best = min(
            spots,
            key=lambda s: (
                round(math.dist(unit.at, (s.body.x, s.body.y, s.body.z)), 1),
                s.score,
            ),
        )
        room_planner.bodies.append(best.body)
        item = best.planned
        assert item.wall_ref is not None and item.host_id is not None
        return PlannedOutdoor(
            key=key,
            rule_id=rule.rule_id,
            space_id=space_id,
            host_id=item.host_id,
            outside=False,
            wall_ref=item.wall_ref,
            x_m=item.x_m,
            y_m=item.y_m,
            height_m=item.height_m,
            yaw_deg=item.yaw_deg,
            terminal_offset_m=item.terminal_offset_m,
            terminal_direction=item.terminal_direction,
        )
    return None


def _on_facade(
    inputs: OutdoorInputs,
    planner: PlannerOf,
    rule: ApplianceRule,
    key: str,
    unit: IndoorUnit,
    facade: list[Point],
) -> PlannedOutdoor | None:
    """Mặt ngoài tường ngoài của phòng có dàn lạnh, gần dàn lạnh nhất, không che cửa."""
    room = inputs.rooms[unit.space_id]
    geometry = room.geometry
    size = room.sizes[rule.terminal_class_id]
    assert rule.height_m is not None
    z = geometry.floor_z_m + rule.height_m
    half, half_height = size.width_m / 2, size.height_m / 2
    offset = half + rule.terminal_gap_m
    reach = max(half + rule.side_clearance_m, offset + rule.terminal_gap_m)
    best: tuple[float, int, float] | None = None
    chosen: PlannedOutdoor | None = None
    for index, (label, wall) in enumerate(wall_labels(geometry).items()):
        length = wall_length(wall)
        if length < EPS:
            continue
        ux, uy = (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length
        s0, s1 = room_segment(geometry, wall)
        for k in range(int((s1 - s0) / STEP_M + EPS) + 1):
            at = round(s0 + k * STEP_M, ROUND_CM)
            if at - reach < s0 - EPS or at + reach > s1 + EPS or not faces_room(geometry, wall, at):
                continue
            ax, ay = wall.start.x + ux * at, wall.start.y + uy * at
            inner = wall_point(geometry, wall, at, z)
            left = (inner.x - ax) * -uy + (inner.y - ay) * ux >= 0
            nx, ny = (-uy, ux) if left else (uy, -ux)  # pháp tuyến hướng vào phòng
            if not planner(unit.space_id).is_exterior(wall, inner.x, inner.y, nx, ny):
                continue
            x = round(ax - nx * wall.thickness_m / 2, 3)
            y = round(ay - ny * wall.thickness_m / 2, 3)
            depth = wall.thickness_m + size.depth_m
            shape = Polygon(
                [
                    (ax + ux * s + nx * d, ay + uy * s + ny * d)
                    for s, d in ((-reach, depth), (reach, depth), (reach, -depth), (-reach, -depth))
                ]
            )
            blocked = any(
                o.bbox.min.z < z + half_height
                and (o.bbox.max.z > z - half_height or (o.kind == "door" and rule.avoid_above_door))
                and shape.intersects(box(o.bbox.min.x, o.bbox.min.y, o.bbox.max.x, o.bbox.max.y))
                for o in room.openings
            )
            if blocked or any(math.dist((x, y, z), b) < rule.spacing_m - EPS for b in facade):
                continue
            rank = (round(math.dist(unit.at, (x, y, z)), 1), index, at)
            if best is not None and rank >= best:
                continue
            best = rank
            chosen = PlannedOutdoor(
                key=key,
                rule_id=rule.rule_id,
                space_id=unit.space_id,
                host_id=wall.wall_id,
                outside=True,
                wall_ref=f"{label}@{at:.2f}",
                x_m=x,
                y_m=y,
                height_m=rule.height_m,
                yaw_deg=round(math.degrees(math.atan2(uy, ux)) % 360, 1),
                terminal_offset_m=round(offset, 3),
                terminal_direction=[round(ux, 6), round(uy, 6)],
            )
    if chosen is not None:
        facade.append((chosen.x_m, chosen.y_m, z))
    return chosen
