"""Tính toán chiếu sáng theo phương pháp quang thông (docs/architecture.md §10.5, F038).

    K = a·b / (h·(a+b))        a, b: cạnh hình chữ nhật bao nhỏ nhất của mặt bằng phòng;
                               h: độ cao đèn (trần) trên mặt làm việc
    U = nội suy tuyến tính bảng hệ số sử dụng theo K (ngoài bảng → giá trị biên + cảnh báo)
    N = ⌈ E·A / (U·MF·Φ) ⌉     A: diện tích sàn thật (đa giác)
    E_đạt = n·Φ·U·MF / A ;  LPD = n·P / A

Mọi số liệu (E, MF, độ cao mặt làm việc, LPD tối đa, Φ, P, SHR, bảng U) lấy từ snapshot playbook;
engine thuần, tất định (làm tròn tọa độ 1 mm), không I/O. ``GEOMETRY_TOL_M`` chỉ là dung sai mô hình.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points, unary_union

from contracts.common import ErrorCode, Issue, Point3, Severity
from contracts.lighting import RoomLighting
from contracts.playbook import (
    APPROVED_STATUS,
    CeilingLuminaireRule,
    LightingStandard,
    Luminaire,
    UtilizationFactor,
)
from contracts.project import Space, SpaceGeometry, WallFace
from engines.ceiling import main_ceiling_z, mounting_area, void_area_m2, void_shape
from engines.textmatch import matches_any

GEOMETRY_TOL_M = 0.05
GRID_GROWTH = 4  # trần số ô lưới thử (bội của số đèn yêu cầu) cho phòng không vuông
ROUND_M = 3
EDGE_EPS_M = 1e-6  # sai số số thực khi tâm nằm đúng trên mép vùng cách tường


def match_standard(space: Space, standards: Sequence[LightingStandard]) -> LightingStandard | None:
    """Dòng đầu tiên (theo ``priority``, ``standard_id``) có từ khóa khớp tên phòng/loại phòng;
    không khớp → dòng mặc định; không có → None."""
    ordered = sorted(standards, key=lambda s: (s.priority, s.standard_id))
    for standard in ordered:
        if standard.is_default:
            continue
        if matches_any(standard.keywords, space.name, space.long_name, space.space_type):
            return standard
    return next((s for s in ordered if s.is_default), None)


def utilization_factor(
    rows: Sequence[UtilizationFactor], distribution: str, room_index: float
) -> tuple[float, bool] | None:
    """(U, trong_bang). Nội suy tuyến tính; K ngoài bảng → giá trị biên, trong_bang = False."""
    table = sorted((r.room_index, r.factor) for r in rows if r.distribution == distribution)
    if not table:
        return None
    if room_index <= table[0][0]:
        return table[0][1], room_index == table[0][0]
    if room_index >= table[-1][0]:
        return table[-1][1], room_index == table[-1][0]
    for (k1, u1), (k2, u2) in zip(table, table[1:], strict=False):
        if k1 <= room_index <= k2:
            return u1 + (u2 - u1) * (room_index - k1) / (k2 - k1), True
    return None  # pragma: no cover — bảng đã sắp xếp nên luôn có đoạn chứa K


Axes = tuple[float, float, float, float]  # (ux, uy) cạnh dài, (vx, vy) cạnh ngắn hướng vào trong


def _rectangle(polygon: BaseGeometry) -> tuple[float, float, tuple[float, float], Axes]:
    """(a ≥ b, gốc, vector đơn vị cạnh dài) của hình chữ nhật bao nhỏ nhất."""
    corners = list(polygon.minimum_rotated_rectangle.exterior.coords)[:4]
    edges = [(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    lengths = [math.dist(p, q) for p, q in edges]
    # cạnh dài đầu tiên theo thứ tự tất định (góc có x, y nhỏ nhất làm gốc)
    long_idx = max(range(4), key=lambda i: (round(lengths[i], 6), -i))
    (x0, y0), (x1, y1) = edges[long_idx]
    a, b = lengths[long_idx], lengths[(long_idx + 1) % 4]
    ux, uy = (x1 - x0) / a, (y1 - y0) / a
    # vector cạnh ngắn hướng vào trong hình chữ nhật
    nx, ny = -uy, ux
    cx, cy = polygon.minimum_rotated_rectangle.centroid.coords[0]
    if (cx - x0) * nx + (cy - y0) * ny < 0:
        nx, ny = -nx, -ny
    return a, b, (x0, y0), (ux, uy, nx, ny)


def grid_shape(count: int, a: float, b: float) -> tuple[int, int]:
    """(n_a, n_b) với n_a·n_b ≥ count: cân bằng giữa độ lệch khoảng cách hai chiều
    (|ln(s_a/s_b)|) và tỷ lệ đèn thừa ((n_a·n_b − count)/count)."""
    best: tuple[float, int, int, int] | None = None
    for nb in range(1, count + 1):
        na = math.ceil(count / nb)
        imbalance = abs(math.log((a / na) / (b / nb))) if a > 0 and b > 0 else 0.0
        key = (round(imbalance + (na * nb - count) / count, 9), na * nb - count, na, nb)
        if best is None or key < best:
            best = key
    assert best is not None
    return best[2], best[3]


def _issue(code: ErrorCode, message: str, space_id: str, **data: object) -> Issue:
    severity = Severity.ERROR if code == ErrorCode.PLAYBOOK_MISSING_DATA else Severity.WARNING
    return Issue(
        code=code,
        severity=severity,
        message=message,
        entity_type="space",
        entity_id=space_id,
        data=data,
    )


def _blocked_area(
    polygon: BaseGeometry, partitions: Sequence[WallFace], clearance_m: float
) -> BaseGeometry:
    """Vùng không đặt đèn: vách nằm bên trong phòng, nới thêm khoảng cách playbook."""
    inner = polygon.buffer(-GEOMETRY_TOL_M)
    shapes = []
    for wall in partitions:
        axis = LineString([(wall.start.x, wall.start.y), (wall.end.x, wall.end.y)])
        if axis.length > 0 and axis.intersection(inner).length > GEOMETRY_TOL_M:
            shapes.append(axis.buffer(wall.thickness_m / 2 + clearance_m))
    return unary_union(shapes)


def _grid_points(
    polygon: BaseGeometry,
    blocked: BaseGeometry,
    origin: tuple[float, float],
    axes: Axes,
    a: float,
    b: float,
    na: int,
    nb: int,
    ceiling: Callable[[float, float], float | None],
    clearance_m: float,
) -> list[Point3]:
    """Tâm ô lưới nằm trong phòng; tâm bị vách chắn, hoặc sát hay lọt qua mép phòng (chữ L quanh thông
    tầng), thì dời tới điểm gần nhất trong ô còn trống và cách mép ``clearance_m``. Phòng quá hẹp để
    cách mép: giữ tâm nằm trong phòng."""
    (x0, y0), (ux, uy, vx, vy) = origin, axes
    region = polygon.buffer(GEOMETRY_TOL_M)
    inset = polygon.buffer(-max(clearance_m, GEOMETRY_TOL_M), join_style="mitre")
    points: list[Point3] = []
    for j in range(nb):
        for i in range(na):
            s, t = (i + 0.5) * a / na, (j + 0.5) * b / nb
            x, y = x0 + s * ux + t * vx, y0 + s * uy + t * vy
            if not region.contains(Point(x, y)):
                continue
            is_blocked = blocked.intersects(Point(x, y))
            if is_blocked or inset.distance(Point(x, y)) > EDGE_EPS_M or inset.is_empty:
                hs, ht = a / na / 2, b / nb / 2
                cell = Polygon(
                    [
                        (x + p * hs * ux + q * ht * vx, y + p * hs * uy + q * ht * vy)
                        for p, q in ((-1, -1), (1, -1), (1, 1), (-1, 1))
                    ]
                )
                closed = blocked.buffer(GEOMETRY_TOL_M / 10)
                free = cell.intersection(inset).difference(closed)
                if free.is_empty and is_blocked:
                    free = cell.intersection(polygon).difference(closed)
                if not free.is_empty:
                    near = nearest_points(free, Point(x, y))[0]
                    x, y = near.x, near.y
                elif is_blocked or not polygon.contains(Point(x, y)):
                    continue
            top = ceiling(x, y)
            if top is None:
                continue
            points.append(Point3(x=round(x, ROUND_M), y=round(y, ROUND_M), z=round(top, ROUND_M)))
    return points


def _void_issues(geometry: SpaceGeometry, space_id: str, void_m2: float) -> list[Issue]:
    """Cảnh báo phần phòng không có trần của tầng phía trên: engine không đặt đèn ở đó."""
    if void_m2 <= 0:
        return []
    parts = []
    for kind, label in (("thong_tang", "thông tầng"), ("ho_troi", "hở trời")):
        area = sum(z.area_m2 for z in geometry.ceiling_zones if z.kind == kind)
        if area > 0:
            parts.append(f"{area:.1f} m² {label}")
    return [
        _issue(
            ErrorCode.LIGHTING_VOID_UNLIT,
            f"{' và '.join(parts)} chưa được chiếu sáng: engine chỉ đặt đèn dưới trần của tầng",
            space_id,
            void_area_m2=round(void_m2, 2),
        )
    ]


def compute_room_lighting(
    space: Space,
    geometry: SpaceGeometry,
    standards: Sequence[LightingStandard],
    luminaires: Sequence[Luminaire],
    utilization: Sequence[UtilizationFactor],
    *,
    ceiling_rule: CeilingLuminaireRule | None = None,
    partitions: Sequence[WallFace] = (),
    partition_clearance_m: float = 0.0,
) -> RoomLighting:
    """Số đèn, lưới bố trí (tâm đèn trên trần), độ rọi đạt được, W/m² cho một phòng. M14:
    ``ceiling_rule`` chọn đèn theo loại trần; phòng không vuông tăng lưới tới khi số đèn nằm trong
    phòng đủ lux; đèn cách vách trong phòng ``partition_clearance_m``. M19: chỉ tính và đặt đèn dưới
    trần của tầng; thông tầng/hở trời để trống kèm cảnh báo, đèn cách mép cùng khoảng cách với vách."""
    sid = space.space_id
    room: BaseGeometry = Polygon([(p.x, p.y) for p in geometry.footprint])
    if not room.is_valid:
        room = room.buffer(0)
    void = void_area_m2(geometry)
    polygon = mounting_area(geometry, room, partition_clearance_m)
    area = float(polygon.area)
    empty: tuple[float, float, tuple[float, float], Axes] = (
        0.0,
        0.0,
        (0.0, 0.0),
        (1.0, 0.0, 0.0, 1.0),
    )
    a, b, origin, axes = _rectangle(polygon) if area > 0 else empty
    base = RoomLighting(
        space_id=sid,
        standard_id=None,
        space_label=None,
        luminaire_id=None,
        area_m2=round(area, 3),
        length_m=round(a, 3),
        width_m=round(b, 3),
        void_area_m2=round(void, 3),
        mounting_height_m=None,
        room_index=None,
        utilization_factor=None,
        maintenance_factor=None,
        required_lux=None,
    )
    standard = match_standard(space, standards)
    if standard is None:
        return base.model_copy(
            update={
                "issues": [
                    _issue(
                        ErrorCode.PLAYBOOK_MISSING_DATA,
                        "Playbook thiếu tiêu chuẩn chiếu sáng (tieu_chuan_chieu_sang) cho phòng",
                        sid,
                        table="tieu_chuan_chieu_sang",
                    )
                ]
            }
        )
    base = base.model_copy(
        update={
            "standard_id": standard.standard_id,
            "space_label": standard.space_label,
            "required_lux": standard.required_lux,
            "maintenance_factor": standard.maintenance_factor,
            "lpd_max_w_m2": standard.lpd_max_w_m2,
            "rule_ids": [standard.standard_id],
        }
    )
    if standard.required_lux <= 0 or room.area <= 0:
        return base.model_copy(update={"achieved_lux": 0.0, "lpd_w_m2": 0.0})
    luminaire_id = standard.luminaire_id
    if ceiling_rule is not None and luminaire_id not in ceiling_rule.accepted_ids:
        luminaire_id = ceiling_rule.luminaire_id
    luminaire = next((x for x in luminaires if x.luminaire_id == luminaire_id), None)
    if luminaire is None:
        return base.model_copy(
            update={
                "issues": [
                    _issue(
                        ErrorCode.PLAYBOOK_MISSING_DATA,
                        f"Playbook thiếu đèn {luminaire_id} (den_chieu_sang)",
                        sid,
                        table="den_chieu_sang",
                    )
                ]
            }
        )
    unlit = _void_issues(geometry, sid, void)
    top = main_ceiling_z(geometry) if area > 0 else None
    if top is None and any(z.kind == "thong_tang" for z in geometry.ceiling_zones):
        return base.model_copy(update={"luminaire_id": luminaire.luminaire_id, "issues": unlit})
    if top is None:
        return base.model_copy(
            update={
                "luminaire_id": luminaire.luminaire_id,
                "issues": [
                    _issue(
                        ErrorCode.GEOMETRY_MISSING,
                        "Phòng không có trần/sàn trên: không tính được độ cao treo đèn",
                        sid,
                    )
                ],
            }
        )
    h = top - geometry.floor_z_m - standard.work_plane_height_m
    if h <= 0:
        return base.model_copy(
            update={
                "luminaire_id": luminaire.luminaire_id,
                "issues": [
                    _issue(
                        ErrorCode.GEOMETRY_MISSING,
                        "Trần thấp hơn mặt làm việc: không tính được chỉ số phòng",
                        sid,
                        height_m=round(h, 3),
                    )
                ],
            }
        )
    k = a * b / (h * (a + b))
    found = utilization_factor(utilization, luminaire.distribution, k)
    if found is None:
        return base.model_copy(
            update={
                "luminaire_id": luminaire.luminaire_id,
                "mounting_height_m": round(h, 3),
                "room_index": round(k, 3),
                "issues": [
                    _issue(
                        ErrorCode.PLAYBOOK_MISSING_DATA,
                        f"Playbook thiếu hệ số sử dụng cho kiểu phân bố {luminaire.distribution}",
                        sid,
                        table="he_so_su_dung_den",
                    )
                ],
            }
        )
    u, in_table = found
    mf = standard.maintenance_factor
    count = max(1, math.ceil(standard.required_lux * area / (u * mf * luminaire.flux_lm)))
    blocked = _blocked_area(polygon, partitions, partition_clearance_m)
    if void > 0:
        edge = void_shape(geometry).buffer(partition_clearance_m)
        blocked = unary_union([blocked, edge])
    ceiling = geometry.ceiling_z_at
    na, nb = grid_shape(count, a, b)
    points = _grid_points(
        polygon, blocked, origin, axes, a, b, na, nb, ceiling, partition_clearance_m
    )
    # Điểm rơi ngoài phòng (chữ L) hoặc sát vách bị bỏ → tăng dần lưới tới khi đủ đèn trong phòng.
    for total in range(count + 1, GRID_GROWTH * count + 1):
        if len(points) >= count:
            break
        grid = grid_shape(total, a, b)
        more = _grid_points(
            polygon, blocked, origin, axes, a, b, *grid, ceiling, partition_clearance_m
        )
        if len(more) > len(points):
            (na, nb), points = grid, more
    n = len(points)
    achieved = n * luminaire.flux_lm * u * mf / area
    power = n * luminaire.power_w
    lpd = power / area
    spacing = max(a / na, b / nb)
    issues: list[Issue] = list(unlit)
    if not in_table:
        issues.append(
            Issue(
                code=ErrorCode.PLAYBOOK_MISSING_DATA,
                severity=Severity.WARNING,
                message=f"Chỉ số phòng K={k:.2f} ngoài bảng hệ số sử dụng: dùng giá trị biên",
                entity_type="space",
                entity_id=sid,
                data={"room_index": round(k, 3)},
            )
        )
    if achieved + 1e-9 < standard.required_lux:
        issues.append(
            _issue(
                ErrorCode.LIGHTING_BELOW_TARGET,
                f"Độ rọi đạt {achieved:.0f} lux < yêu cầu {standard.required_lux:.0f} lux",
                sid,
                achieved_lux=round(achieved, 1),
                required_lux=standard.required_lux,
            )
        )
    if standard.lpd_max_w_m2 is not None and lpd > standard.lpd_max_w_m2 + 1e-9:
        issues.append(
            _issue(
                ErrorCode.LIGHTING_LPD_EXCEEDED,
                f"Mật độ công suất {lpd:.1f} W/m² > tối đa {standard.lpd_max_w_m2} W/m²",
                sid,
                lpd_w_m2=round(lpd, 2),
                lpd_max_w_m2=standard.lpd_max_w_m2,
            )
        )
    if spacing > luminaire.max_spacing_ratio * h + 1e-9:
        issues.append(
            _issue(
                ErrorCode.LIGHTING_SPACING_EXCEEDED,
                f"Khoảng cách đèn {spacing:.2f} m > {luminaire.max_spacing_ratio}·h = "
                f"{luminaire.max_spacing_ratio * h:.2f} m (độ đồng đều kém)",
                sid,
                spacing_m=round(spacing, 3),
            )
        )
    for item in (standard, luminaire):
        if item.verification_status != APPROVED_STATUS:
            ident = getattr(item, "standard_id", None) or getattr(item, "luminaire_id", "")
            issues.append(
                Issue(
                    code=ErrorCode.PLAYBOOK_UNVERIFIED,
                    severity=Severity.WARNING,
                    message=f"Số liệu chiếu sáng {ident} chưa được phê duyệt",
                    entity_type="playbook_rule",
                    entity_id=ident,
                    rule_id=ident,
                    data={"verification_status": item.verification_status},
                )
            )
    return base.model_copy(
        update={
            "luminaire_id": luminaire.luminaire_id,
            "mounting_height_m": round(h, 3),
            "room_index": round(k, 3),
            "utilization_factor": round(u, 4),
            "luminaire_count": n,
            "achieved_lux": round(achieved, 1),
            "power_w": round(power, 2),
            "lpd_w_m2": round(lpd, 2),
            "grid": [na, nb],
            "spacing_m": round(spacing, 3),
            "points": points,
            "rule_ids": [standard.standard_id, luminaire.luminaire_id],
            "issues": issues,
        }
    )
