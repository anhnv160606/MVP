"""Ứng viên trục đứng (docs/architecture.md §12.4 ``routing_list_riser_candidates``).

Engine thuần: nhận ``RoutingModel`` (kiến trúc + tủ đã duyệt), tham số playbook và
``quy_tac_tuyen_day``; trả danh sách ``RiserCandidate`` xếp theo điểm (thấp là tốt). Không I/O.

Ứng viên (§12.4):

- ``shaft_space``: phòng nhận diện là hộp kỹ thuật (``Space.space_type`` do quy tắc
  ``quy_tac_doi_tuong`` gán), trục tại tâm phòng;
- ``stair_wall``: tường trong của phòng cầu thang;
- ``wall_chase``: tường trong chồng thẳng hàng qua ≥ 2 tầng liên tiếp.

M24: vùng sàn không có IfcSpace (``inferred_areas()``, dùng chung với đồ thị) cũng tính là chỗ trục
đi qua được. ``check_riser_point()`` kiểm tra điểm kỹ sư tự đặt (``kind="engineer"``).

Điểm trục đặt lệch khỏi tim tường ``thickness/2 + CACH_TUONG_M`` vào phía có phòng trên nhiều tầng
nhất để nút trục nằm trong lưới đi tuyến (§12.3). Một ứng viên phải đi qua ≥ 2 tầng.

Điểm = tổng khoảng cách Manhattan (XY) từ trục tới các tủ + phạt quy tắc
(``chiều cao trục × he_so_chi_phi`` của vùng ``shaft``/``wall_chase`` trong playbook).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import shapely
import shapely.ops
from shapely.geometry import Polygon

from contracts.common import ErrorCode, Issue, MissingData, Point3, Severity
from contracts.panels import Panel
from contracts.playbook import DesignParameter
from contracts.project import Space, WallFace
from contracts.routing import RiserCandidate, RiserCheck, RiserProblem
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import (
    AXIS_TOL,
    COORD_EPS_M,
    GEOMETRY_TOL_M,
    OBSTACLE_CLEARANCE,
    SHAFT_SPACE_TYPE,
    WALL_OFFSET,
    RoutingModel,
    ZoneRule,
    infer_internal_walls,
    inferred_areas,
    parse_routing_rules,
    routing_parameters,
    shaft_area,
    void_at,
)

RISER_NAMESPACE = uuid.UUID("3c9e7a1d-5b2f-5d48-8e6a-1f4b7c2d9e05")
# Nhãn chuẩn hóa (space_type_label) của loại không gian trong quy_tac_doi_tuong (§9.3)
STAIR_SPACE_TYPE = "cau_thang"
WC_SPACE_TYPE = "nha_ve_sinh"
RISER_ZONE = {"shaft_space": "shaft", "stair_wall": "wall_chase", "wall_chase": "wall_chase"}
RISER_ZONE["engineer"] = "wall_chase"  # M24; trong hộp kỹ thuật thì "shaft"


def riser_zone(kind: str) -> str:
    """Vùng (SegmentZone) của đoạn đứng trong trục: hộp kỹ thuật → ``shaft``, tường → ``wall_chase``."""
    return RISER_ZONE[kind]


def riser_id(kind: str, key: str, x: float, y: float) -> str:
    return str(uuid.uuid5(RISER_NAMESPACE, f"{kind}:{key}:{x:.3f}:{y:.3f}"))


@dataclass
class _Room:
    space: Space
    storey_id: str
    test: Any  # đa giác sàn co CACH_TUONG_M (như lưới đi tuyến), đã prepare
    walls: list[WallFace]


@dataclass
class _Raw:
    kind: str
    key: str
    space_id: str | None
    host_id: str | None
    x: float
    y: float


def _zone_cost(rules: Mapping[str, ZoneRule], zone: str) -> float:
    rule = rules.get(zone)
    if rule is None or rule.cost is None:
        raise PlaybookBlocked(
            [
                MissingData(
                    entity_type="routing_rule",
                    entity_id=zone,
                    field="he_so_chi_phi",
                    source="playbook",
                    reason="Thiếu hệ số chi phí vùng đi tuyến (quy_tac_tuyen_day)",
                )
            ]
        )
    return rule.cost


RISER_NUDGE_STEPS = 6  # số bước CACH_TUONG_M thử dời trục ra khỏi hình chiếu dầm/cột (M23)


class _Finder:
    def __init__(self, model: RoutingModel, values: Mapping[str, float]):
        self.model = model
        self.offset = values[WALL_OFFSET]
        clearance = values[OBSTACLE_CLEARANCE]
        # M23: hình chiếu bằng của dầm/cột (nới khoảng cách vật cản) — trục đứng không được xuyên
        self.blockers = [
            shapely.box(
                o.bbox.min.x - clearance,
                o.bbox.min.y - clearance,
                o.bbox.max.x + clearance,
                o.bbox.max.y + clearance,
            )
            for o in sorted(model.obstacles, key=lambda o: o.element_id)
            if o.bbox is not None
        ]
        self.storeys = sorted(model.storeys, key=lambda s: (s.elevation_m, s.storey_id))
        self.elevation = {s.storey_id: s.elevation_m for s in self.storeys}
        # M24: chỗ thông tầng không có sàn, kể cả khi IFC vẽ phòng phủ lên
        shafts = shaft_area(model.spaces, model.geometries)
        self.voids = {
            s.storey_id: void_at(model.geometries, s.elevation_m, shafts) for s in self.storeys
        }
        self.rooms: dict[str, list[_Room]] = {}
        modeled: dict[str, list[Space]] = {}
        for space in sorted(model.spaces, key=lambda s: s.space_id):
            geometry = model.geometries.get(space.space_id)
            if geometry is None or len(geometry.footprint) < 3:
                continue
            polygon = Polygon([(p.x, p.y) for p in geometry.footprint])
            if not polygon.is_valid:
                polygon = polygon.buffer(0)
            modeled.setdefault(space.storey_id, []).append(space)
            self._add_room(space, polygon, geometry.walls)
        below: list[Space] = []
        for storey in self.storeys:
            spaces = modeled.get(storey.storey_id, [])
            for area in inferred_areas(model.geometries, storey, spaces, below, storey.elevation_m):
                self._add_room(area.space, area.polygon, area.walls)
            below = spaces

    def _add_room(self, space: Space, polygon: Any, walls: Sequence[WallFace]) -> None:
        test = polygon.buffer(-self.offset + COORD_EPS_M, join_style="mitre")
        test = test.difference(self.voids.get(space.storey_id, shapely.Polygon()))
        if test.is_empty:
            return
        shapely.prepare(test)
        self.rooms.setdefault(space.storey_id, []).append(
            _Room(space, space.storey_id, test, list(walls))
        )

    def covering(self, storey_id: str, x: float, y: float) -> _Room | None:
        point = shapely.Point(x, y)
        for room in self.rooms.get(storey_id, []):
            if room.test.covers(point):
                return room
        return None

    def storeys_at(self, x: float, y: float) -> list[str]:
        """Các tầng liên tiếp (theo cao độ) có phòng chứa điểm; lấy dải dài nhất."""
        best: list[str] = []
        run: list[str] = []
        for storey in self.storeys:
            if storey.storey_id not in self.rooms:
                continue  # tầng không có phòng (ví dụ tầng mái trống) không cắt dải
            if self.covering(storey.storey_id, x, y) is not None:
                run.append(storey.storey_id)
                if len(run) > len(best):
                    best = list(run)
            else:
                run = []
        return best

    # --- ứng viên thô ----------------------------------------------------------------

    def shafts(self) -> list[_Raw]:
        result: list[_Raw] = []
        used: set[tuple[str, str]] = set()
        for storey in self.storeys:
            for room in self.rooms.get(storey.storey_id, []):
                if room.space.space_type != SHAFT_SPACE_TYPE:
                    continue
                if (storey.storey_id, room.space.space_id) in used:
                    continue  # hộp kỹ thuật chồng lên hộp đã có ứng viên
                point = room.test.centroid
                if not room.test.covers(point):
                    point = room.test.representative_point()
                x, y = float(point.x), float(point.y)
                for storey_id in self.storeys_at(x, y):
                    other = self.covering(storey_id, x, y)
                    if other is not None and other.space.space_type == SHAFT_SPACE_TYPE:
                        used.add((storey_id, other.space.space_id))
                result.append(
                    _Raw("shaft_space", room.space.space_id, room.space.space_id, None, x, y)
                )
        return result

    def _wall_point(self, wall: WallFace, lo: float, hi: float) -> tuple[float, float] | None:
        """Điểm trục cạnh tường (giữa đoạn [lo, hi] dọc tường), lệch về phía phủ nhiều tầng nhất."""
        along_x = _axis(wall) == "x"
        mid = (lo + hi) / 2
        shift = wall.thickness_m / 2 + self.offset + COORD_EPS_M
        line = (wall.start.y + wall.end.y) / 2 if along_x else (wall.start.x + wall.end.x) / 2
        options: list[tuple[int, float, int, float, float]] = []
        # M23: điểm sát tường thường nằm dưới dầm dọc tường → dời dần ra xa tường / dọc tường
        # (bước CACH_TUONG_M) tới điểm không nằm trong hình chiếu dầm/cột
        for k, sign in enumerate((1.0, -1.0)):
            for out in range(RISER_NUDGE_STEPS + 1):
                for slide in sorted(range(-RISER_NUDGE_STEPS, RISER_NUDGE_STEPS + 1), key=abs):
                    a = mid + slide * self.offset
                    if not lo + self.offset <= a <= hi - self.offset:
                        continue
                    b = line + sign * (shift + out * self.offset)
                    x, y = (a, b) if along_x else (b, a)
                    if self._blocked(x, y):
                        continue
                    moved = abs(out) + abs(slide)
                    options.append((-len(self.storeys_at(x, y)), moved, k, x, y))
                    break
        if not options:
            return None
        best = min(options)
        if best[0] > -2:
            return None
        return best[3], best[4]

    def _blocked(self, x: float, y: float) -> bool:
        point = shapely.Point(x, y)
        return any(box.covers(point) for box in self.blockers)

    def _walls(self, storey_id: str) -> dict[str, tuple[WallFace, set[str]]]:
        """Tường trong song song trục của tầng → loại các phòng kề."""
        walls: dict[str, tuple[WallFace, set[str]]] = {}
        for room in self.rooms.get(storey_id, []):
            for wall in room.walls:
                if _axis(wall) is None:
                    continue
                if wall.is_external is True and not self._indoor_both_sides(storey_id, wall):
                    continue
                entry = walls.setdefault(wall.wall_id, (wall, set()))
                entry[1].add(room.space.space_type or "")
        return walls

    def _indoor_both_sides(self, storey_id: str, wall: WallFace) -> bool:
        """Cờ ngoài của IFC sai khi giữa tường cả hai phía đều là phòng hoặc vùng suy ra (M24)."""
        shift = wall.thickness_m / 2 + self.offset + COORD_EPS_M
        mid, line = sum(_span(wall)) / 2, _line(wall)
        for sign in (1.0, -1.0):
            point = (mid, line + sign * shift)
            x, y = point if _axis(wall) == "x" else point[::-1]
            if self.covering(storey_id, x, y) is None:
                return False
        return True

    # --- điểm kỹ sư đặt (M24) ----------------------------------------------------------

    def floor(self, storey_id: str) -> Any:
        return shapely.union_all([r.test for r in self.rooms.get(storey_id, [])])

    def wall_beside(self, storey_id: str, x: float, y: float) -> WallFace | None:
        """Tường gần nhất mà trục còn áp sát được (trong một bước ``CACH_TUONG_M``)."""
        point = shapely.Point(x, y)
        found: list[tuple[float, str, WallFace]] = []
        for room in self.rooms.get(storey_id, []):
            for wall in room.walls:
                line = shapely.LineString([(wall.start.x, wall.start.y), (wall.end.x, wall.end.y)])
                gap = line.distance(point) - wall.thickness_m / 2
                if gap <= 2 * self.offset + GEOMETRY_TOL_M:
                    found.append((gap, wall.wall_id, wall))
        return min(found, key=lambda f: f[:2])[2] if found else None

    def wall_candidates(self) -> list[_Raw]:
        by_storey = [(s.storey_id, self._walls(s.storey_id)) for s in self.storeys]
        by_storey = [(sid, walls) for sid, walls in by_storey if walls or sid in self.rooms]
        result: list[_Raw] = []
        chained: set[str] = set()
        for i, (_storey_id, walls) in enumerate(by_storey):
            for wall_id in sorted(walls):
                wall, space_types = walls[wall_id]
                if STAIR_SPACE_TYPE in space_types:
                    span = _span(wall)
                    point = self._wall_point(wall, *span)
                    if point is not None:
                        result.append(_Raw("stair_wall", wall_id, None, wall_id, *point))
                if wall_id in chained:
                    continue
                lo, hi = _span(wall)
                count = 1
                for _next_id, upper in by_storey[i + 1 :]:
                    match = _stacked(wall, lo, hi, upper.values())
                    if match is None:
                        break
                    other, lo, hi = match
                    chained.add(other.wall_id)
                    count += 1
                if count >= 2 and hi - lo > 2 * self.offset:
                    point = self._wall_point(wall, lo, hi)
                    if point is not None:
                        result.append(_Raw("wall_chase", wall_id, None, wall_id, *point))
        return result


def _axis(wall: WallFace) -> str | None:
    dx, dy = abs(wall.end.x - wall.start.x), abs(wall.end.y - wall.start.y)
    length = max(dx, dy)
    if length <= COORD_EPS_M:
        return None
    if dy <= AXIS_TOL * length:
        return "x"
    if dx <= AXIS_TOL * length:
        return "y"
    return None  # tường xiên: không làm trục


def _span(wall: WallFace) -> tuple[float, float]:
    if _axis(wall) == "x":
        return min(wall.start.x, wall.end.x), max(wall.start.x, wall.end.x)
    return min(wall.start.y, wall.end.y), max(wall.start.y, wall.end.y)


def _line(wall: WallFace) -> float:
    if _axis(wall) == "x":
        return (wall.start.y + wall.end.y) / 2
    return (wall.start.x + wall.end.x) / 2


def _stacked(
    wall: WallFace, lo: float, hi: float, upper: Any
) -> tuple[WallFace, float, float] | None:
    """Tường tầng trên cùng phương, cùng tuyến (sai số hình học) và chồng lấn đoạn [lo, hi]."""
    best: tuple[float, WallFace, float, float] | None = None
    for other, _space_types in sorted(upper, key=lambda w: w[0].wall_id):
        if _axis(other) != _axis(wall) or abs(_line(other) - _line(wall)) > GEOMETRY_TOL_M:
            continue
        o_lo, o_hi = _span(other)
        new_lo, new_hi = max(lo, o_lo), min(hi, o_hi)
        if new_hi - new_lo <= COORD_EPS_M:
            continue
        if best is None or new_hi - new_lo > best[0]:
            best = (new_hi - new_lo, other, new_lo, new_hi)
    return None if best is None else (best[1], best[2], best[3])


def _scored(
    finder: _Finder,
    panels: Sequence[Panel],
    rules: Mapping[str, ZoneRule],
    raw: _Raw,
    zone: str,
    storey_ids: list[str],
    needed: set[str],
) -> RiserCandidate:
    """``needed``: tầng trục phải tới (tầng có tủ, tầng có thiết bị của mạch qua tầng)."""
    x, y = raw.x, raw.y
    span_m = finder.elevation[storey_ids[-1]] - finder.elevation[storey_ids[0]]
    cost = _zone_cost(rules, zone)
    distance = sum(
        abs(p.location.position_m.x - x) + abs(p.location.position_m.y - y)
        for p in panels
        if p.location is not None
    )
    uncovered = len(needed - set(storey_ids))
    return RiserCandidate(
        riser_id=riser_id(raw.kind, raw.key, x, y),
        kind=raw.kind,
        space_id=raw.space_id,
        host_id=raw.host_id,
        axis_point_m=Point3(x=x, y=y, z=finder.elevation[storey_ids[0]]),
        storey_ids=storey_ids,
        capacity_hint=None,
        score=round(distance + span_m * cost, 3),
        score_breakdown={
            "panel_distance_m": round(distance, 3),
            "rule_penalty": round(span_m * cost, 3),
            "uncovered_panel_storeys": float(uncovered),
        },
    )


def check_riser_point(
    model: RoutingModel,
    parameters: Sequence[DesignParameter],
    routing_rules: Sequence[Mapping[str, Any]],
    x: float,
    y: float,
    supplied_storeys: Collection[str] = (),
) -> RiserCheck:
    """M24: điểm kỹ sư bấm có làm trục nối mọi tầng có tủ được không.

    ``supplied_storeys``: tầng có thiết bị của mạch lấy điện từ tủ ở tầng khác, trục cũng phải tới.

    Điểm nằm trong tường, sát tường hoặc dưới dầm/cột được dời tới chỗ đi được gần nhất, tối đa
    ``RISER_NUDGE_STEPS`` bước ``CACH_TUONG_M``. Tường bao vẫn đặt được. Khoảng thông tầng
    (``CeilingZone``) không có sàn nên không đặt được.
    """
    values = routing_parameters(parameters)
    rules = parse_routing_rules(routing_rules)
    finder = _Finder(model, values)
    panels = [p for p in model.panels if p.location is not None]
    targets = {p.storey_id for p in panels} | set(supplied_storeys)
    levels = [i for i, s in enumerate(finder.storeys) if s.storey_id in targets]
    if len(levels) < 2:
        return RiserCheck(
            fits=False,
            problem=RiserProblem(
                reason="single_storey", message="các tủ ở cùng một tầng nên không cần trục đứng"
            ),
        )
    needed = [
        s
        for i, s in enumerate(finder.storeys[levels[0] : levels[-1] + 1], start=levels[0])
        if i in levels or s.storey_id in finder.rooms
    ]
    point = shapely.Point(x, y)
    reach = RISER_NUDGE_STEPS * finder.offset
    floors = [finder.floor(s.storey_id) for s in needed]
    for storey, floor in zip(needed, floors, strict=True):
        if floor.is_empty or floor.distance(point) > reach:
            void = finder.voids[storey.storey_id].covers(point)
            return RiserCheck(
                fits=False,
                problem=RiserProblem(
                    reason="no_floor",
                    storey_id=storey.storey_id,
                    message=f"{storey.name} là khoảng thông tầng, không có sàn ở điểm này"
                    if void
                    else f"{storey.name} không có phòng hay hành lang ở điểm này",
                ),
            )
    # co 1 mm: tọa độ trục làm tròn 1 mm vẫn nằm trong vùng đi được
    free = shapely.intersection_all(floors).difference(shapely.union_all(finder.blockers))
    free = free.buffer(-COORD_EPS_M, join_style="mitre")
    if free.is_empty or free.distance(point) > reach:
        return RiserCheck(
            fits=False,
            problem=RiserProblem(
                reason="blocked", message="vướng tường, dầm hoặc cột ở ít nhất một tầng"
            ),
        )
    nearest = shapely.ops.nearest_points(free, point)[0]
    px, py = round(float(nearest.x), 3), round(float(nearest.y), 3)
    rooms = [finder.covering(s.storey_id, px, py) for s in needed]
    shaft = next((r for r in rooms if r and r.space.space_type == SHAFT_SPACE_TYPE), None)
    wall = finder.wall_beside(needed[0].storey_id, px, py)
    raw = _Raw(
        "engineer",
        "engineer",
        shaft.space.space_id if shaft else None,
        wall.wall_id if wall else None,
        px,
        py,
    )
    warnings = [
        f"{s.name}: trục nằm trong nhà vệ sinh"
        for s, r in zip(needed, rooms, strict=True)
        if r is not None and r.space.space_type == WC_SPACE_TYPE
    ]
    if shaft is None and wall is None:
        warnings.append("trục không sát tường, cần hộp che riêng")
    zone = "shaft" if shaft else riser_zone("engineer")
    riser = _scored(finder, panels, rules, raw, zone, [s.storey_id for s in needed], targets)
    moved = round(point.distance(shapely.Point(px, py)), 3)
    return RiserCheck(fits=True, riser=riser, moved_m=moved, warnings=warnings)


def list_riser_candidates(
    model: RoutingModel,
    parameters: Sequence[DesignParameter],
    routing_rules: Sequence[Mapping[str, Any]],
    max_candidates: int | None = 5,
    supplied_storeys: Collection[str] = (),
) -> tuple[list[RiserCandidate], list[Issue]]:
    """Ứng viên trục đứng xếp theo (số tầng cần cấp điện không được phục vụ, điểm, riser_id).

    Tầng cần cấp điện = tầng có tủ + ``supplied_storeys`` (xem ``check_riser_point``).

    Thiếu tham số tuyến hoặc hệ số vùng của trục → ``PlaybookBlocked``.
    """
    values = routing_parameters(parameters)
    rules = parse_routing_rules(routing_rules)
    model = infer_internal_walls(model)  # M23: tường có phòng hai phía là tường trong
    finder = _Finder(model, values)
    panels = [p for p in model.panels if p.location is not None]
    targets = {p.storey_id for p in panels} | set(supplied_storeys)

    seen: set[str] = set()
    ranked: list[tuple[int, float, RiserCandidate]] = []
    for raw in [*finder.shafts(), *finder.wall_candidates()]:
        x, y = round(raw.x, 3), round(raw.y, 3)
        rid = riser_id(raw.kind, raw.key, x, y)
        storey_ids = finder.storeys_at(x, y)
        if rid in seen or len(storey_ids) < 2:
            continue
        seen.add(rid)
        candidate = _scored(
            finder, panels, rules, replace(raw, x=x, y=y), riser_zone(raw.kind), storey_ids, targets
        )
        uncovered = int(candidate.score_breakdown["uncovered_panel_storeys"])
        ranked.append((uncovered, candidate.score, candidate))
    ranked.sort(key=lambda item: (item[0], item[1], item[2].riser_id))
    candidates = [c for _u, _s, c in ranked]
    issues: list[Issue] = []
    if not candidates:
        issues.append(
            Issue(
                code=ErrorCode.NO_ROUTE.value,
                severity=Severity.WARNING,
                message=(
                    "Không có ứng viên trục đứng đi qua ≥ 2 tầng (hộp kỹ thuật, tường cầu thang, "
                    "tường chồng thẳng hàng)."
                ),
                entity_type="riser",
            )
        )
    elif candidates[0].score_breakdown["uncovered_panel_storeys"] > 0:
        issues.append(
            Issue(
                code=ErrorCode.NO_ROUTE.value,
                severity=Severity.WARNING,
                message="Không ứng viên trục nào đi qua mọi tầng cần cấp điện.",
                entity_type="riser",
                data={"panel_storey_ids": sorted(targets)},
            )
        )
    if max_candidates is not None:
        candidates = candidates[:max_candidates]
    return candidates, issues
