"""Công tắc theo cửa và chiều mở cửa (docs/architecture.md §10.14, M15). Thuần, tất định.

1. Cửa chính của phòng: bỏ cửa sang WC/kho/ban công, ưu tiên cửa từ lối đi chung hoặc không gian không
   có IfcSpace, rồi cửa rộng nhất.
2. Phòng có ``outside_door`` (WC) → đặt ở phòng bên kia cửa; không có phòng hoặc không có chỗ → đặt
   trong phòng, ngoài vùng sen/bồn tắm.
3. Bên tay nắm, cách mép cửa theo playbook; bị chặn thì dịch ra xa cửa → bên kia → tường gần nhất.
4. Phòng không có cửa → đầu tường cạnh lối mở (đoạn biên phòng không có tường).
5. Mỗi nhóm đèn một nút; các nút gộp chung một mặt tới số nút tối đa. Bình nóng lạnh có mặt riêng.
6. Cầu thang: hai mặt đảo chiều, chân thang và đầu thang (phòng thang tầng kề, hoặc cửa thứ hai).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import linemerge, unary_union

from contracts.placement import PlannedSwitch, SwitchPlan
from contracts.playbook import DesignParameter, SwitchRoomRule, SwitchType
from contracts.project import Opening, Space, SpaceGeometry, WallFace
from engines.devices.outlet_candidates import room_segment
from engines.devices.outlet_plan import AGAINST_WALL, TakenPoint, WallPlanner, polygon_distance
from engines.devices.slots import (
    ROUND_CM,
    SWITCH_OFFSET,
    faces_room,
    opening_labels,
    opening_span,
    wall_length,
    wall_point,
)
from engines.textmatch import matches_any
from engines.validation.placements import GEOMETRY_TOL_M

MAX_SHIFT = "BO_TRI_CONG_TAC_DICH_TOI_DA_M"
SPACING = "BO_TRI_CONG_TAC_CACH_NHAU_M"
CORNER = "BO_TRI_CONG_TAC_CACH_GOC_M"
PASSAGE = "BO_TRI_LOI_MO_TOI_THIEU_M"
SWITCH_PARAMETERS = (SWITCH_OFFSET, MAX_SHIFT, SPACING, CORNER, PASSAGE)
STEP_M = 0.05  # bước dò dọc tường (độ phân giải hình học)
EPS = 1e-6

Point = tuple[float, float]
Side = Literal["tay_nam", "khong_ro", "loi_mo"]


def switch_parameters(
    parameters: Mapping[str, DesignParameter],
) -> tuple[dict[str, float], list[str]]:
    found = {
        code: float(p.value_num)
        for code in SWITCH_PARAMETERS
        if (p := parameters.get(code)) is not None and p.value_num is not None
    }
    return found, [c for c in SWITCH_PARAMETERS if c not in found]


def match_switch_room(space: Space, rules: Sequence[SwitchRoomRule]) -> SwitchRoomRule | None:
    for rule in sorted(
        (r for r in rules if not r.is_default), key=lambda r: (r.priority, r.rule_id)
    ):
        if matches_any(rule.keywords, space.name, space.long_name, space.space_type):
            return rule
    return next((r for r in sorted(rules, key=lambda r: r.rule_id) if r.is_default), None)


@dataclass(frozen=True)
class SwitchRoom:
    """``planner``: ``WallPlanner`` của phòng (vùng tắm, nội thất cao, điểm điện đã đặt trên tường)."""

    space: Space
    rule: SwitchRoomRule
    planner: WallPlanner
    interior_doors: Sequence[Opening] = ()  # cửa trên vách bên trong IfcSpace


@dataclass(frozen=True)
class SwitchLoads:
    """Thứ cần điều khiển trong một phòng (proposed_id)."""

    lights: Sequence[Sequence[str]] = ()  # mỗi nhóm đèn một nút
    fans: Sequence[str] = ()
    fans_with_lights: bool = False  # quạt hút chung nút đèn
    heaters: Sequence[str] = field(default_factory=tuple)


@dataclass(frozen=True)
class _Anchor:
    """Chỗ người bước vào phòng: cửa (``opening``) hoặc mép lối mở (``points``)."""

    points: tuple[Point, ...]
    opening: Opening | None = None


@dataclass(frozen=True)
class _Spot:
    label: str
    at: float
    side: Side


def _centre(opening: Opening) -> Point:
    low, high = opening.bbox.min, opening.bbox.max
    return (low.x + high.x) / 2, (low.y + high.y) / 2


def _width(opening: Opening) -> float:
    low, high = opening.bbox.min, opening.bbox.max
    return max(high.x - low.x, high.y - low.y)


def passages(geometry: SpaceGeometry, min_length_m: float) -> list[tuple[Point, Point]]:
    """Đoạn biên phòng không có tường, dài nhất trước."""
    polygon = Polygon([(p.x, p.y) for p in geometry.footprint])
    walls = [
        LineString([(w.start.x, w.start.y), (w.end.x, w.end.y)]).buffer(
            w.thickness_m + GEOMETRY_TOL_M, cap_style="square"
        )
        for w in geometry.walls
    ]
    rest = polygon.exterior.difference(unary_union(walls))
    if isinstance(rest, MultiLineString):
        rest = linemerge(rest)
    parts = list(rest.geoms) if isinstance(rest, MultiLineString) else [rest]
    ranked = sorted(
        (-round(p.length, 3), p.coords[0], p.coords[-1])
        for p in parts
        if not p.is_empty and p.length >= min_length_m
    )
    return [((a[0], a[1]), (b[0], b[1])) for _l, a, b in ranked]


class _Planner:
    def __init__(
        self,
        rooms: Mapping[str, SwitchRoom],
        types: Sequence[SwitchType],
        params: Mapping[str, float],
    ):
        self.rooms = rooms
        self.params = params
        self.types: dict[str, SwitchType] = {
            str(t.kind): t for t in sorted(types, key=lambda t: t.type_id, reverse=True)
        }
        self.plan = SwitchPlan()
        self.sides: dict[str, list[str]] = {}  # cửa → các phòng có cửa đó
        for space_id, room in sorted(rooms.items()):
            for opening in room.planner.inputs.openings:
                if opening.kind == "door":
                    self.sides.setdefault(opening.element_id, []).append(space_id)

    # --- cửa, lối mở -----------------------------------------------------------------------

    def _other(self, space_id: str, opening: Opening) -> str | None:
        return next((s for s in self.sides.get(opening.element_id, ()) if s != space_id), None)

    def doors(self, space_id: str) -> list[Opening]:
        """Cửa đi của phòng, cửa chính đứng đầu."""
        room = self.rooms[space_id]

        def key(opening: Opening) -> tuple[int, float, str]:
            other = self._other(space_id, opening)
            role = self.rooms[other].rule.role if other else None
            if role in ("ve_sinh", "phu"):
                rank = 2
            else:
                rank = 0 if role in (None, "loi_di", "cau_thang") else 1
            return rank, -round(_width(opening), 2), opening.element_id

        own = [o for o in room.planner.inputs.openings if o.kind == "door"]
        return sorted(own, key=key) or sorted(
            room.interior_doors, key=lambda o: (-round(_width(o), 2), o.element_id)
        )

    def anchors(self, space_id: str) -> list[_Anchor]:
        doors = [_Anchor((_centre(o),), o) for o in self.doors(space_id)]
        if doors:
            return doors
        geometry = self.rooms[space_id].planner.geometry
        return [_Anchor(ends) for ends in passages(geometry, self.params[PASSAGE])]

    # --- vị trí trên tường -------------------------------------------------------------------

    def _blocked(self, room: SwitchRoom, label: str, wall: WallFace, at: float, h: float) -> bool:
        planner, params = room.planner, self.params
        geometry = planner.geometry
        s0, s1 = room_segment(geometry, wall)
        if not s0 + params[CORNER] - EPS <= at <= s1 - params[CORNER] + EPS:
            return True
        if not faces_room(geometry, wall, at):
            return True
        for opening in (*planner.inputs.openings, *room.interior_doors):
            if opening.host_wall_id != wall.wall_id:
                continue
            low = opening.bbox.min.z - geometry.floor_z_m
            high = opening.bbox.max.z - geometry.floor_z_m
            if not low - EPS <= h <= high + EPS:
                continue
            a, b = opening_span(wall, opening)
            margin = params[SWITCH_OFFSET] if opening.kind == "door" else params[CORNER]
            if a - margin + EPS < at < b + margin - EPS:
                return True
        point = wall_point(geometry, wall, at, 0.0)
        if planner.extra_reason(point.x, point.y, True) is not None:
            return True
        gap = planner.params[AGAINST_WALL]
        if any(
            tall and polygon_distance(point.x, point.y, outline) < gap - EPS
            for _id, outline, tall in planner.blockers
        ):
            return True
        face = max(params[SPACING], 2 * planner.inputs.outlet_half_height_m)
        return any(
            abs(t.height_m - h) < face - EPS
            and math.hypot(t.x - point.x, t.y - point.y) < face - EPS
            for t in planner.taken
        )

    def _beside_door(self, room: SwitchRoom, opening: Opening, h: float) -> _Spot | None:
        planner = room.planner
        found = next(
            (
                (label, a, b)
                for o, label, (a, b) in opening_labels(
                    planner.geometry, planner.inputs.openings
                ).values()
                if o.element_id == opening.element_id
            ),
            None,
        )
        if found is None:
            return None
        label, a, b = found
        wall = planner.walls[label]
        length, offset = wall_length(wall), self.params[SWITCH_OFFSET]
        ends = [(b + offset, 1), (a - offset, -1)]
        known = opening.handle_dir is not None
        if opening.handle_dir is not None:
            ux, uy = (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length
            if opening.handle_dir[0] * ux + opening.handle_dir[1] * uy < 0:
                ends.reverse()
        steps = int(self.params[MAX_SHIFT] / STEP_M + EPS)
        hits: list[tuple[int, int, float]] = []
        for order, (start, direction) in enumerate(ends):
            for k in range(steps + 1):
                at = round(start + direction * k * STEP_M, 3)
                if not self._blocked(room, label, wall, at, h):
                    hits.append((k, order, at))
                    break
        if not hits:
            return None
        if known:  # bên tay nắm còn chỗ thì luôn dùng, kể cả phải dịch
            _k, order, at = min(hits, key=lambda x: x[1])
            return _Spot(label, at, "tay_nam" if order == 0 else "khong_ro")
        return _Spot(label, min(hits)[2], "khong_ro")

    def _nearest(
        self, room: SwitchRoom, points: Sequence[Point], h: float, side: Side
    ) -> _Spot | None:
        planner = room.planner
        best: tuple[float, int, float, str] | None = None
        for index, (label, wall) in enumerate(planner.walls.items()):
            if wall_length(wall) < EPS:
                continue
            s0, s1 = room_segment(planner.geometry, wall)
            for k in range(int((s1 - s0) / STEP_M + EPS) + 1):
                at = round(s0 + k * STEP_M, 3)
                point = wall_point(planner.geometry, wall, at, 0.0)
                distance = min(math.hypot(point.x - x, point.y - y) for x, y in points)
                key = (round(distance, 3), index, at, label)
                if (best is None or key < best) and not self._blocked(room, label, wall, at, h):
                    best = key
        return None if best is None else _Spot(best[3], best[2], side)

    def locate(self, space_id: str, anchor: _Anchor, h: float) -> _Spot | None:
        room = self.rooms[space_id]
        if not room.planner.walls:
            return None
        if anchor.opening is None:
            return self._nearest(room, anchor.points, h, "loi_mo")
        return self._beside_door(room, anchor.opening, h) or self._nearest(
            room, anchor.points, h, "khong_ro"
        )

    # --- đặt một mặt ---------------------------------------------------------------------------

    def place(
        self,
        owner: str,
        key: str,
        kind: str,
        gangs: list[tuple[str, list[str]]],
        targets: Sequence[tuple[str, _Anchor]],
    ) -> bool:
        """Đặt mặt công tắc ở (phòng, cửa) đầu tiên còn chỗ; ghi lý do khi không đặt được."""
        switch = self.types[kind]
        for space_id, anchor in targets:
            spot = self.locate(space_id, anchor, switch.height_m)
            if spot is None:
                continue
            planner = self.rooms[space_id].planner
            z = planner.geometry.floor_z_m + switch.height_m
            point = wall_point(planner.geometry, planner.walls[spot.label], spot.at, z)
            planner.taken.append(TakenPoint(point.x, point.y, switch.height_m, False))
            self.plan.switches.append(
                PlannedSwitch(
                    key=key,
                    controls_space_id=owner,
                    space_id=space_id,
                    type_id=switch.type_id,
                    two_way=switch.kind == "dao_chieu",
                    gangs=gangs,
                    wall_ref=f"{spot.label}@{round(spot.at, ROUND_CM):.2f}",
                    x_m=point.x,
                    y_m=point.y,
                    height_m=switch.height_m,
                    side=spot.side,
                )
            )
            return True
        self.plan.unplaced[f"{owner}:{key}"] = (
            "phòng không có cửa hoặc lối mở để đặt công tắc"
            if not targets
            else "không còn đoạn tường trống gần cửa"
        )
        return False

    def targets(self, space_id: str) -> list[tuple[str, _Anchor]]:
        anchors = self.anchors(space_id)[:1]
        if not anchors:
            return []
        main = anchors[0]
        result = [(space_id, main)]
        if self.rooms[space_id].rule.outside_door:
            # WC nhiều cửa: ưu tiên cửa có phòng bên ngoài để công tắc nằm ngoài vùng ẩm.
            for anchor in self.anchors(space_id):
                other = self._other(space_id, anchor.opening) if anchor.opening else None
                if other is not None and self.rooms[other].rule.role != "ve_sinh":
                    return [(other, anchor), *result]
        return result

    def stair_targets(
        self, space_id: str
    ) -> tuple[list[tuple[str, _Anchor]], list[tuple[str, _Anchor]]]:
        """(chân thang, đầu thang). Phòng thang tầng trên chồng mặt bằng, không có thì tầng dưới; nhà chỉ
        có một phòng thang → cửa/lối mở thứ hai của chính phòng đó."""
        here = self.anchors(space_id)
        geometry = self.rooms[space_id].planner.geometry
        mine = Polygon([(p.x, p.y) for p in geometry.footprint]).buffer(0)
        others = []
        for other_id, other in sorted(self.rooms.items()):
            if other_id == space_id or other.rule.role != "cau_thang":
                continue
            rise = other.planner.geometry.floor_z_m - geometry.floor_z_m
            shape = Polygon([(p.x, p.y) for p in other.planner.geometry.footprint]).buffer(0)
            if abs(rise) > GEOMETRY_TOL_M and shape.intersects(mine):
                others.append((rise < 0, abs(rise), other_id))
        first = [(space_id, a) for a in here[:1]]
        if others:
            partner = min(others)[2]
            return first, [(partner, a) for a in self.anchors(partner)[:1]]
        if len(here) > 1:
            return first, [(space_id, here[1])]
        if here and here[0].opening is None:  # một lối mở: hai mép là chân và đầu thang
            a, b = here[0].points
            return [(space_id, _Anchor((a,)))], [(space_id, _Anchor((b,)))]
        return first, []


def plan_switches(
    rooms: Mapping[str, SwitchRoom],
    loads: Mapping[str, SwitchLoads],
    types: Sequence[SwitchType],
    params: Mapping[str, float],
) -> SwitchPlan:
    """Công tắc cả nhà (công tắc WC nằm ở phòng khác nên tính chung). ``types`` đủ ba loại."""
    planner = _Planner(rooms, types, params)
    order = sorted(
        (s for s in loads if s in rooms),
        key=lambda s: (
            rooms[s].rule.outside_door,
            s,
        ),  # công tắc phòng ở chọn chỗ trước công tắc WC
    )
    for space_id in order:
        load = loads[space_id]
        gangs: list[tuple[str, list[str]]] = [
            ("Đèn" if len(load.lights) == 1 else f"Đèn {i + 1}", list(ids))
            for i, ids in enumerate(load.lights)
        ]
        if load.fans:
            if load.fans_with_lights and gangs:
                gangs[0] = (f"{gangs[0][0]} + quạt hút", [*gangs[0][1], *load.fans])
            else:
                gangs.append(("Quạt hút", list(load.fans)))
        if gangs and rooms[space_id].rule.role == "cau_thang":
            foot, head = planner.stair_targets(space_id)
            size = planner.types["dao_chieu"].max_gangs
            number = 0
            for i in range(0, len(gangs), size):
                for targets in (foot, head):
                    number += 1
                    planner.place(
                        space_id, f"CT{number}", "dao_chieu", gangs[i : i + size], targets
                    )
        elif gangs:
            size = planner.types["thuong"].max_gangs
            targets = planner.targets(space_id)
            for number, i in enumerate(range(0, len(gangs), size), start=1):
                planner.place(space_id, f"CT{number}", "thuong", gangs[i : i + size], targets)
        for number, heater in enumerate(load.heaters, start=1):
            planner.place(
                space_id,
                f"CTNL{number}",
                "binh_nong_lanh",
                [("Bình nóng lạnh", [heater])],
                planner.targets(space_id),
            )
    return planner.plan
