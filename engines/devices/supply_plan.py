"""Ổ cắm/đầu chờ cho từng thiết bị điện (docs/architecture.md §10.14, M13). Thuần, tất định.

Playbook (``thiet_bi_cap_dien``) quyết định ổ cắm hay đầu chờ, cao độ và cách tìm vị trí:

* Thiết bị có trong IFC → tường thiết bị tựa vào (không tựa tường nào → tường gần nhất).
* Thiết bị bổ sung từ bảng hỏi → ``canh_moc`` (cạnh nội thất mốc chưa dùng), ``do_tuong`` (giữa tường
  dài nhất còn trống), ``canh_cua`` (mép trên cửa), ``chi_ifc`` (không đoán, báo kỹ sư).

Lọc vị trí dùng chung ``WallPlanner`` của ổ cắm (góc, cửa, vùng tắm, chậu rửa, tủ cao).
Điều hòa, bình nóng lạnh, quạt hút, đèn sưởi do ``appliance_plan`` đặt; dàn nóng do ``outdoor_plan``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from contracts.common import Point3
from contracts.placement import FurnitureItem, PlannedSupply, SupplyPlan, UnplacedSupply
from contracts.playbook import FurnitureRule, SupplyRule
from contracts.project import WallFace
from engines.devices.furniture import classify, split_camel
from engines.devices.outlet_plan import (
    EPS,
    SEARCH_STEP_M,
    RoomOutletInputs,
    TakenPoint,
    WallPlanner,
    against_wall,
    wall_reach,
)
from engines.devices.slots import (
    ROUND_CM,
    faces_room,
    nearest_wall_ref,
    opening_labels,
    wall_length,
    wall_point,
)
from engines.textmatch import phrase_in, tokens

ABOVE_OPENING = "BO_TRI_TREN_MEP_CUA_M"

REASON_TEXT: dict[str, str] = {
    "khong_co_moc": "phòng không có nội thất làm mốc",
    "chi_ifc": "chưa có vị trí thiết bị trong IFC kiến trúc",
    "khong_co_cua": "phòng không có cửa phù hợp",
    "tran_thap": "không đủ khoảng trống trên mép cửa",
    "khong_co_tuong": "không đọc được tường của phòng",
    "khong_sat_tuong": "nội thất mốc không tựa tường",
    "khong_giap_phong": "không đoạn tường nào phù hợp",
    "goc": "quá sát góc tường",
    "cua_di": "vướng cửa đi",
    "canh_cua": "sau cánh cửa",
    "cua_so": "vướng cửa sổ",
    "gan_thiet_bi": "quá gần thiết bị khác",
    "vung_tam": "nằm trong vùng sen/bồn tắm",
    "sau_noi_that": "bị nội thất cao che",
    "trung_o_khac": "trùng ổ cắm khác",
    "bi_chan": "các vị trí quanh mốc đều bị chặn",
}


def reason_text(reason: str) -> str:
    if reason in REASON_TEXT:
        return REASON_TEXT[reason]
    return "quá gần chậu rửa/bếp" if reason.startswith("gan_") else reason


@dataclass(frozen=True)
class SupplyUnit:
    """Một thiết bị cần cấp điện. ``element`` None: bổ sung từ bảng hỏi, ``index`` là số thứ tự."""

    device_code: str
    requirement_id: str | None
    element: FurnitureItem | None
    index: int = 1


def match_supply_code(texts: Sequence[str | None], rules: Sequence[SupplyRule]) -> str | None:
    """Mã thiết bị theo từ khóa IFC. Từ khóa dài nhất thắng ("máy bơm tăng áp" > "máy bơm")."""
    words = [tokens(t) for t in (*texts, *(split_camel(t) for t in texts)) if t]
    best: tuple[int, str] | None = None
    for rule in rules:
        for keyword in rule.ifc_keywords:
            if any(phrase_in(keyword, w) for w in words):
                key = (-len(tokens(keyword)), rule.device_code)
                if best is None or key < best:
                    best = key
    return best[1] if best is not None else None


def ifc_units(
    devices: Sequence[FurnitureItem],
    furniture: Sequence[FurnitureItem],
    rules: Sequence[SupplyRule],
    furniture_rules: Sequence[FurnitureRule],
) -> dict[str, list[FurnitureItem]]:
    """Mã thiết bị → phần tử IFC của phòng đại diện thiết bị. Vừa có thiết bị ("Tivi 55") vừa có nội thất
    đại diện ("Kệ tivi") → dùng nhóm nhiều phần tử hơn, bằng nhau thì dùng nội thất (có vị trí tựa tường)."""
    kinds = classify(furniture, furniture_rules)
    codes = {
        d.element_id: match_supply_code((d.name, d.object_type, d.type_name), rules)
        for d in devices
    }
    result: dict[str, list[FurnitureItem]] = {}
    for code in sorted({r.device_code for r in rules}):
        wanted = {k for r in rules if r.device_code == code for k in r.ifc_kinds}
        by_kind = [
            f
            for f in furniture
            if f.element_id in kinds and kinds[f.element_id].furniture_kind in wanted
        ]
        seen = {f.element_id for f in by_kind}
        by_name = [d for d in devices if d.element_id not in seen and codes[d.element_id] == code]
        chosen = by_name if len(by_name) > len(by_kind) else by_kind
        if chosen:
            result[code] = sorted(chosen, key=lambda f: f.element_id)
    return result


def _xy(item: FurnitureItem) -> list[tuple[float, float]]:
    return [(p.x, p.y) for p in item.outline]


def _center(item: FurnitureItem) -> tuple[float, float]:
    points = _xy(item)
    return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)


def outer_face(wall: WallFace, inner: Point3, item: FurnitureItem) -> tuple[float, float] | None:
    """Máy nằm bên kia tường so với phòng (máy giặt ngoài hiên tựa tường nhà) → điểm đối xứng trên mặt
    tường phía máy; máy cùng phía với phòng → None."""
    length = wall_length(wall)
    ux, uy = (wall.end.x - wall.start.x) / length, (wall.end.y - wall.start.y) / length

    def side(x: float, y: float) -> float:
        return (x - wall.start.x) * -uy + (y - wall.start.y) * ux

    room_side = side(inner.x, inner.y)
    if side(*_center(item)) * room_side >= 0:
        return None
    return round(inner.x + 2 * room_side * uy, 3), round(inner.y - 2 * room_side * ux, 3)


def _beside(
    planner: WallPlanner, rule: SupplyRule, height: float, item: FurnitureItem, in_ifc: bool
) -> tuple[str, float] | str:
    """(tường, vị trí) cạnh/sau một phần tử, hoặc mã lý do."""
    reach = wall_reach(planner.params)
    side = against_wall(planner.geometry, _xy(item), rule.wall_side, reach) or against_wall(
        planner.geometry, _xy(item), "gan_nhat", reach
    )
    if side is None:
        if not in_ifc:
            return "khong_sat_tuong"
        near = nearest_wall_ref(planner.geometry, *_center(item))
        if near is None:
            return "khong_co_tuong"
        side = (near[0], near[1], near[1])
    label, a, b = side
    if rule.arrangement == "giua":
        anchors = [((a + b) / 2 + rule.offset_m, 0)]
    else:
        anchors = [(b + rule.offset_m, 1), (a - rule.offset_m, -1)]
    first = ""
    for anchor, direction in anchors:
        at, reason = planner.solve(
            label, anchor, direction, height, rule.skip_clearance, item.element_id
        )
        if at is not None:
            return label, at
        first = first or reason
    found = planner.solve_any(label, anchors[0][0], height, rule.skip_clearance, item.element_id)
    return first if found is None else found


def _along_walls(planner: WallPlanner, rule: SupplyRule, height: float) -> tuple[str, float] | str:
    """Vị trí hợp lệ gần giữa tường nhất, ưu tiên tường dài."""
    best: tuple[float, float, int, str, float] | None = None
    reasons: list[str] = []
    for index, (label, site) in enumerate(planner.sites(height).items()):
        s0, s1 = site.segment
        middle = (s0 + s1) / 2
        for k in range(int((s1 - s0) / SEARCH_STEP_M + EPS) + 1):
            at = round(s0 + k * SEARCH_STEP_M, 3)
            reason = planner.reason(label, at, height, rule.skip_clearance, fill=True)
            if reason is not None:
                reasons.append(reason)
                continue
            key = (round(abs(at - middle), 1), -round(s1 - s0, 2), index, label, at)
            if best is None or key < best:
                best = key
    if best is not None:
        return best[3], best[4]
    useful = [r for r in reasons if r != "khong_giap_phong"]
    return (useful or ["khong_co_tuong"])[0]


def _above_opening(
    planner: WallPlanner, rule: SupplyRule, index: int, above_m: float
) -> tuple[str, float, float] | str:
    """(tường, vị trí, cao độ) ở đầu mép trên của cửa rộng thứ ``index``."""
    geometry = planner.geometry
    found = sorted(
        (
            (-(b - a), opening.element_id, opening.bbox.max.z, label, a, b)
            for opening, label, (a, b) in opening_labels(geometry, planner.inputs.openings).values()
            if opening.kind == rule.opening_kind
        )
    )
    if index > len(found):
        return "khong_co_cua"
    _width, _id, opening_top, label, a, b = found[index - 1]
    height = round(opening_top - geometry.floor_z_m + above_m, 3)
    top = geometry.ceiling_z_m or geometry.slab_above_bottom_z_m
    if top is not None and geometry.floor_z_m + height + planner.inputs.outlet_half_height_m > top:
        return "tran_thap"
    for at in (a, b):
        if faces_room(geometry, planner.walls[label], at):
            return label, at, height
    return "khong_giap_phong"


def plan_room_supply(
    inputs: RoomOutletInputs,
    units: Sequence[SupplyUnit],
    *,
    rules: Sequence[SupplyRule],
    furniture_rules: Sequence[FurnitureRule],
    params: Mapping[str, float],
) -> SupplyPlan:
    """Điểm cấp điện của các thiết bị trong một phòng. ``params``: ``plan_parameters`` và
    ``BO_TRI_TREN_MEP_CUA_M``. Mỗi mốc chỉ dùng một lần cho mỗi loại thiết bị."""
    plan = SupplyPlan(space_id=inputs.space.space_id)
    kinds = classify(inputs.furniture, furniture_rules)
    planner = WallPlanner(inputs, None, params, kinds)
    floor = inputs.geometry.floor_z_m
    ordered = sorted(
        units,
        key=lambda u: (
            u.element is None,  # thiết bị có vị trí thật chọn chỗ trước
            u.device_code,
            u.element.element_id if u.element else "",
            u.index,
        ),
    )
    used: dict[str, set[str]] = {}
    for unit in ordered:
        if unit.element is not None:
            used.setdefault(unit.device_code, set()).add(unit.element.element_id)

    def anchor(unit: SupplyUnit, anchor_kinds: Sequence[str]) -> FurnitureItem | None:
        taken = used.setdefault(unit.device_code, set())
        for kind in anchor_kinds:
            for item in sorted(inputs.furniture, key=lambda f: f.element_id):
                rule = kinds.get(item.element_id)
                if rule is None or rule.furniture_kind != kind or len(item.outline) < 3:
                    continue
                if item.element_id not in taken:
                    taken.add(item.element_id)
                    return item
        return None

    for unit in ordered:
        own = sorted(
            (r for r in rules if r.device_code == unit.device_code), key=lambda r: r.rule_id
        )
        target = unit.element
        failed = None if inputs.geometry.walls else "khong_co_tuong"
        if failed is None and target is None and own and own[0].method == "canh_moc":
            target = anchor(unit, own[0].anchor_kinds)
            failed = "khong_co_moc" if target is None else None
        for rule in own:
            height = rule.height_m
            assumed: str | None = None
            spot: tuple[str, float] | str
            if failed is not None:
                spot = failed
            elif target is not None:
                if height is None:  # thiết bị gắn mép cửa có sẵn trong IFC: theo cao độ của nó
                    height = round(target.outline[0].z - floor, 3)
                spot = _beside(planner, rule, height, target, unit.element is not None)
            elif rule.method == "canh_cua":
                above = _above_opening(planner, rule, unit.index, params[ABOVE_OPENING])
                if isinstance(above, str):
                    spot = above
                else:
                    spot, height = (above[0], above[1]), above[2]
            elif rule.method == "do_tuong" and height is not None:
                spot = _along_walls(planner, rule, height)
            elif height is not None:
                # N4: tải khai báo trong bảng hỏi mà IFC không vẽ (tủ lạnh…) → đặt tạm giữa đoạn tường
                # trống dài nhất của phòng đã khai, kèm cảnh báo; không bỏ tải.
                spot = _along_walls(planner, rule, height)
                assumed = (
                    "IFC không có vị trí thiết bị; engine đặt tạm giữa đoạn tường trống dài nhất"
                )
            else:
                spot = "chi_ifc"
            element_id = target.element_id if target else None
            suffix = f":{unit.element.element_id}" if unit.element else f"-{unit.index}"
            if isinstance(spot, str) or height is None:
                reason = spot if isinstance(spot, str) else "bi_chan"
                plan.unplaced.append(
                    UnplacedSupply(
                        key=rule.rule_id + suffix,
                        rule_id=rule.rule_id,
                        device_code=unit.device_code,
                        requirement_id=unit.requirement_id,
                        element_id=element_id,
                        reason=reason,
                        message=reason_text(reason),
                    )
                )
                continue
            label, at = spot
            wall = planner.walls[label]
            point = wall_point(inputs.geometry, wall, min(at, wall_length(wall)), floor + height)
            planner.taken.append(TakenPoint(point.x, point.y, height, rule.connection == "o_cam"))
            plan.points.append(
                PlannedSupply(
                    key=rule.rule_id + suffix,
                    rule_id=rule.rule_id,
                    device_code=unit.device_code,
                    requirement_id=unit.requirement_id,
                    element_id=element_id,
                    in_ifc=unit.element is not None,
                    wall_ref=f"{label}@{round(at, ROUND_CM):.2f}",
                    x_m=point.x,
                    y_m=point.y,
                    height_m=round(height, 3),
                    assumed=assumed,
                )
            )
    return plan
