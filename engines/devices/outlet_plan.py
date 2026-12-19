"""Ổ cắm theo nội thất và quy tắc phòng (docs/architecture.md §10.10, F045). Thuần, tất định.

Engine quyết định vị trí ổ cắm; LLM chỉ xử lý ngoại lệ (phòng không có nội thất, ổ không đặt được).

1. Loại phòng: ``quy_tac_o_cam_phong`` (từ khóa trên tên IfcSpace, theo ưu tiên; không khớp → dòng
   mặc định) → số vị trí tối thiểu/mục tiêu, lớp đầu cuối, chống nước.
2. Nội thất của phòng đã phân loại (``nhan_dien_noi_that``) → ``quy_tac_o_cam``: tìm cạnh nội thất tựa
   tường (cạnh ngắn/dài/gần nhất, khe hở ≤ ``BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M``; F046), chiếu lên tường thành khoảng
   [a, b], điểm neo: hai bên (a − lệch, b + lệch), một bên, hoặc giữa (+ lệch).
3. Điểm neo bị chặn → dò dọc tường (ra xa nội thất với hai bên/một bên) tối đa
   ``BO_TRI_O_CAM_DICH_TOI_DA_M``. Hợp lệ = lọc cứng F044 (góc, cửa, cánh cửa, cửa sổ thấp hơn đỉnh
   ổ, thiết bị IFC) + ngoài vùng khu tắm (bồn tắm: bồn + ``BO_TRI_O_CAM_VUNG_2_M``; sen không khay:
   bán kính ``BO_TRI_O_CAM_VUNG_1_SEN_M``, QCVN 12 2.10.2) + cách nội thất có tham số khoảng cách
   (chậu rửa, bếp nấu) trừ quy tắc ``bo_qua_khoang_cach``.
4. Bổ sung ổ chung từ ứng viên F044 tới số mục tiêu (ưu tiên cạnh cửa đi, sau đó xa ổ đã có nhất);
   thiếu so với tối thiểu → ghi chú ``OUTLET_MIN_COUNT``.

Mọi khoảng cách, cao độ, số lượng lấy từ playbook; hằng số trong file chỉ là độ phân giải hình học.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from contracts.common import ErrorCode, Point3
from contracts.placement import (
    FurnitureItem,
    OutletCandidate,
    OutletCandidates,
    OutletPlan,
    PlannedOutlet,
    UnplacedOutlet,
)
from contracts.playbook import DesignParameter, FurnitureRule, OutletRoomRule, OutletRule
from contracts.project import Opening, Space, SpaceGeometry, WallFace
from engines.devices.furniture import classify
from engines.devices.outlet_candidates import (
    GRID,
    OUTLET_PARAMETERS,
    PARALLEL_SIN,
    WallSite,
    site_reason,
    wall_sites,
)
from engines.devices.slots import ROUND_CM, faces_room, wall_labels, wall_length, wall_point
from engines.textmatch import matches_any

AGAINST_WALL = "BO_TRI_O_CAM_SAT_TUONG_M"
MAX_SHIFT = "BO_TRI_O_CAM_DICH_TOI_DA_M"
SHUTTER_BELOW = "BO_TRI_O_CAM_MAN_CHE_DUOI_M"
WET_ZONE_2 = "BO_TRI_O_CAM_VUNG_2_M"
SHOWER_ZONE_1 = "BO_TRI_O_CAM_VUNG_1_SEN_M"
PLAN_PARAMETERS = (AGAINST_WALL, MAX_SHIFT, SHUTTER_BELOW, WET_ZONE_2, SHOWER_ZONE_1)
# F046: khe hở tối đa nội thất – mặt tường khi tìm tường tựa (tách khỏi AGAINST_WALL, giờ chỉ dùng để
# chặn ổ đặt sau nội thất). Tuỳ chọn: thiếu → dùng AGAINST_WALL kèm ghi chú PLAYBOOK_MISSING_DATA.
WALL_REACH = "BO_TRI_O_CAM_CACH_TUONG_TOI_DA_M"
OPTIONAL_PLAN_PARAMETERS = (WALL_REACH,)
SEARCH_STEP_M = 0.05  # bước dò dọc tường (độ phân giải hình học, không phải giá trị thiết kế)
EPS = 1e-6
FILL_PURPOSE = "chung"


def plan_parameters(
    parameters: Mapping[str, DesignParameter], furniture_rules: Sequence[FurnitureRule]
) -> tuple[dict[str, float], list[str]]:
    """(giá trị, mã thiếu): tham số F044 + F045 + tham số khoảng cách mà quy tắc nội thất tham chiếu.
    Tham số tuỳ chọn (``OPTIONAL_PLAN_PARAMETERS``) có thì lấy, thiếu không tính là thiếu."""
    codes = [*OUTLET_PARAMETERS, *PLAN_PARAMETERS]
    codes += sorted({r.clearance_parameter for r in furniture_rules if r.clearance_parameter})
    found = {
        code: float(p.value_num)
        for code in [*codes, *OPTIONAL_PLAN_PARAMETERS]
        if (p := parameters.get(code)) is not None and p.value_num is not None
    }
    return found, [c for c in dict.fromkeys(codes) if c not in found]


def wall_reach(params: Mapping[str, float]) -> float:
    """Khe hở tối đa nội thất – mặt tường khi tìm tường tựa (F046)."""
    return params.get(WALL_REACH, params[AGAINST_WALL])


def match_room_rule(space: Space, rules: Sequence[OutletRoomRule]) -> OutletRoomRule | None:
    """Quy tắc phòng đầu tiên (ưu tiên nhỏ trước) khớp tên phòng; không khớp → dòng mặc định."""
    for rule in sorted(
        (r for r in rules if not r.is_default), key=lambda r: (r.priority, r.rule_id)
    ):
        if matches_any(rule.keywords, space.name, space.long_name, space.space_type):
            return rule
    return next((r for r in sorted(rules, key=lambda r: r.rule_id) if r.is_default), None)


@dataclass(frozen=True)
class TakenPoint:
    """Điểm điện đã có trên tường (engine thiết bị điện, M13)."""

    x: float
    y: float
    height_m: float
    is_outlet: bool  # True: tính vào số ổ mục tiêu của phòng


@dataclass(frozen=True)
class RoomOutletInputs:
    space: Space
    geometry: SpaceGeometry
    openings: Sequence[Opening]
    furniture: Sequence[FurnitureItem]  # nội thất của phòng
    candidates: OutletCandidates  # ứng viên F044 (bổ sung ổ chung)
    default_height_m: float  # cao độ ổ chung theo quy tắc cao độ playbook
    outlet_half_height_m: float  # nửa chiều cao mặt ổ (xét cửa sổ chặn)
    equipment: Sequence[tuple[str, Point3]] = ()  # thiết bị cố định IFC (F039) trong phòng
    served_ids: frozenset[str] = field(default_factory=frozenset)  # đã có điểm chờ F039 → bỏ qua
    taken: Sequence[TakenPoint] = ()  # M13: ổ/đầu chờ của thiết bị điện, đặt trước ổ chung


@dataclass(frozen=True)
class _Zone:
    outline: tuple[tuple[float, float], ...]  # rỗng → vùng tròn quanh center
    center: tuple[float, float]
    distance: float
    reason: str
    clearance: bool  # True: khoảng cách chậu rửa/bếp (bỏ qua được); False: vùng khu tắm (luôn xét)


def _xy(points: Sequence[Point3]) -> tuple[tuple[float, float], ...]:
    return tuple((p.x, p.y) for p in points)


def _segment_distance(
    px: float, py: float, a: tuple[float, float], b: tuple[float, float]
) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / length2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def polygon_distance(px: float, py: float, poly: Sequence[tuple[float, float]]) -> float:
    """Khoảng cách điểm → đa giác (0 nếu nằm trong)."""
    inside = False
    best = math.inf
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        if (a[1] > py) != (b[1] > py) and px < (b[0] - a[0]) * (py - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
        best = min(best, _segment_distance(px, py, a, b))
    return 0.0 if inside else best


def _unit(wall: WallFace) -> tuple[float, float]:
    length = wall_length(wall)
    return (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length


def _param_on(wall: WallFace, x: float, y: float) -> tuple[float, float]:
    ux, uy = _unit(wall)
    dx, dy = x - wall.start.x, y - wall.start.y
    return dx * ux + dy * uy, abs(dx * uy - dy * ux)


def _edges(
    outline: Sequence[tuple[float, float]], side: str
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    edges = [(outline[i], outline[(i + 1) % len(outline)]) for i in range(len(outline))]
    if side == "gan_nhat" or len(edges) != 4:
        return edges
    ranked = sorted(edges, key=lambda e: math.dist(*e))
    return ranked[:2] if side == "ngan" else ranked[2:]


def against_wall(
    geometry: SpaceGeometry,
    outline: Sequence[tuple[float, float]],
    side: str,
    gap: float,
) -> tuple[str, float, float] | None:
    """(nhãn tường, a, b): tường mà cạnh ``side`` của nội thất tựa vào (song song, khe hở ≤ ``gap``
    tính từ mặt tường) và khoảng nội thất chiếm dọc tường; None nếu không tựa tường nào."""
    best: tuple[float, int, str, float, float] | None = None
    walls = wall_labels(geometry)
    order = {label: i for i, label in enumerate(walls)}
    for label, wall in walls.items():
        length = wall_length(wall)
        if length < EPS:
            continue
        ux, uy = _unit(wall)
        for p, q in _edges(outline, side):
            vx, vy = q[0] - p[0], q[1] - p[1]
            size = math.hypot(vx, vy)
            if size < EPS or abs(ux * vy - uy * vx) > PARALLEL_SIN * size:
                continue
            mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            at, offset = _param_on(wall, *mid)
            if offset > wall.thickness_m + gap or not -EPS <= at <= length + EPS:
                continue
            if not faces_room(geometry, wall, min(max(at, 0.0), length)):
                continue
            a, _ = _param_on(wall, *p)
            b, _ = _param_on(wall, *q)
            key = (offset, order[label], label, min(a, b), max(a, b))
            if best is None or key < best:
                best = key
    return None if best is None else (best[2], best[3], best[4])


def _ref(label: str, at: float) -> str:
    return f"{label}@{round(at, ROUND_CM):.2f}"


class WallPlanner:
    def __init__(
        self,
        inputs: RoomOutletInputs,
        room_rule: OutletRoomRule | None,
        params: Mapping[str, float],
        kinds: Mapping[str, FurnitureRule],
    ):
        self.inputs = inputs
        self.room_rule = room_rule
        self.params = params
        self.geometry = inputs.geometry
        self.walls = wall_labels(inputs.geometry)
        self._sites: dict[float, dict[str, WallSite]] = {}
        self.zones: list[_Zone] = []
        for item in inputs.furniture:
            rule = kinds.get(item.element_id)
            if rule is None or len(item.outline) < 3:
                continue
            outline = _xy(item.outline)
            center = (
                sum(p[0] for p in outline) / len(outline),
                sum(p[1] for p in outline) / len(outline),
            )
            if rule.wet_zone == "bon_tam":
                self.zones.append(_Zone(outline, center, params[WET_ZONE_2], "vung_tam", False))
            elif rule.wet_zone == "sen_khong_khay":
                self.zones.append(_Zone((), center, params[SHOWER_ZONE_1], "vung_tam", False))
            if rule.clearance_parameter:
                distance = params[rule.clearance_parameter]
                self.zones.append(
                    _Zone(outline, center, distance, f"gan_{rule.furniture_kind}", True)
                )
        self.outlets: list[tuple[PlannedOutlet, str, float]] = []  # (ổ, tường, at)
        self.taken = list(inputs.taken)
        # Nội thất che tường: (GlobalId, dấu chân, cao che kín tường). Ổ bổ sung không đặt sau bất kỳ
        # nội thất nào sát tường; ổ theo nội thất chỉ tránh nội thất cao (trừ chính nội thất của nó).
        self.blockers = [
            (
                item.element_id,
                _xy(item.outline),
                bool(kinds.get(item.element_id, None) and kinds[item.element_id].tall),
            )
            for item in inputs.furniture
            if len(item.outline) >= 3
        ]

    def sites(self, height: float) -> dict[str, WallSite]:
        key = round(height, 3)
        if key not in self._sites:
            top = self.geometry.floor_z_m + height + self.inputs.outlet_half_height_m
            self._sites[key] = wall_sites(self.geometry, self.inputs.openings, self.params, top)
        return self._sites[key]

    def extra_reason(self, x: float, y: float, skip_clearance: bool) -> str | None:
        for zone in self.zones:
            if zone.clearance and skip_clearance:
                continue
            if zone.outline:
                distance = polygon_distance(x, y, zone.outline)
            else:
                distance = math.hypot(x - zone.center[0], y - zone.center[1])
            if distance < zone.distance - EPS:
                return zone.reason
        return None

    def reason(
        self,
        label: str,
        at: float,
        height: float,
        skip_clearance: bool,
        own: str | None = None,
        fill: bool = False,
    ) -> str | None:
        site = self.sites(height).get(label)
        if site is None:
            return "khong_giap_phong"
        found = site_reason(self.geometry, site, at, self.params, self.inputs.equipment)
        if found is not None:
            return found
        point = wall_point(self.geometry, site.wall, at, 0.0)
        found = self.extra_reason(point.x, point.y, skip_clearance)
        if found is not None:
            return found
        gap = self.params[AGAINST_WALL]
        for element_id, outline, tall in self.blockers:
            if element_id == own or not (fill or tall):
                continue
            if polygon_distance(point.x, point.y, outline) < gap - EPS:
                return "sau_noi_that"
        for outlet, other_label, other_at in self.outlets:
            if (
                other_label == label
                and abs(other_at - at) < SEARCH_STEP_M - EPS
                and abs(outlet.height_m - height) < EPS
            ):
                return "trung_o_khac"
        face = 2 * self.inputs.outlet_half_height_m  # mặt ổ vuông: hai mặt không chồng nhau
        for other in self.taken:
            if (
                abs(other.height_m - height) < face - EPS
                and math.hypot(other.x - point.x, other.y - point.y) < face - EPS
            ):
                return "trung_o_khac"
        return None

    def solve(
        self,
        label: str,
        anchor: float,
        direction: int,
        height: float,
        skip_clearance: bool,
        own: str | None = None,
    ) -> tuple[float | None, str]:
        """Vị trí hợp lệ gần điểm neo nhất (dò theo ``direction``: -1/+1 ra xa nội thất, 0 hai phía)."""
        steps = int(self.params[MAX_SHIFT] / SEARCH_STEP_M + EPS)
        offsets: list[float] = [0.0]
        for k in range(1, steps + 1):
            delta = k * SEARCH_STEP_M
            offsets += [delta * direction] if direction else [delta, -delta]
        reasons: list[str] = []
        for offset in offsets:
            at = round(anchor + offset, 3)
            reason = self.reason(label, at, height, skip_clearance, own)
            if reason is None:
                return at, ""
            reasons.append(reason)
        return None, _main_reason(reasons)

    def solve_any(
        self, label: str, anchor: float, height: float, skip_clearance: bool, own: str | None = None
    ) -> tuple[str, float] | None:
        """Dự phòng: vị trí hợp lệ trên MỌI tường của phòng gần điểm neo nhất (khoảng cách mặt bằng
        ≤ ``BO_TRI_O_CAM_DICH_TOI_DA_M``), ví dụ nội thất kê sát góc hoặc tường quá ngắn."""
        wall = self.walls[label]
        ux, uy = _unit(wall)
        ax, ay = wall.start.x + ux * anchor, wall.start.y + uy * anchor
        limit = self.params[MAX_SHIFT]
        best: tuple[float, int, str, float] | None = None
        for index, (other, site) in enumerate(self.sites(height).items()):
            s0, s1 = site.segment
            for k in range(int((s1 - s0) / SEARCH_STEP_M) + 1):
                at = round(s0 + k * SEARCH_STEP_M, 3)
                point = wall_point(self.geometry, site.wall, at, 0.0)
                distance = math.hypot(point.x - ax, point.y - ay)
                if distance > limit + EPS or (best is not None and distance >= best[0]):
                    continue
                if self.reason(other, at, height, skip_clearance, own) is None:
                    best = (distance, index, other, at)
        return None if best is None else (best[2], best[3])

    def add(
        self,
        label: str,
        at: float,
        height: float,
        *,
        purpose: str,
        rule: OutletRule | None,
        furniture_id: str | None,
    ) -> None:
        wall = self.walls[label]
        point = wall_point(self.geometry, wall, at, self.geometry.floor_z_m + height)
        room = self.room_rule
        assert room is not None  # ổ chung luôn có quy tắc phòng
        outlet = PlannedOutlet(
            label=f"A{len(self.outlets) + 1}",
            purpose=purpose,
            rule_id=rule.rule_id if rule else None,
            furniture_id=furniture_id,
            wall_ref=_ref(label, at),
            x_m=point.x,
            y_m=point.y,
            height_m=round(height, 3),
            terminal_class_id=(rule.terminal_class_id if rule else None) or room.terminal_class_id,
            socket=rule.socket if rule else "doi",
            waterproof=bool(rule and rule.waterproof) or room.waterproof,
            shutter=height < self.params[SHUTTER_BELOW] - EPS,
            dedicated_circuit=bool(rule and rule.dedicated_circuit),
        )
        self.outlets.append((outlet, label, at))


def plan_room_outlets(
    inputs: RoomOutletInputs,
    *,
    furniture_rules: Sequence[FurnitureRule],
    room_rules: Sequence[OutletRoomRule],
    outlet_rules: Sequence[OutletRule],
    params: Mapping[str, float],
) -> OutletPlan:
    """Ổ cắm của một phòng. ``params``: kết quả ``plan_parameters`` (đủ mã, không thiếu)."""
    space_id = inputs.space.space_id
    room_rule = match_room_rule(inputs.space, room_rules)
    if room_rule is None:
        return OutletPlan(
            space_id=space_id,
            room_rule_id=None,
            min_count=0,
            target_count=0,
            notes=[
                f"{ErrorCode.PLAYBOOK_MISSING_DATA}: không có quy_tac_o_cam_phong (kể cả mặc định)"
            ],
        )
    kinds = classify(inputs.furniture, furniture_rules)
    plan = OutletPlan(
        space_id=space_id,
        room_rule_id=room_rule.rule_id,
        min_count=room_rule.min_count,
        target_count=room_rule.target_count,
        furniture={k: v.furniture_kind for k, v in sorted(kinds.items())},
    )
    if room_rule.target_count == 0 or not inputs.geometry.walls:
        return plan
    planner = WallPlanner(inputs, room_rule, params, kinds)
    unplaced: list[UnplacedOutlet] = []
    for item in sorted(inputs.furniture, key=lambda i: i.element_id):
        kind = kinds.get(item.element_id)
        if kind is None or item.element_id in inputs.served_ids or len(item.outline) < 3:
            continue
        rules = sorted(
            (
                r
                for r in outlet_rules
                if r.furniture_kind == kind.furniture_kind
                and r.room_rule_id in (None, room_rule.rule_id)
            ),
            key=lambda r: r.rule_id,
        )
        for rule in rules:
            unplaced += _place_rule(planner, item, rule)
    _fill(planner, inputs.candidates, params)
    outlets = [o for o, _label, _at in planner.outlets]
    notes: list[str] = []
    if WALL_REACH not in params:
        notes.append(
            f"{ErrorCode.PLAYBOOK_MISSING_DATA}: thiếu {WALL_REACH}, tìm tường tựa theo {AGAINST_WALL}"
        )
    count = len(outlets) + sum(t.is_outlet for t in inputs.taken)
    if count < room_rule.min_count:
        notes.append(
            f"OUTLET_MIN_COUNT: {count}/{room_rule.min_count} vị trí ổ cắm tối thiểu"
            f" ({room_rule.rule_id}); kỹ sư bổ sung trên mặt bằng"
        )
    return plan.model_copy(update={"outlets": outlets, "unplaced": unplaced, "notes": notes})


def _place_rule(
    planner: WallPlanner, item: FurnitureItem, rule: OutletRule
) -> list[UnplacedOutlet]:
    def missing(reason: str) -> UnplacedOutlet:
        return UnplacedOutlet(
            purpose=rule.purpose, rule_id=rule.rule_id, furniture_id=item.element_id, reason=reason
        )

    side = against_wall(
        planner.geometry, _xy(item.outline), rule.wall_side, wall_reach(planner.params)
    )
    if side is None:
        return [missing("khong_sat_tuong")]
    label, a, b = side
    offset = rule.offset_m
    if rule.arrangement == "giua":
        anchors = [((a + b) / 2 + offset, 0)]
    elif rule.arrangement == "hai_ben":
        anchors = [(a - offset, -1), (b + offset, 1)]
    else:
        anchors = [(b + offset, 1), (a - offset, -1)]
    result: list[UnplacedOutlet] = []
    reasons: list[str] = []
    attempts: list[tuple[float, str]] = []
    for anchor, direction in anchors:
        at, reason = planner.solve(
            label, anchor, direction, rule.height_m, rule.skip_clearance, item.element_id
        )
        if at is None:
            reasons.append(reason)
            attempts.append((anchor, reason))
            continue
        planner.add(
            label, at, rule.height_m, purpose=rule.purpose, rule=rule, furniture_id=item.element_id
        )
        if rule.arrangement != "hai_ben":
            return []
    if rule.arrangement != "hai_ben":
        attempts = attempts[:1]  # một ổ: dự phòng quanh điểm neo ưu tiên
    for anchor, reason in attempts:
        found = planner.solve_any(
            label, anchor, rule.height_m, rule.skip_clearance, item.element_id
        )
        if found is None:
            result.append(
                missing(reason if rule.arrangement == "hai_ben" else _main_reason(reasons))
            )
            continue
        other, at = found
        planner.add(
            other, at, rule.height_m, purpose=rule.purpose, rule=rule, furniture_id=item.element_id
        )
    return result


def _main_reason(reasons: Sequence[str]) -> str:
    """Lý do tiêu biểu: lý do đầu tiên không phải "ra ngoài phòng" (tường dài qua phòng khác)."""
    useful = [r for r in reasons if r != "khong_giap_phong"]
    return (useful or list(reasons) or ["bi_chan"])[0]


def _fill(planner: WallPlanner, candidates: OutletCandidates, params: Mapping[str, float]) -> None:
    assert planner.room_rule is not None
    appliances = [(t.x, t.y) for t in planner.taken if t.is_outlet]
    target = planner.room_rule.target_count - len(appliances)
    height = planner.room_rule.fill_height_m
    if height is None:
        height = planner.inputs.default_height_m
    grid = params[GRID]
    pool: list[tuple[OutletCandidate, str, float]] = []
    for candidate in candidates.kept:
        label, _, at_text = candidate.wall_ref.partition("@")
        at = float(at_text)
        if planner.reason(label, at, height, False, fill=True) is not None:
            continue
        pool.append((candidate, label, at))
    while len(planner.outlets) < target and pool:
        placed = [*appliances, *((o.x_m, o.y_m) for o, _l, _a in planner.outlets)]

        def score(entry: tuple[OutletCandidate, str, float]) -> tuple[bool, float]:
            candidate = entry[0]
            xy = (candidate.x_m, candidate.y_m)
            near = min((math.dist(xy, p) for p in placed), default=math.inf)
            door = not placed and any(t.startswith("canh_D") for t in candidate.tags)
            return door, near

        pool = [e for e in pool if score(e)[1] >= grid - EPS]
        if not pool:
            break
        best = max(pool, key=lambda e: (*score(e), -pool.index(e)))
        pool.remove(best)
        _candidate, label, at = best
        planner.add(label, at, height, purpose=FILL_PURPOSE, rule=None, furniture_id=None)
