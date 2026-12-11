"""Ứng viên ổ cắm (docs/architecture.md §10.9, F044): engine sinh vị trí hợp lệ, LLM chọn.

Mỗi tường của phòng: điểm thử = lưới đều + điểm neo (sát góc, giữa tường, ngay ngoài vùng chặn của
cửa, cạnh thiết bị cố định). Điểm vi phạm lọc cứng bị loại kèm lý do; điểm giữ lại được gộp (ưu tiên
điểm neo), giới hạn số lượng mỗi tường và gắn tag ngắn mô tả ngữ cảnh để LLM chọn. Mọi khoảng cách
lấy từ ``tham_so_thiet_ke`` nhóm ``bo_tri`` (không hard-code). Thuần, tất định.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from contracts.common import Point3
from contracts.placement import OutletCandidate, OutletCandidates, RejectedCandidate
from contracts.playbook import DesignParameter
from contracts.project import Opening, SpaceGeometry, WallFace
from engines.devices.slots import (
    CORNER_CLEARANCE,
    ROUND_CM,
    faces_room,
    opening_labels,
    wall_labels,
    wall_length,
    wall_point,
)
from engines.validation.placements import GEOMETRY_TOL_M

GRID = "BO_TRI_O_CAM_LUOI_M"
EDGE = "BO_TRI_O_CAM_CACH_MEP_CUA_M"
EQUIPMENT_CLEARANCE = "BO_TRI_O_CAM_CACH_THIET_BI_M"
NEAR = "BO_TRI_O_CAM_GAN_M"
MAX_PER_WALL = "BO_TRI_O_CAM_TOI_DA_MOI_TUONG"
OUTLET_PARAMETERS = (CORNER_CLEARANCE, GRID, EDGE, EQUIPMENT_CLEARANCE, NEAR, MAX_PER_WALL)
EPS = 1e-6
PARALLEL_SIN = (
    0.1  # sin góc tối đa giữa hai tường coi là song song (hình học, không phải giá trị điện)
)


def outlet_parameters(
    parameters: Mapping[str, DesignParameter] | Sequence[DesignParameter],
) -> tuple[dict[str, float], list[str]]:
    """(giá trị, mã thiếu) của tham số sinh ứng viên ổ cắm."""
    items = parameters.values() if isinstance(parameters, Mapping) else parameters
    found = {
        p.code: float(p.value_num)
        for p in items
        if p.code in OUTLET_PARAMETERS and p.value_num is not None
    }
    return found, [k for k in OUTLET_PARAMETERS if k not in found]


@dataclass(frozen=True)
class _Probe:
    at: float
    anchor: bool


def _ref(label: str, at: float) -> str:
    return f"{label}@{round(at, ROUND_CM):.2f}"


def _tag_name(name: str) -> str:
    return "_".join(name.strip().lower().split()) or "thiet_bi"


def _unit(wall: WallFace) -> tuple[float, float]:
    length = wall_length(wall)
    return (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length


def _param_on(wall: WallFace, x: float, y: float) -> tuple[float, float]:
    """(vị trí dọc tường, khoảng cách vuông góc tới trục tường) của điểm (x, y)."""
    ux, uy = _unit(wall)
    dx, dy = x - wall.start.x, y - wall.start.y
    return dx * ux + dy * uy, abs(dx * uy - dy * ux)


def _box_distance(opening: Opening, x: float, y: float) -> float:
    box = opening.bbox
    dx = max(box.min.x - x, 0.0, x - box.max.x)
    dy = max(box.min.y - y, 0.0, y - box.max.y)
    return math.hypot(dx, dy)


def room_segment(geometry: SpaceGeometry, wall: WallFace) -> tuple[float, float]:
    """Đoạn [s0, s1] của tường giáp phòng (tường dài chạy qua nhiều phòng): hình chiếu các đỉnh
    mặt bằng nằm sát tường; không có đỉnh nào → cả tường."""
    length = wall_length(wall)
    params = [
        at
        for p in geometry.footprint
        for at, offset in [_param_on(wall, p.x, p.y)]
        if offset <= wall.thickness_m + GEOMETRY_TOL_M
    ]
    if len(params) < 2:
        return 0.0, length
    return max(0.0, min(params)), min(length, max(params))


@dataclass(frozen=True)
class WallSite:
    """Đoạn tường giáp phòng và các khoảng bị chặn (cửa, cánh cửa, cửa sổ thấp) của một tường."""

    label: str
    wall: WallFace
    segment: tuple[float, float]
    blocks: tuple[tuple[float, float, str], ...]


def _blocks(
    label: str,
    labelled: Mapping[str, tuple[Opening, str, tuple[float, float]]],
    edge: float,
    outlet_top_z: float,
) -> list[tuple[float, float, str]]:
    blocks: list[tuple[float, float, str]] = []
    for _name, (opening, wall_label, (a, b)) in labelled.items():
        if wall_label != label:
            continue
        if opening.kind == "door":
            width = b - a
            blocks.append((a - edge, b + edge, "cua_di"))
            # Chưa biết hướng mở/bản lề (§10.9): chặn vùng cánh cửa cả hai phía.
            blocks.append((a - width - edge, a - edge, "canh_cua"))
            blocks.append((b + edge, b + width + edge, "canh_cua"))
        elif opening.bbox.min.z < outlet_top_z:
            blocks.append((a - edge, b + edge, "cua_so"))
    return blocks


def wall_sites(
    geometry: SpaceGeometry,
    openings: Sequence[Opening],
    params: Mapping[str, float],
    outlet_top_z: float,
) -> dict[str, WallSite]:
    """Mỗi tường của phòng: đoạn giáp phòng + khoảng bị chặn với ổ có đỉnh ở ``outlet_top_z``."""
    labelled = opening_labels(geometry, openings)
    return {
        label: WallSite(
            label=label,
            wall=wall,
            segment=room_segment(geometry, wall),
            blocks=tuple(_blocks(label, labelled, params[EDGE], outlet_top_z)),
        )
        for label, wall in wall_labels(geometry).items()
        if wall_length(wall) >= EPS
    }


def site_reason(
    geometry: SpaceGeometry,
    site: WallSite,
    at: float,
    params: Mapping[str, float],
    equipment: Sequence[tuple[str, Point3]] = (),
) -> str | None:
    """Lý do vị trí ``at`` trên tường không đặt được ổ cắm (lọc cứng F044); None = hợp lệ."""
    if not 0 <= at <= wall_length(site.wall) or not faces_room(geometry, site.wall, at):
        return "khong_giap_phong"
    point = wall_point(geometry, site.wall, at, 0.0)
    return _reason(
        at,
        site.segment,
        params[CORNER_CLEARANCE],
        site.blocks,
        point,
        equipment,
        params[EQUIPMENT_CLEARANCE],
    )


def outlet_candidates(
    geometry: SpaceGeometry,
    openings: Sequence[Opening],
    params: Mapping[str, float],
    outlet_top_z: float,
    equipment: Sequence[tuple[str, Point3]] = (),
) -> OutletCandidates:
    """Ứng viên ổ cắm của một phòng. ``outlet_top_z``: cao độ thế giới đỉnh ổ cắm (cửa sổ có đáy
    thấp hơn mới chặn). ``equipment``: (tên, vị trí) thiết bị cố định trong phòng."""
    clear, grid, edge = params[CORNER_CLEARANCE], params[GRID], params[EDGE]
    eq_clear, near = params[EQUIPMENT_CLEARANCE], params[NEAR]
    max_per_wall = int(params[MAX_PER_WALL])
    walls = wall_labels(geometry)
    labelled = opening_labels(geometry, openings)

    kept: list[tuple[str, float, float, float, bool]] = []  # (tường, at, x, y, neo)
    rejected: list[RejectedCandidate] = []
    for label, wall in walls.items():
        length = wall_length(wall)
        if length < EPS:
            continue
        s0, s1 = room_segment(geometry, wall)
        blocks = _blocks(label, labelled, edge, outlet_top_z)
        probes: list[_Probe] = [_Probe(s0 + clear, True), _Probe(s1 - clear, True)]
        probes.append(_Probe((s0 + s1) / 2, True))
        for _name, (opening, wall_label, (a, b)) in labelled.items():
            if wall_label != label:
                continue
            if opening.kind == "door":
                width = b - a
                probes += [_Probe(a - width - edge, True), _Probe(b + width + edge, True)]
            elif opening.bbox.min.z < outlet_top_z:
                probes += [_Probe(a - edge, True), _Probe(b + edge, True)]
            else:
                probes.append(_Probe((a + b) / 2, True))  # dưới cửa sổ cao (bàn làm việc)
        for _name, point in equipment:
            at, offset = _param_on(wall, point.x, point.y)
            if offset <= wall.thickness_m + near and -EPS <= at <= length + EPS:
                probes += [_Probe(at - eq_clear, True), _Probe(at + eq_clear, True)]
        count = max(1, math.floor(max(s1 - s0 - 2 * clear, 0.0) / grid) + 1)
        start = (s0 + s1 - (count - 1) * grid) / 2
        probes += [_Probe(start + i * grid, False) for i in range(count)]

        seen: set[float] = set()
        accepted: list[tuple[float, float, float, bool]] = []
        for probe in sorted(probes, key=lambda p: (not p.anchor, p.at)):
            at = round(probe.at, ROUND_CM)
            if at in seen or not 0 <= at <= length:
                continue
            seen.add(at)
            if not faces_room(geometry, wall, at):
                continue  # đoạn tường của phòng khác: bỏ qua, không phải lựa chọn sai
            point = wall_point(geometry, wall, at, 0.0)
            reason = _reason(at, (s0, s1), clear, blocks, point, equipment, eq_clear)
            if reason is not None:
                rejected.append(
                    RejectedCandidate(
                        wall_ref=_ref(label, at), x_m=point.x, y_m=point.y, reason=reason
                    )
                )
                continue
            if any(abs(at - other) < grid - EPS for other, *_ in accepted):
                continue  # gộp với điểm đã giữ (điểm neo được xét trước)
            accepted.append((at, point.x, point.y, probe.anchor))
        chosen, extra = _cap(accepted, max_per_wall)
        for at, x, y, _anchor in extra:
            rejected.append(
                RejectedCandidate(wall_ref=_ref(label, at), x_m=x, y_m=y, reason="vuot_so_luong")
            )
        kept += [(label, at, x, y, anchor) for at, x, y, anchor in sorted(chosen)]

    # Tường IFC có thể bị tách thành nhiều đoạn thẳng hàng/chồng nhau: gộp theo khoảng cách thực
    # giữa mọi tường (điểm neo trước), giữ thứ tự tường cho nhãn O*.
    order = {label: i for i, label in enumerate(walls)}
    unique: list[tuple[str, float, float, float, bool]] = []
    for item in sorted(kept, key=lambda k: (not k[4], order[k[0]], k[1])):
        if all(math.hypot(item[2] - u[2], item[3] - u[3]) >= grid - EPS for u in unique):
            unique.append(item)
    kept = sorted(unique, key=lambda k: (order[k[0]], k[1]))

    candidates = []
    for i, (label, at, x, y, anchor) in enumerate(kept):
        tags = _tags(geometry, walls, labelled, label, at, x, y, params, equipment)
        candidates.append(
            OutletCandidate(
                label=f"O{i + 1}", wall_ref=_ref(label, at), x_m=x, y_m=y, anchor=anchor, tags=tags
            )
        )
    rejected.sort(key=lambda r: (r.wall_ref.split("@")[0], float(r.wall_ref.split("@")[1])))
    return OutletCandidates(kept=candidates, rejected=rejected)


def _reason(
    at: float,
    segment: tuple[float, float],
    clear: float,
    blocks: Sequence[tuple[float, float, str]],
    point: Point3,
    equipment: Sequence[tuple[str, Point3]],
    eq_clear: float,
) -> str | None:
    if at < segment[0] + clear - EPS or at > segment[1] - clear + EPS:
        return "goc"
    for lo, hi, reason in sorted(blocks, key=lambda b: b[2] != "cua_di"):
        if lo + EPS < at < hi - EPS:
            return reason
    for _name, other in equipment:
        if math.hypot(other.x - point.x, other.y - point.y) < eq_clear - EPS:
            return "gan_thiet_bi"
    return None


def _cap(
    accepted: list[tuple[float, float, float, bool]], limit: int
) -> tuple[list[tuple[float, float, float, bool]], list[tuple[float, float, float, bool]]]:
    """Giữ tối đa ``limit`` điểm: ưu tiên điểm neo, phần còn lại rải đều theo vị trí."""
    if len(accepted) <= limit:
        return accepted, []
    anchors = sorted(p for p in accepted if p[3])
    grid = sorted(p for p in accepted if not p[3])
    if len(anchors) >= limit:
        chosen = _spread(anchors, limit)
    else:
        chosen = anchors + _spread(grid, limit - len(anchors))
    keep = set(chosen)
    return chosen, sorted(p for p in accepted if p not in keep)


def _spread(
    points: list[tuple[float, float, float, bool]], n: int
) -> list[tuple[float, float, float, bool]]:
    if n <= 0:
        return []
    if n == 1:
        return [points[len(points) // 2]]
    step = (len(points) - 1) / (n - 1)
    return [points[round(i * step)] for i in range(n)]


def _tags(
    geometry: SpaceGeometry,
    walls: Mapping[str, WallFace],
    labelled: Mapping[str, tuple[Opening, str, tuple[float, float]]],
    label: str,
    at: float,
    x: float,
    y: float,
    params: Mapping[str, float],
    equipment: Sequence[tuple[str, Point3]],
) -> list[str]:
    wall = walls[label]
    s0, s1 = room_segment(geometry, wall)
    near, grid = params[NEAR], params[GRID]
    tags: list[str] = []
    if wall.is_external is not None:
        tags.append("ngoai" if wall.is_external else "trong")
    if min(at - s0, s1 - at) <= near:
        tags.append("goc")
    if abs(at - (s0 + s1) / 2) < grid / 2:
        tags.append("giua")
    ux, uy = _unit(wall)
    for name, (opening, wall_label, (a, b)) in labelled.items():
        if opening.kind == "window" and wall_label == label and a <= at <= b:
            tags.append(f"duoi_{name}")  # dưới cửa sổ cao
        elif _box_distance(opening, x, y) <= near:
            tags.append(f"canh_{name}")
        if opening.kind != "window" or wall_label == label:
            continue
        other = walls[wall_label]
        vx, vy = _unit(other)
        if abs(ux * vy - uy * vx) > PARALLEL_SIN:
            continue
        t, _offset = _param_on(other, x, y)
        if a <= t <= b:
            tags.append(f"doi_{name}")
    for name, point in equipment:
        if math.hypot(point.x - x, point.y - y) <= near:
            tags.append(f"canh_{_tag_name(name)}")
    return tags
