"""Gợi ý vị trí tủ điện trên mặt tường (docs/architecture.md §11.4 ``panel_suggest_location``).

Engine thuần: nhận ``PanelDesignContext`` (tham số, ``PanelLocationRule``) và hình học một tầng
(``StoreyGeometry``: phòng, mặt tường, cửa, thiết bị đã đặt, điểm trục kỹ thuật). Không I/O.

Không hard-code giá trị kỹ thuật: cao độ đáy tủ ``CAO_DO_DAY_TU_M``, bước quét
``BUOC_QUET_VI_TRI_TU_M``, lớp trát ``LOP_TRAT_TOI_THIEU_M``, khoảng cách tới cửa và điểm phạt lấy
từ playbook. ``GEOMETRY_TOL_M`` chỉ là dung sai mô hình hóa hình học (như ``placement_validate``).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from contracts.common import (
    Dimensions,
    ErrorCode,
    Issue,
    MissingData,
    Point3,
    Severity,
    canonical_hash,
)
from contracts.panels import (
    LocationCandidate,
    PanelDesignContext,
    PanelLocation,
    SuggestLocationInput,
    SuggestLocationOutput,
)
from contracts.placement import Orientation, PlacedDevice
from contracts.playbook import PanelLocationRule
from contracts.project import Opening, Space, SpaceGeometry, WallFace
from engines.circuits.common import PlaybookBlocked, missing_parameter, num_parameter

BOTTOM_HEIGHT = "CAO_DO_DAY_TU_M"
SCAN_STEP = "BUOC_QUET_VI_TRI_TU_M"
MIN_PLASTER = "LOP_TRAT_TOI_THIEU_M"
GEOMETRY_TOL_M = 0.05
FACE_SIDE_SAMPLES = (
    16  # số điểm thăm dò chọn mặt tường nhìn vào phòng (không phải giá trị kỹ thuật)
)

Vec = tuple[float, float]


@dataclass
class StoreyGeometry:
    """Hình học một tầng của working model (đã ghim theo ``model_revision``)."""

    spaces: Sequence[Space]
    geometries: Mapping[str, SpaceGeometry]
    openings: Mapping[str, Sequence[Opening]]  # space_id → cửa/cửa sổ của phòng
    devices: Sequence[PlacedDevice] = ()
    riser_points_m: Sequence[Point3] = ()  # tâm hộp kỹ thuật/trục dự kiến trên tầng
    missing_space_ids: Sequence[str] = field(default_factory=list)  # phòng không đọc được hình học


@dataclass
class _Face:
    wall: WallFace
    origin: Vec  # điểm đầu trục tường
    u: Vec  # phương dọc tường
    n: Vec  # pháp tuyến hướng vào phòng
    length: float


@dataclass
class _Scan:
    space: Space
    face: _Face
    s: float
    face_point: Vec
    floor_z: float
    penalty: float
    rule_ids: list[str]


# --- hình học phẳng --------------------------------------------------------------------------


def _inside(polygon: Sequence[Vec], x: float, y: float) -> bool:
    inside = False
    for i, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(i + 1) % len(polygon)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _segment_distance(p: Vec, a: Vec, b: Vec) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = (
        0.0
        if length2 == 0
        else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    )
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _at(face: _Face, s: float, offset: float) -> Vec:
    return (
        face.origin[0] + face.u[0] * s + face.n[0] * offset,
        face.origin[1] + face.u[1] * s + face.n[1] * offset,
    )


def _face(wall: WallFace, polygon: Sequence[Vec], samples: int) -> _Face | None:
    """Mặt tường nhìn vào phòng: chọn phía pháp tuyến có nhiều điểm thăm dò nằm trong phòng."""
    dx, dy = wall.end.x - wall.start.x, wall.end.y - wall.start.y
    length = math.hypot(dx, dy)
    if length <= GEOMETRY_TOL_M:
        return None
    u = (dx / length, dy / length)
    best: tuple[int, Vec] | None = None
    for n in ((-u[1], u[0]), (u[1], -u[0])):
        face = _Face(wall, (wall.start.x, wall.start.y), u, n, length)
        hits = sum(
            _inside(
                polygon,
                *_at(face, length * (k + 0.5) / samples, wall.thickness_m / 2 + GEOMETRY_TOL_M),
            )
            for k in range(samples)
        )
        if hits and (best is None or hits > best[0]):
            best = (hits, n)
    if best is None:
        return None
    return _Face(wall, (wall.start.x, wall.start.y), u, best[1], length)


def _project(face: _Face, x: float, y: float) -> tuple[float, float]:
    """(s dọc tường, khoảng cách pháp tuyến tính từ mặt tường vào phòng)."""
    rx, ry = x - face.origin[0], y - face.origin[1]
    return (
        rx * face.u[0] + ry * face.u[1],
        rx * face.n[0] + ry * face.n[1] - face.wall.thickness_m / 2,
    )


# --- quy tắc playbook -------------------------------------------------------------------------


def _rules_for(
    rules: Sequence[PanelLocationRule], role: str, space_type: str | None
) -> list[PanelLocationRule]:
    if space_type is None:
        return []
    return sorted(
        (r for r in rules if r.space_type == space_type and r.panel_role in (role, "all")),
        key=lambda r: r.rule_id,
    )


def _parameters(context: PanelDesignContext, mounting: str) -> tuple[float, float, float]:
    params = context.parameters
    bottom = num_parameter(params, BOTTOM_HEIGHT)
    step = num_parameter(params, SCAN_STEP)
    plaster = num_parameter(params, MIN_PLASTER)
    missing: list[MissingData] = []
    if bottom is None:
        missing.append(missing_parameter(BOTTOM_HEIGHT, "Thiếu cao độ đáy tủ"))
    if step is None or step <= 0:
        missing.append(missing_parameter(SCAN_STEP, "Thiếu bước quét vị trí tủ (> 0)"))
    if mounting == "recessed" and plaster is None:
        missing.append(missing_parameter(MIN_PLASTER, "Thiếu lớp trát tối thiểu cho tủ âm tường"))
    if missing:
        raise PlaybookBlocked(missing)
    return bottom or 0.0, step or 0.0, plaster or 0.0


# --- engine ----------------------------------------------------------------------------------


def suggest_location(
    context: PanelDesignContext, request: SuggestLocationInput, geometry: StoreyGeometry
) -> tuple[SuggestLocationOutput, list[Issue], list[str]]:
    """Trả ``max_candidates`` vị trí tốt nhất (score nhỏ hơn là tốt hơn), tất định.

    Raise ``PlaybookBlocked`` khi thiếu tham số playbook bắt buộc.
    """
    bottom, step, plaster = _parameters(context, request.mounting)
    env = request.envelope_m
    issues: list[Issue] = []
    assumptions: list[str] = []
    rejected: dict[str, int] = {}

    def reject(reason: str) -> None:
        rejected[reason] = rejected.get(reason, 0) + 1

    for space_id in geometry.missing_space_ids:
        issues.append(
            Issue(
                code=ErrorCode.GEOMETRY_MISSING,
                severity=Severity.WARNING,
                message=f"Phòng {space_id} không có hình học đọc được, bỏ qua khi tìm vị trí tủ",
                entity_type="space",
                entity_id=space_id,
            )
        )

    spaces = [s for s in geometry.spaces if s.storey_id == request.storey_id]
    if request.preferred_space_ids:
        preferred = set(request.preferred_space_ids)
        spaces = [s for s in spaces if s.space_id in preferred]

    untyped: set[str] = set()
    scans: list[_Scan] = []
    for space in sorted(spaces, key=lambda s: s.space_id):
        space_geometry = geometry.geometries.get(space.space_id)
        if space_geometry is None or len(space_geometry.footprint) < 3:
            continue
        rules = _rules_for(context.panel_location_rules, request.panel_role, space.space_type)
        forbidden = [r for r in rules if not r.allowed]
        if forbidden:
            reject("forbidden_space")
            continue
        if not rules:
            untyped.add(space.space_type or "unknown")
        penalty = max((r.penalty for r in rules), default=0.0)
        clearance = max(
            (r.min_door_clearance_m for r in rules if r.min_door_clearance_m is not None),
            default=0.0,
        )
        scans.extend(
            _scan_space(
                space,
                space_geometry,
                geometry,
                request,
                bottom=bottom,
                step=step,
                plaster=plaster,
                penalty=penalty,
                clearance=clearance,
                rule_ids=[r.rule_id for r in rules],
                reject=reject,
            )
        )

    if untyped:
        assumptions.append(
            "Không có PanelLocationRule cho loại phòng "
            + ", ".join(sorted(untyped))
            + f" (vai trò {request.panel_role}): coi là được phép, điểm phạt 0"
        )
    if not geometry.riser_points_m:
        assumptions.append("Tầng không có hộp kỹ thuật/trục dự kiến: distance_to_riser = 0")

    ranked = []
    for scan in scans:
        breakdown = _score(scan, request, geometry)
        ranked.append((round(sum(breakdown.values()), 6), scan, breakdown))
    ranked.sort(key=lambda r: (r[0], r[1].space.space_id, r[1].face.wall.wall_id, r[1].s))

    chosen: list[tuple[float, _Scan, dict[str, float]]] = []
    for item in ranked:
        if len(chosen) >= request.max_candidates:
            break
        scan = item[1]
        if any(
            c[1].space.space_id == scan.space.space_id
            and c[1].face.wall.wall_id == scan.face.wall.wall_id
            and abs(c[1].s - scan.s) < env.width_m
            for c in chosen
        ):
            continue
        chosen.append(item)

    candidates = [
        _candidate(context, request, score, scan, breakdown, bottom)
        for score, scan, breakdown in chosen
    ]
    if not candidates:
        issues.append(
            Issue(
                code=ErrorCode.PANEL_LOCATION_INVALID,
                severity=Severity.ERROR,
                message=(
                    f"Không tìm được vị trí hợp lệ cho tủ {request.panel_id} trên tầng "
                    f"{request.storey_id}"
                ),
                entity_type="panel",
                entity_id=request.panel_id,
                data={"rejected": dict(sorted(rejected.items()))},
            )
        )
    output = SuggestLocationOutput(
        candidates=candidates, geometry_revision=context.source_refs.model_revision
    )
    return output, issues, assumptions


def _scan_space(
    space: Space,
    space_geometry: SpaceGeometry,
    geometry: StoreyGeometry,
    request: SuggestLocationInput,
    *,
    bottom: float,
    step: float,
    plaster: float,
    penalty: float,
    clearance: float,
    rule_ids: list[str],
    reject: Callable[[str], None],
) -> list[_Scan]:
    env = request.envelope_m
    polygon = [(p.x, p.y) for p in space_geometry.footprint]
    floor_z = space_geometry.floor_z_m
    z_low, z_high = floor_z + bottom, floor_z + bottom + env.height_m
    space_openings = list(geometry.openings.get(space.space_id, ()))
    all_openings = {o.element_id: o for ops in geometry.openings.values() for o in ops}
    result: list[_Scan] = []
    for wall in sorted(space_geometry.walls, key=lambda w: w.wall_id):
        samples = max(
            1, int(math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y) / step)
        )
        face = _face(wall, polygon, samples)
        if face is None or face.length < env.width_m:
            reject("wall_too_short")
            continue
        if request.mounting == "recessed" and wall.thickness_m < env.depth_m + plaster:
            reject("wall_too_thin")
            continue
        if bottom + env.height_m > wall.height_m + GEOMETRY_TOL_M or (
            space_geometry.ceiling_z_m is not None and z_high > space_geometry.ceiling_z_m
        ):
            reject("too_tall")
            continue
        wall_openings = sorted(
            (o for o in all_openings.values() if o.host_wall_id == wall.wall_id),
            key=lambda o: o.element_id,
        )
        other_doors = [
            o for o in space_openings if o.kind == "door" and o.host_wall_id != wall.wall_id
        ]
        half_w = env.width_m / 2
        count = int((face.length - env.width_m) / step + 1e-9) + 1
        for k in range(count):
            s = half_w + k * step
            face_s = _at(face, s, wall.thickness_m / 2)
            probe = wall.thickness_m / 2 + GEOMETRY_TOL_M
            if not all(_inside(polygon, *_at(face, s + d, probe)) for d in (-half_w, 0.0, half_w)):
                reject("outside_space")
                continue
            reason = _collision(
                face,
                s,
                half_w,
                z_low,
                z_high,
                request,
                wall_openings,
                other_doors,
                geometry.devices,
                clearance,
            )
            if reason:
                reject(reason)
                continue
            result.append(_Scan(space, face, round(s, 6), face_s, floor_z, penalty, rule_ids))
    return result


def _collision(
    face: _Face,
    s: float,
    half_w: float,
    z_low: float,
    z_high: float,
    request: SuggestLocationInput,
    wall_openings: Sequence[Opening],
    other_doors: Sequence[Opening],
    devices: Sequence[PlacedDevice],
    clearance: float,
) -> str | None:
    lo, hi = s - half_w, s + half_w
    for opening in wall_openings:
        box = opening.bbox
        ss = [
            _project(face, x, y)[0] for x in (box.min.x, box.max.x) for y in (box.min.y, box.max.y)
        ]
        margin = clearance if opening.kind == "door" else 0.0
        if hi <= min(ss) - margin or lo >= max(ss) + margin:
            continue
        if opening.kind == "door" or (z_low < box.max.z and z_high > box.min.z):
            return f"{opening.kind}_collision"

    depth = request.envelope_m.depth_m if request.mounting == "surface" else 0.0
    front_a = _at(face, lo, face.wall.thickness_m / 2 + depth)
    front_b = _at(face, hi, face.wall.thickness_m / 2 + depth)
    for door in other_doors:
        box = door.bbox
        centre = ((box.min.x + box.max.x) / 2, (box.min.y + box.max.y) / 2)
        swing = max(box.max.x - box.min.x, box.max.y - box.min.y)  # vùng mở cánh ≈ bề rộng cửa
        if z_low < box.max.z and _segment_distance(centre, front_a, front_b) < swing + clearance:
            return "door_swing"

    for device in devices:
        p = device.position_m
        if not z_low - GEOMETRY_TOL_M <= p.z <= z_high + GEOMETRY_TOL_M:
            continue
        ds, dn = _project(face, p.x, p.y)
        if not lo - GEOMETRY_TOL_M <= ds <= hi + GEOMETRY_TOL_M:
            continue
        if request.mounting == "recessed":
            if device.host_id == face.wall.wall_id or abs(dn) <= GEOMETRY_TOL_M:
                return "device_collision"
        elif -GEOMETRY_TOL_M <= dn <= depth + GEOMETRY_TOL_M:
            return "device_collision"
    return None


def _score(
    scan: _Scan, request: SuggestLocationInput, geometry: StoreyGeometry
) -> dict[str, float]:
    x, y = scan.face_point
    centre = request.load_center_m
    risers = [math.hypot(x - r.x, y - r.y) for r in geometry.riser_points_m]
    doors = [
        math.hypot(x - (o.bbox.min.x + o.bbox.max.x) / 2, y - (o.bbox.min.y + o.bbox.max.y) / 2)
        for o in geometry.openings.get(scan.space.space_id, ())
        if o.kind == "door"
    ]
    return {
        "distance_to_load_center": round(math.hypot(x - centre.x, y - centre.y), 6),
        "distance_to_riser": round(min(risers), 6) if risers else 0.0,
        "access": round(min(doors), 6) if doors else 0.0,
        "rule_penalty": float(scan.penalty),
    }


def _candidate(
    context: PanelDesignContext,
    request: SuggestLocationInput,
    score: float,
    scan: _Scan,
    breakdown: dict[str, float],
    bottom: float,
) -> LocationCandidate:
    env, face = request.envelope_m, scan.face
    back_offset = face.wall.thickness_m / 2 - (
        env.depth_m if request.mounting == "recessed" else 0.0
    )
    bx, by = _at(face, scan.s, back_offset)
    candidate_id = (
        "loc-"
        + canonical_hash(
            {
                "panel_id": request.panel_id,
                "model_revision": context.source_refs.model_revision,
                "space_id": scan.space.space_id,
                "wall_id": face.wall.wall_id,
                "s": scan.s,
                "mounting": request.mounting,
                "envelope": env,
            }
        )[:16]
    )
    issues = []
    if scan.penalty > 0:
        issues.append(
            Issue(
                code=ErrorCode.PANEL_LOCATION_INVALID,
                severity=Severity.INFO,
                message=(
                    f"Phòng {scan.space.name} bị phạt {scan.penalty:g} theo quy tắc vị trí tủ"
                ),
                entity_type="panel",
                entity_id=request.panel_id,
                rule_id=scan.rule_ids[0] if scan.rule_ids else None,
                data={"rule_ids": list(scan.rule_ids)},
            )
        )
    return LocationCandidate(
        candidate_id=candidate_id,
        location=PanelLocation(
            space_id=scan.space.space_id,
            host_id=face.wall.wall_id,
            position_m=Point3(
                x=round(bx, 6),
                y=round(by, 6),
                z=round(scan.floor_z + bottom + env.height_m / 2, 6),
            ),
            orientation=Orientation(
                yaw_deg=round(math.degrees(math.atan2(face.n[1], face.n[0])) % 360, 6)
            ),
            mounting=request.mounting,
            candidate_id=candidate_id,
            score=score,
        ),
        score=score,
        score_breakdown=breakdown,
        issues=issues,
    )


# --- kiểm tra lại vị trí đã chọn (panel_validate, F015) --------------------------------------


def verify_location(
    context: PanelDesignContext,
    panel_id: str,
    panel_role: str,
    storey_id: str,
    envelope: Dimensions,
    location: PanelLocation,
    geometry: StoreyGeometry,
) -> str | None:
    """Kiểm lại một vị trí tủ với hình học working model hiện tại; trả lý do vi phạm hoặc None.

    Lý do: ``space_not_on_storey``, ``geometry_missing``, ``forbidden_space``,
    ``host_not_space_wall``, ``wall_too_thin``, ``outside_wall``, ``door_collision``,
    ``window_collision``, ``door_swing``, ``device_collision``. Raise ``PlaybookBlocked`` khi tủ âm
    tường mà thiếu ``LOP_TRAT_TOI_THIEU_M``.
    """
    space = next(
        (s for s in geometry.spaces if s.space_id == location.space_id),
        None,
    )
    if space is None or space.storey_id != storey_id:
        return "space_not_on_storey"
    space_geometry = geometry.geometries.get(space.space_id)
    if space_geometry is None or len(space_geometry.footprint) < 3:
        return "geometry_missing"
    rules = _rules_for(context.panel_location_rules, panel_role, space.space_type)
    if any(not r.allowed for r in rules):
        return "forbidden_space"
    wall = next((w for w in space_geometry.walls if w.wall_id == location.host_id), None)
    polygon = [(p.x, p.y) for p in space_geometry.footprint]
    face = None
    if wall is not None:
        face = _face(wall, polygon, FACE_SIDE_SAMPLES)
    if wall is None or face is None:
        return "host_not_space_wall"
    if location.mounting == "recessed":
        plaster = num_parameter(context.parameters, MIN_PLASTER)
        if plaster is None:
            raise PlaybookBlocked(
                [missing_parameter(MIN_PLASTER, "Thiếu lớp trát tối thiểu cho tủ âm tường")]
            )
        if wall.thickness_m < envelope.depth_m + plaster:
            return "wall_too_thin"
    p = location.position_m
    s, _ = _project(face, p.x, p.y)
    half_w = envelope.width_m / 2
    if s - half_w < -GEOMETRY_TOL_M or s + half_w > face.length + GEOMETRY_TOL_M:
        return "outside_wall"
    clearance = max(
        (r.min_door_clearance_m for r in rules if r.min_door_clearance_m is not None),
        default=0.0,
    )
    all_openings = {o.element_id: o for ops in geometry.openings.values() for o in ops}
    wall_openings = sorted(
        (o for o in all_openings.values() if o.host_wall_id == wall.wall_id),
        key=lambda o: o.element_id,
    )
    other_doors = [
        o
        for o in geometry.openings.get(space.space_id, ())
        if o.kind == "door" and o.host_wall_id != wall.wall_id
    ]
    request = SuggestLocationInput(
        panel_id=panel_id,
        panel_role=panel_role,
        storey_id=storey_id,
        load_center_m=p,
        envelope_m=envelope,
        mounting=location.mounting,
    )
    return _collision(
        face,
        s,
        half_w,
        p.z - envelope.height_m / 2,
        p.z + envelope.height_m / 2,
        request,
        wall_openings,
        other_doors,
        geometry.devices,
        clearance,
    )
