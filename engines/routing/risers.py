"""Ứng viên trục đứng (docs/architecture.md §12.4 ``routing_list_riser_candidates``).

Engine thuần: nhận ``RoutingModel`` (kiến trúc + tủ đã duyệt), tham số playbook và
``quy_tac_tuyen_day``; trả danh sách ``RiserCandidate`` xếp theo điểm (thấp là tốt). Không I/O.

Ứng viên (§12.4):

- ``shaft_space``: phòng nhận diện là hộp kỹ thuật (``Space.space_type`` do quy tắc
  ``quy_tac_doi_tuong`` gán), trục tại tâm phòng;
- ``stair_wall``: tường trong của phòng cầu thang;
- ``wall_chase``: tường trong chồng thẳng hàng qua ≥ 2 tầng liên tiếp.

Điểm trục đặt lệch khỏi tim tường ``thickness/2 + CACH_TUONG_M`` vào phía có phòng trên nhiều tầng
nhất để nút trục nằm trong lưới đi tuyến (§12.3). Một ứng viên phải đi qua ≥ 2 tầng.

Điểm = tổng khoảng cách Manhattan (XY) từ trục tới các tủ + phạt quy tắc
(``chiều cao trục × he_so_chi_phi`` của vùng ``shaft``/``wall_chase`` trong playbook).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import shapely
from shapely.geometry import Polygon

from contracts.common import ErrorCode, Issue, MissingData, Point3, Severity
from contracts.playbook import DesignParameter
from contracts.project import Space, WallFace
from contracts.routing import RiserCandidate
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import (
    AXIS_TOL,
    COORD_EPS_M,
    GEOMETRY_TOL_M,
    OBSTACLE_CLEARANCE,
    WALL_OFFSET,
    RoutingModel,
    ZoneRule,
    infer_internal_walls,
    parse_routing_rules,
    routing_parameters,
)

RISER_NAMESPACE = uuid.UUID("3c9e7a1d-5b2f-5d48-8e6a-1f4b7c2d9e05")
# Nhãn chuẩn hóa (space_type_label) của loại không gian trong quy_tac_doi_tuong (§9.3)
SHAFT_SPACE_TYPE = "hop_ky_thuat"
STAIR_SPACE_TYPE = "cau_thang"
RISER_ZONE = {"shaft_space": "shaft", "stair_wall": "wall_chase", "wall_chase": "wall_chase"}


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
        self.rooms: dict[str, list[_Room]] = {}
        for space in sorted(model.spaces, key=lambda s: s.space_id):
            geometry = model.geometries.get(space.space_id)
            if geometry is None or len(geometry.footprint) < 3:
                continue
            polygon = Polygon([(p.x, p.y) for p in geometry.footprint])
            if not polygon.is_valid:
                polygon = polygon.buffer(0)
            test = polygon.buffer(-self.offset + COORD_EPS_M, join_style="mitre")
            if test.is_empty:
                continue
            shapely.prepare(test)
            self.rooms.setdefault(space.storey_id, []).append(_Room(space, space.storey_id, test))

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
            geometry = self.model.geometries[room.space.space_id]
            for wall in geometry.walls:
                if wall.is_external is True or _axis(wall) is None:
                    continue
                entry = walls.setdefault(wall.wall_id, (wall, set()))
                entry[1].add(room.space.space_type or "")
        return walls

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


def list_riser_candidates(
    model: RoutingModel,
    parameters: Sequence[DesignParameter],
    routing_rules: Sequence[Mapping[str, Any]],
    max_candidates: int | None = 5,
) -> tuple[list[RiserCandidate], list[Issue]]:
    """Ứng viên trục đứng xếp theo (số tầng có tủ không được phục vụ, điểm, riser_id).

    Thiếu tham số tuyến hoặc hệ số vùng của trục → ``PlaybookBlocked``.
    """
    values = routing_parameters(parameters)
    rules = parse_routing_rules(routing_rules)
    model = infer_internal_walls(model)  # M23: tường có phòng hai phía là tường trong
    finder = _Finder(model, values)
    panels = [p for p in model.panels if p.location is not None]
    panel_storeys = {p.storey_id for p in panels}

    seen: set[str] = set()
    ranked: list[tuple[int, float, RiserCandidate]] = []
    for raw in [*finder.shafts(), *finder.wall_candidates()]:
        x, y = round(raw.x, 3), round(raw.y, 3)
        rid = riser_id(raw.kind, raw.key, x, y)
        storey_ids = finder.storeys_at(x, y)
        if rid in seen or len(storey_ids) < 2:
            continue
        seen.add(rid)
        span_m = finder.elevation[storey_ids[-1]] - finder.elevation[storey_ids[0]]
        cost = _zone_cost(rules, riser_zone(raw.kind))
        distance = sum(
            abs(p.location.position_m.x - x) + abs(p.location.position_m.y - y)
            for p in panels
            if p.location is not None
        )
        uncovered = len(panel_storeys - set(storey_ids))
        breakdown = {
            "panel_distance_m": round(distance, 3),
            "rule_penalty": round(span_m * cost, 3),
            "uncovered_panel_storeys": float(uncovered),
        }
        candidate = RiserCandidate(
            riser_id=rid,
            kind=raw.kind,
            space_id=raw.space_id,
            host_id=raw.host_id,
            axis_point_m=Point3(x=x, y=y, z=finder.elevation[storey_ids[0]]),
            storey_ids=storey_ids,
            capacity_hint=None,
            score=round(distance + span_m * cost, 3),
            score_breakdown=breakdown,
        )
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
                message="Không ứng viên trục nào đi qua mọi tầng có tủ.",
                entity_type="riser",
                data={"panel_storey_ids": sorted(panel_storeys)},
            )
        )
    if max_candidates is not None:
        candidates = candidates[:max_candidates]
    return candidates, issues
