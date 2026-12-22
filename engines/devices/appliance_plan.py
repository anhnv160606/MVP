"""Điều hòa, bình nóng lạnh, quạt hút theo quy tắc hình học (docs/architecture.md §10.13, F051).

Engine thuần, tất định, không LLM. Mỗi lớp đầu cuối có một hoặc nhiều ``quy_tac_dat_thiet_bi``, thử theo
ưu tiên; quy tắc đầu tiên có vị trí hợp lệ được dùng. Quy tắc lọc theo câu trả lời phiếu khảo sát (kiểu
máy); kiểu không có quy tắc → không đặt, trả lý do cho kỹ sư.

* Gắn tường: dò dọc mọi tường giáp phòng. Hình chữ nhật (thân máy + khoảng cách hai bên + điểm chờ bên
  cạnh) phải nằm trong phòng, không đè cửa, ngoài vùng khu tắm (khi đáy máy thấp hơn
  ``BO_TRI_VUNG_AM_CAO_M``), đủ khoảng trống phía trước, không bị nội thất cao chắn, cách thiết bị khác.
* Gắn trần: lưới trong mặt bằng, cách tường/đèn/thiết bị khác.
* Chọn theo thứ tự ưu tiên (so sánh từ điển, không có trọng số): xem ``AppliancePlanner._wall_score``,
  ``AppliancePlanner._ceiling_score``.

Mọi khoảng cách, cao độ lấy từ playbook; hằng số trong file chỉ là độ phân giải/dung sai hình học.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from pydantic import JsonValue
from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry

from contracts.common import Dimensions
from contracts.placement import (
    AppliancePlan,
    FurnitureItem,
    PlannedAppliance,
    UnplacedAppliance,
)
from contracts.playbook import ApplianceRule, DesignParameter, FurnitureRule
from contracts.project import Opening, Space, SpaceGeometry, WallFace
from engines.ceiling import mounting_area
from engines.devices.furniture import classify
from engines.devices.outlet_candidates import room_segment
from engines.devices.outlet_plan import SHOWER_ZONE_1, WET_ZONE_2
from engines.devices.slots import ROUND_CM, faces_room, wall_labels, wall_length, wall_point
from engines.validation.placements import GEOMETRY_TOL_M

WET_HEIGHT = "BO_TRI_VUNG_AM_CAO_M"
APPLIANCE_PARAMETERS = (SHOWER_ZONE_1, WET_ZONE_2, WET_HEIGHT)
LABEL_PREFIX = {
    "dieu_hoa": "DH",
    "binh_nong_lanh": "NL",
    "quat_hut": "QH",
    "den_suoi": "DS",
    "dan_nong": "DN",
}
STEP_M = 0.05  # bước dò dọc tường / lưới trần (độ phân giải hình học)
WALL_STACK_M = 0.5  # lớp ốp + tường kết cấu chồng nhau coi là một tường khi tìm tường ngoài
PARTITION_MIN_M2 = (
    0.01  # phần tường lẹm vào phòng nhỏ hơn mức này là sai số vẽ IfcSpace, không phải vách
)
RAY_M = 100.0  # tia dò: dài hơn mọi nhà phố
BUCKET_M = 0.1  # gộp khoảng cách gần bằng nhau để tiêu chí sau được xét
THROW_BUCKET_M = 0.5
EPS = 1e-6

REASON_TEXT: dict[str, str] = {
    "khong_co_tuong": "không đọc được tường của phòng",
    "khong_co_tran": "phòng không có trần/sàn trên",
    "loai_may": "kiểu máy chọn trong phiếu khảo sát chưa có quy tắc đặt tự động",
    "ngoai_phong": "không đoạn tường nào đủ rộng",
    "tran_thap": "trần thấp, không đủ chiều cao lắp",
    "cua": "vướng cửa đi/cửa sổ",
    "vach_ngan": "vướng vách ngăn bên trong phòng",
    "vung_tam": "nằm trong vùng sen/bồn tắm",
    "bi_chan": "khoảng trống phía trước không đủ hoặc bị nội thất cao chắn",
    "gan_thiet_bi": "quá gần thiết bị hoặc đèn khác",
    "tuong_trong": "phòng không có tường ngoài phù hợp",
}


def appliance_parameters(
    parameters: Mapping[str, DesignParameter],
) -> tuple[dict[str, float], list[str]]:
    """(giá trị, mã thiếu) của tham số vùng khu tắm."""
    found = {
        code: float(p.value_num)
        for code in APPLIANCE_PARAMETERS
        if (p := parameters.get(code)) is not None and p.value_num is not None
    }
    return found, [c for c in APPLIANCE_PARAMETERS if c not in found]


@dataclass(frozen=True)
class ApplianceSlot:
    """Một máy cần đặt. ``emit=False``: máy kỹ sư đã xóa — vẫn chiếm chỗ để máy còn lại không nhảy
    vào vị trí đó khi chạy lại, nhưng không được trả về."""

    label: str
    terminal_class_id: str
    requirement_id: str | None
    emit: bool = True


@dataclass(frozen=True)
class Occupied:
    """Thiết bị cố định đã có trong phòng (IFC kiến trúc hoặc kỹ sư thêm/khóa)."""

    terminal_class_id: str | None
    x: float
    y: float
    z: float


@dataclass(frozen=True)
class RoomApplianceInputs:
    space: Space
    geometry: SpaceGeometry
    openings: Sequence[Opening]
    furniture: Sequence[FurnitureItem]  # nội thất của phòng
    sizes: Mapping[str, Dimensions]  # lớp đầu cuối → kích thước máy (quy_tac_cao_do_lap_dat)
    # Mọi tường cắt qua cao độ tầng: xác định tường ngoài và vách ngăn nằm trong phòng (IfcSpace gộp WC
    # với sảnh đệm vẫn có vách và cửa bên trong, không thuộc tường bao phòng).
    storey_walls: Sequence[WallFace] = ()
    lights: Sequence[tuple[float, float]] = ()  # vị trí đèn tính toán
    occupied: Sequence[Occupied] = ()
    answers: Mapping[tuple[str, str | None], JsonValue] = field(default_factory=dict)


@dataclass(frozen=True)
class _Body:
    terminal_class_id: str | None
    x: float
    y: float
    z: float
    half_width: float
    half_height: float


@dataclass(frozen=True)
class _Spot:
    score: tuple[float, ...]
    planned: PlannedAppliance
    body: _Body


def answer_values(
    answers: Mapping[tuple[str, str | None], JsonValue], question_id: str, space_id: str
) -> list[str]:
    value = answers.get((question_id, space_id))
    if value is None:
        value = answers.get((question_id, None))
    if value is None or value == "":
        return []
    return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def applicable_rules(
    rules: Sequence[ApplianceRule],
    terminal_class_id: str,
    answers: Mapping[tuple[str, str | None], JsonValue],
    space_id: str,
) -> list[ApplianceRule]:
    """Quy tắc của lớp đầu cuối hợp với câu trả lời phiếu khảo sát, theo ưu tiên."""
    found = []
    for rule in sorted(rules, key=lambda r: (r.priority, r.rule_id)):
        if rule.terminal_class_id != terminal_class_id:
            continue
        if rule.question_id is not None:
            chosen = answer_values(answers, rule.question_id, space_id)
            if not chosen and not rule.when_unanswered:
                continue
            if chosen and not set(chosen) & set(rule.allowed_answers):
                continue
        found.append(rule)
    return found


def _polygon(points: Sequence[tuple[float, float]]) -> BaseGeometry:
    polygon = Polygon(points)
    return polygon if polygon.is_valid else polygon.buffer(0)


class AppliancePlanner:
    def __init__(
        self,
        inputs: RoomApplianceInputs,
        furniture_rules: Sequence[FurnitureRule],
        params: Mapping[str, float],
    ):
        self.inputs = inputs
        self.params = params
        self.geometry = inputs.geometry
        self.room = _polygon([(p.x, p.y) for p in inputs.geometry.footprint])
        self.room_tol = self.room.buffer(GEOMETRY_TOL_M)
        self.floor = inputs.geometry.floor_z_m
        self.ceiling = inputs.geometry.ceiling_z_m or inputs.geometry.slab_above_bottom_z_m
        self.partitions = self._partitions()
        self.free = self.room
        for shape, _low, _high in self.partitions:
            self.free = self.free.difference(shape)
        self.kinds: dict[str, list[BaseGeometry]] = {}
        self.tall: list[BaseGeometry] = []
        self.zones: list[tuple[BaseGeometry, float]] = []
        classified = classify(inputs.furniture, furniture_rules)
        for item in sorted(inputs.furniture, key=lambda i: i.element_id):
            rule = classified.get(item.element_id)
            if rule is None or len(item.outline) < 3:
                continue
            outline = _polygon([(p.x, p.y) for p in item.outline])
            self.kinds.setdefault(rule.furniture_kind, []).append(outline)
            if rule.tall:
                self.tall.append(outline)
            if rule.wet_zone == "bon_tam":
                self.zones.append((outline, params[WET_ZONE_2]))
            elif rule.wet_zone == "sen_khong_khay":
                self.zones.append((outline.centroid, params[SHOWER_ZONE_1]))
        self.doors = [(_midpoint(o), o) for o in inputs.openings if o.kind == "door"]
        self.bodies: list[_Body] = []
        for other in inputs.occupied:
            size = inputs.sizes.get(other.terminal_class_id or "")
            self.bodies.append(
                _Body(
                    other.terminal_class_id,
                    other.x,
                    other.y,
                    other.z,
                    size.width_m / 2 if size else 0.0,
                    size.height_m / 2 if size else 0.0,
                )
            )

    def _partitions(self) -> list[tuple[BaseGeometry, float, float]]:
        """(mặt bằng, đáy, đỉnh so với sàn) của vách nằm bên trong phòng."""
        inner = self.room.buffer(-GEOMETRY_TOL_M)
        found: list[tuple[BaseGeometry, float, float]] = []
        for wall in self.inputs.storey_walls:
            axis = LineString([(wall.start.x, wall.start.y), (wall.end.x, wall.end.y)])
            shape = axis.buffer(wall.thickness_m / 2, cap_style="flat")
            if shape.intersection(inner).area > PARTITION_MIN_M2:
                low = wall.start.z - self.floor
                found.append((shape, low, low + wall.height_m))
        return found

    def _hits_partition(self, shape: BaseGeometry, bottom: float, top: float) -> bool:
        return any(
            low < top - EPS and high > bottom + EPS and shape.intersection(wall).area > EPS
            for wall, low, high in self.partitions
        )

    # --- điều kiện chung -------------------------------------------------------------------

    def _wet(self, shape: BaseGeometry, rule: ApplianceRule, bottom_m: float) -> bool:
        if not rule.avoid_wet_zone or bottom_m >= self.params[WET_HEIGHT] - EPS:
            return False
        return any(shape.distance(zone) < distance - EPS for zone, distance in self.zones)

    def _crowded(self, body: _Body, rule: ApplianceRule) -> bool:
        for other in self.bodies:
            distance = math.hypot(other.x - body.x, other.y - body.y)
            if other.terminal_class_id == body.terminal_class_id:
                if distance < rule.spacing_m - EPS:
                    return True
            elif (
                abs(other.z - body.z) < other.half_height + body.half_height
                and distance < other.half_width + body.half_width + rule.side_clearance_m - EPS
            ):
                return True
        return False

    def _source(self, rule: ApplianceRule, x: float, y: float) -> tuple[float, float]:
        """(1 nếu vách ngăn chắn giữa, khoảng cách) tới nội thất mốc tốt nhất của loại mốc đầu tiên có
        trong phòng; không có mốc → (0, 0)."""
        point = Point(x, y)
        for kind in rule.near_kinds:
            if kind in self.kinds:
                return min(
                    (
                        float(
                            any(
                                LineString([point, shape.centroid]).intersects(wall)
                                for wall, _low, _high in self.partitions
                            )
                        ),
                        _bucket(shape.distance(point), BUCKET_M),
                    )
                    for shape in self.kinds[kind]
                )
        return 0.0, 0.0

    def _door_distance(self, x: float, y: float) -> float:
        return min((math.hypot(x - d[0], y - d[1]) for d, _o in self.doors), default=0.0)

    def _same_kind_distance(self, body: _Body) -> float:
        return min(
            (
                math.hypot(o.x - body.x, o.y - body.y)
                for o in self.bodies
                if o.terminal_class_id == body.terminal_class_id
            ),
            default=0.0,
        )

    # --- gắn tường ---------------------------------------------------------------------------

    def is_exterior(self, wall: WallFace, x: float, y: float, nx: float, ny: float) -> bool:
        """Tường ngoài: từ mặt tường đi ra xa phòng không gặp tường nào khác của tầng.
        ``IsExternal`` của IFC chỉ tin khi là False (Revit hay xuất True cho mọi tường)."""
        if wall.is_external is False:
            return False
        skip = max(wall.thickness_m, WALL_STACK_M)
        ray = LineString([(x - nx * skip, y - ny * skip), (x - nx * RAY_M, y - ny * RAY_M)])
        return not any(
            ray.intersects(LineString([(w.start.x, w.start.y), (w.end.x, w.end.y)]))
            for w in self.inputs.storey_walls
        )

    def _throw(self, x: float, y: float, nx: float, ny: float) -> float:
        """Khoảng trống phía trước tới biên phòng đối diện."""
        start = (x + nx * GEOMETRY_TOL_M, y + ny * GEOMETRY_TOL_M)
        hit = LineString([start, (x + nx * RAY_M, y + ny * RAY_M)]).intersection(self.free)
        parts = list(hit.geoms) if isinstance(hit, MultiLineString) else [hit]
        for part in parts:
            if part.distance(Point(start)) < GEOMETRY_TOL_M:
                return float(part.length) + GEOMETRY_TOL_M
        return 0.0

    def lowered(self, rule: ApplianceRule) -> ApplianceRule | None:
        """N4: trần thấp hơn quy tắc → cao độ tâm máy cao nhất còn lắp được (hạ tối đa một chiều cao
        máy so với quy tắc); None nếu phải hạ nhiều hơn thế."""
        if self.ceiling is None or rule.height_m is None or rule.mounting == "tran":
            return None
        size = self.inputs.sizes[rule.terminal_class_id]
        highest = self.ceiling - self.floor - rule.ceiling_clearance_m - size.height_m / 2
        highest = math.floor(highest * 100 + EPS) / 100
        if highest >= rule.height_m or highest < rule.height_m - size.height_m:
            return None
        return rule.model_copy(update={"height_m": highest})

    def wall_spots(self, rule: ApplianceRule, slot: ApplianceSlot) -> tuple[list[_Spot], list[str]]:
        size = self.inputs.sizes[rule.terminal_class_id]
        assert rule.height_m is not None
        bottom, top = rule.height_m - size.height_m / 2, rule.height_m + size.height_m / 2
        if self.ceiling is not None and (
            self.floor + top + rule.ceiling_clearance_m > self.ceiling + EPS
        ):
            return [], ["tran_thap"]
        spots: list[_Spot] = []
        reasons: list[str] = []
        for index, (label, wall) in enumerate(wall_labels(self.geometry).items()):
            length = wall_length(wall)
            if length < EPS:
                continue
            ux, uy = (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length
            s0, s1 = room_segment(self.geometry, wall)
            for k in range(int((s1 - s0) / STEP_M + EPS) + 1):
                at = round(s0 + k * STEP_M, ROUND_CM)
                found = self._wall_spot(
                    rule, slot, size, bottom, top, wall, label, index, at, ux, uy, (s0 + s1) / 2
                )
                if isinstance(found, str):
                    reasons.append(found)
                elif found is not None:
                    spots.append(found)
        return spots, reasons or ["khong_co_tuong"]

    def _wall_spot(
        self,
        rule: ApplianceRule,
        slot: ApplianceSlot,
        size: Dimensions,
        bottom: float,
        top: float,
        wall: WallFace,
        label: str,
        index: int,
        at: float,
        ux: float,
        uy: float,
        middle: float,
    ) -> _Spot | str | None:
        if not 0 <= at <= wall_length(wall) or not faces_room(self.geometry, wall, at):
            return None
        assert rule.height_m is not None
        point = wall_point(self.geometry, wall, at, self.floor + rule.height_m)
        x, y = point.x, point.y
        ax, ay = wall.start.x + ux * at, wall.start.y + uy * at
        if abs((x - ax) * ux + (y - ay) * uy) > GEOMETRY_TOL_M or (
            math.hypot(x - ax, y - ay) > wall.thickness_m + GEOMETRY_TOL_M
        ):
            return "ngoai_phong"  # biên phòng lùi khỏi tường ở đoạn này (hộp kỹ thuật, ốp tường)
        nx, ny = -uy, ux
        probe = 2 * GEOMETRY_TOL_M
        if not self.room.covers(Point(x + nx * probe, y + ny * probe)):
            nx, ny = -nx, -ny
            if not self.room.covers(Point(x + nx * probe, y + ny * probe)):
                return "ngoai_phong"

        def rect(a: float, b: float, near: float, far: float) -> BaseGeometry:
            """Hình chữ nhật dọc tường [a, b], từ ``near`` tới ``far`` tính từ mặt tường vào phòng."""
            return Polygon(
                [
                    (x + ux * s + nx * d, y + uy * s + ny * d)
                    for s, d in ((a, near), (b, near), (b, far), (a, far))
                ]
            )

        half, side_gap = size.width_m / 2, rule.side_clearance_m
        offset = half + rule.terminal_gap_m
        reason = "ngoai_phong"
        for side in (1, -1):
            reach = max(half + side_gap, offset + rule.terminal_gap_m)
            a, b = (-half - side_gap, reach) if side > 0 else (-reach, half + side_gap)
            if not self.room_tol.covers(rect(a, b, 0.0, size.depth_m)):
                continue
            if self._hits_opening(
                rect(a, b, -wall.thickness_m - probe, size.depth_m), rule, bottom, top
            ):
                reason = "cua"
                continue
            if self._wet(rect(a, b, 0.0, size.depth_m), rule, bottom):
                reason = "vung_tam"
                continue
            break
        else:
            return reason
        front = rect(-half, half, 0.0, max(rule.front_clearance_m, size.depth_m))
        if not self.room_tol.covers(front) or any(front.intersects(t) for t in self.tall):
            return "bi_chan"
        if self._hits_partition(front.union(rect(a, b, 0.0, size.depth_m)), bottom, top):
            return "vach_ngan"
        exterior = self.is_exterior(wall, x, y, nx, ny)
        if rule.exterior_only and not exterior:
            return "tuong_trong"
        body = _Body(
            rule.terminal_class_id,
            x,
            y,
            point.z,
            offset + rule.terminal_gap_m,
            size.height_m / 2,
        )
        if self._crowded(body, rule):
            return "gan_thiet_bi"
        throw = self._throw(x, y, nx, ny)
        depth = throw if rule.kind == "dieu_hoa" else size.depth_m
        facing = rect(-half - side_gap, half + side_gap, 0.0, depth)
        conflict = sum(
            facing.intersection(shape).area / shape.area
            for kind in rule.avoid_kinds
            for shape in self.kinds.get(kind, ())
            if shape.area > 0
        )
        planned = PlannedAppliance(
            label=slot.label,
            kind=rule.kind,
            name=rule.device_name,
            rule_id=rule.rule_id,
            requirement_id=slot.requirement_id,
            terminal_class_id=rule.terminal_class_id,
            mounting="tuong",
            wall_ref=f"{label}@{at:.2f}",
            host_id=wall.wall_id,
            x_m=x,
            y_m=y,
            height_m=rule.height_m,
            yaw_deg=round(math.degrees(math.atan2(uy, ux)) % 360, 1),
            terminal_offset_m=round(offset, 3),
            terminal_direction=[round(ux * side, 6), round(uy * side, 6)],
        )
        score = self._wall_score(rule, body, conflict, exterior, throw)
        tail = (round(abs(at - middle), 1), -round(wall.thickness_m, 2), float(index), at)
        return _Spot((*score, *tail), planned, body)

    def _wall_score(
        self, rule: ApplianceRule, body: _Body, conflict: float, exterior: bool, throw: float
    ) -> tuple[float, ...]:
        """Nhỏ hơn = tốt hơn. Điều hòa: ít thổi vào giường/bàn thờ/bếp → xa máy cùng loại → tường ngoài
        → thổi dọc phòng. Thiết bị khác: không ở trên nội thất cần tránh → gần mốc (sen tắm) → xa cửa
        → tường ngoài."""
        avoid = round(conflict, 1)
        outside = 0.0 if exterior else 1.0
        if rule.kind == "dieu_hoa":
            spread = -_bucket(self._same_kind_distance(body), THROW_BUCKET_M)
            return avoid, spread, outside, -_bucket(throw, THROW_BUCKET_M)
        near = self._source(rule, body.x, body.y)
        return avoid, *near, -_bucket(self._door_distance(body.x, body.y), BUCKET_M), outside

    def _hits_opening(
        self, shape: BaseGeometry, rule: ApplianceRule, bottom: float, top: float
    ) -> bool:
        for opening in self.inputs.openings:
            low, high = opening.bbox.min, opening.bbox.max
            over_door = opening.kind == "door" and rule.avoid_above_door
            if not over_door and (
                self.floor + top <= low.z + EPS or self.floor + bottom >= high.z - EPS
            ):
                continue
            if shape.intersects(box(low.x, low.y, high.x, high.y)):
                return True
        return False

    # --- gắn trần ----------------------------------------------------------------------------

    def ceiling_spots(
        self, rule: ApplianceRule, slot: ApplianceSlot
    ) -> tuple[list[_Spot], list[str]]:
        size = self.inputs.sizes[rule.terminal_class_id]
        half = max(size.width_m, size.depth_m) / 2
        area = mounting_area(self.geometry, self.room, half + rule.side_clearance_m)  # M19
        if self.ceiling is None or area.is_empty:
            return [], ["khong_co_tran"]
        inner = area.buffer(-(half + rule.side_clearance_m), join_style="mitre")
        if inner.is_empty:
            return [], ["ngoai_phong"]
        offset = half + rule.terminal_gap_m
        x0, y0, x1, y1 = inner.bounds
        center = area.centroid
        spots: list[_Spot] = []
        reasons: list[str] = []
        for i in range(int((x1 - x0) / STEP_M + EPS) + 1):
            for j in range(int((y1 - y0) / STEP_M + EPS) + 1):
                x, y = round(x0 + i * STEP_M, 3), round(y0 + j * STEP_M, 3)
                point = Point(x, y)
                ceiling = self.geometry.ceiling_z_at(x, y)
                if inner.distance(point) > EPS or ceiling is None:
                    continue
                height = ceiling - self.floor
                if self._hits_partition(
                    point.buffer(half + rule.side_clearance_m), height - size.height_m, height
                ):
                    reasons.append("vach_ngan")
                    continue
                if self._wet(point.buffer(half), rule, height - size.height_m):
                    reasons.append("vung_tam")
                    continue
                if any(
                    math.hypot(x - lx, y - ly) < rule.spacing_m - EPS
                    for lx, ly in self.inputs.lights
                ):
                    reasons.append("gan_thiet_bi")
                    continue
                body = _Body(rule.terminal_class_id, x, y, ceiling, offset, size.height_m)
                if self._crowded(body, rule):
                    reasons.append("gan_thiet_bi")
                    continue
                direction = self._ceiling_terminal(x, y, offset)
                if direction is None:
                    reasons.append("gan_thiet_bi")
                    continue
                planned = PlannedAppliance(
                    label=slot.label,
                    kind=rule.kind,
                    name=rule.device_name,
                    rule_id=rule.rule_id,
                    requirement_id=slot.requirement_id,
                    terminal_class_id=rule.terminal_class_id,
                    mounting="tran",
                    wall_ref=None,
                    host_id=None,
                    x_m=x,
                    y_m=y,
                    height_m=round(height, 3),
                    yaw_deg=0.0,
                    terminal_offset_m=round(offset, 3),
                    terminal_direction=list(direction),
                )
                score = (
                    *self._ceiling_score(rule, x, y),
                    round(center.distance(point), 2),
                    x,
                    y,
                )
                spots.append(_Spot(score, planned, body))
        return spots, reasons or ["ngoai_phong"]

    def _ceiling_score(self, rule: ApplianceRule, x: float, y: float) -> tuple[float, ...]:
        """Gần nguồn ẩm/mùi nhất, sau đó xa cửa đi nhất (gió vào từ khe cửa quét hết phòng)."""
        return (
            *self._source(rule, x, y),
            -_bucket(self._door_distance(x, y), BUCKET_M),
        )

    def _ceiling_terminal(self, x: float, y: float, offset: float) -> tuple[float, float] | None:
        """Hướng đặt điểm chờ cạnh quạt: trong phòng, xa đèn nhất."""
        best: tuple[float, int, tuple[float, float]] | None = None
        for i, (dx, dy) in enumerate(((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0))):
            px, py = x + dx * offset, y + dy * offset
            if not self.room.covers(Point(px, py)):
                continue
            gap = min((math.hypot(px - a, py - b) for a, b in self.inputs.lights), default=0.0)
            key = (-round(gap, 2), i, (dx, dy))
            if best is None or key < best:
                best = key
        return None if best is None else best[2]


def _midpoint(opening: Opening) -> tuple[float, float]:
    low, high = opening.bbox.min, opening.bbox.max
    return (low.x + high.x) / 2, (low.y + high.y) / 2


def _bucket(value: float, size: float) -> float:
    return round(round(value / size) * size, 3)


def plan_room_appliances(
    inputs: RoomApplianceInputs,
    slots: Sequence[ApplianceSlot],
    *,
    rules: Sequence[ApplianceRule],
    furniture_rules: Sequence[FurnitureRule],
    params: Mapping[str, float],
) -> AppliancePlan:
    """Đặt các máy trong ``slots`` (thứ tự ưu tiên quy tắc, rồi nhãn). ``params``: kết quả
    ``appliance_parameters`` đủ mã. Máy không đặt được nằm ở ``unplaced`` kèm lý do."""
    space_id = inputs.space.space_id
    planner = AppliancePlanner(inputs, furniture_rules, params)
    order = {
        tc: min(r.priority for r in rules if r.terminal_class_id == tc)
        for tc in {r.terminal_class_id for r in rules}
    }
    placed: list[PlannedAppliance] = []
    unplaced: list[UnplacedAppliance] = []
    ranked = sorted(
        enumerate(slots), key=lambda s: (order.get(s[1].terminal_class_id, math.inf), s[0])
    )
    for _i, slot in ranked:
        chosen = applicable_rules(rules, slot.terminal_class_id, inputs.answers, space_id)
        reasons: list[str] = []
        best: _Spot | None = None
        for rule in chosen:
            spots, why = (
                planner.ceiling_spots(rule, slot)
                if rule.mounting == "tran"
                else planner.wall_spots(rule, slot)
            )
            if spots:
                best = min(spots, key=lambda s: s.score)
                break
            reasons += [_main_reason(why)]
        if best is None and "tran_thap" in reasons:
            for rule in chosen:
                low = planner.lowered(rule)
                if low is None:
                    continue
                spots, _why = planner.wall_spots(low, slot)
                if spots:
                    best = min(spots, key=lambda s: s.score)
                    note = (
                        f"trần thấp: hạ tâm máy từ {rule.height_m:g} m xuống {low.height_m:g} m so "
                        "với sàn"
                    )
                    best = replace(best, planned=best.planned.model_copy(update={"assumed": note}))
                    break
        if best is not None:
            planner.bodies.append(best.body)
            if slot.emit:
                placed.append(best.planned)
        elif slot.emit:
            codes = list(dict.fromkeys(reasons)) or ["loai_may"]
            unplaced.append(
                UnplacedAppliance(
                    label=slot.label,
                    terminal_class_id=slot.terminal_class_id,
                    requirement_id=slot.requirement_id,
                    reasons=codes,
                    message="; ".join(REASON_TEXT[c] for c in codes),
                )
            )
    return AppliancePlan(space_id=space_id, appliances=placed, unplaced=unplaced)


def _main_reason(reasons: Sequence[str]) -> str:
    """Lý do hay gặp nhất; bỏ "ngoài phòng" khi còn lý do khác (mọi tường đều có góc)."""
    useful = [r for r in reasons if r != "ngoai_phong"] or list(reasons)
    counts = Counter(useful)
    return min(counts, key=lambda r: (-counts[r], r))
