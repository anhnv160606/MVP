"""Kiểm chỗ của ổ cắm đang có trong bản nháp theo đúng quy tắc engine dùng khi tự đặt, và tìm chỗ hợp lệ gần
nhất cho ổ bị vướng (docs/agent-flow.md §6.14). Thuần, tất định."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from contracts.playbook import FurnitureRule
from engines.devices.furniture import classify
from engines.devices.outlet_plan import (
    EPS,
    MAX_SHIFT,
    SEARCH_STEP_M,
    RoomOutletInputs,
    TakenPoint,
    WallPlanner,
    _param_on,
)
from engines.devices.slots import wall_length, wall_point
from engines.devices.supply_plan import reason_text

# Chỉ các lý do làm ổ khó dùng hoặc không an toàn. Quá sát góc không tính là vấn đề cần dời.
REASONS = frozenset({"cua_di", "canh_cua", "cua_so", "sau_noi_that", "vung_tam", "trung_o_khac"})
NEAR_PREFIX = "gan_"  # gan_<loại nội thất>: quá gần chậu rửa, bếp


@dataclass(frozen=True)
class PlacedOutlet:
    device_id: str
    name: str
    x_m: float
    y_m: float
    height_m: float  # so với sàn phòng
    furniture_id: str | None = None  # nội thất mà ổ này phục vụ: được nằm sau nó
    skip_clearance: bool = False


@dataclass(frozen=True)
class OutletProblem:
    device_id: str
    name: str
    reason: str
    move_to: tuple[float, float] | None  # None: không có chỗ hợp lệ


def _text(reason: str | None) -> str | None:
    if reason is None or not (reason in REASONS or reason.startswith(NEAR_PREFIX)):
        return None
    return reason_text(reason)


def check_outlets(
    inputs: RoomOutletInputs,
    outlets: Sequence[PlacedOutlet],
    others: Sequence[TakenPoint],
    *,
    furniture_rules: Sequence[FurnitureRule],
    params: Mapping[str, float],
) -> tuple[list[OutletProblem], list[str]]:
    """(ổ bị vướng, id các ổ không nằm trên tường nên không kiểm được). ``others``: điểm điện khác trên tường."""
    kinds = classify(inputs.furniture, furniture_rules)
    problems: list[OutletProblem] = []
    unchecked: list[str] = []
    spots = {o.device_id: TakenPoint(o.x_m, o.y_m, o.height_m, True) for o in outlets}
    for outlet in sorted(outlets, key=lambda o: (o.name, o.device_id)):
        # chỗ mới của ổ vừa xét tính là đã có người dùng, để hai ổ không dời về một chỗ
        taken = [*others, *(p for key, p in spots.items() if key != outlet.device_id)]
        planner = WallPlanner(replace(inputs, taken=taken), None, params, kinds)
        here = _on_wall(planner, outlet)
        if here is None:
            unchecked.append(outlet.device_id)
            continue
        text = _text(_reason(planner, outlet, *here))
        if text is None:
            continue
        # ổ phục vụ một món nội thất thì phải ở gần nó; ổ chung thì lấy chỗ gần nhất trong phòng
        limit = math.inf if outlet.furniture_id is None else params[MAX_SHIFT]
        spot = _nearest(planner, outlet, limit)
        problems.append(OutletProblem(outlet.device_id, outlet.name, text, spot))
        if spot is not None:
            spots[outlet.device_id] = TakenPoint(*spot, outlet.height_m, True)
    return problems, unchecked


def _reason(planner: WallPlanner, outlet: PlacedOutlet, label: str, at: float) -> str | None:
    own = outlet.furniture_id
    return planner.reason(label, at, outlet.height_m, outlet.skip_clearance, own, fill=own is None)


def _on_wall(planner: WallPlanner, outlet: PlacedOutlet) -> tuple[str, float] | None:
    best: tuple[float, str, float] | None = None
    for label, wall in planner.walls.items():
        length = wall_length(wall)
        if length < EPS:
            continue
        at, offset = _param_on(wall, outlet.x_m, outlet.y_m)
        if not -EPS <= at <= length + EPS or offset > wall.thickness_m:
            continue
        # tường IFC có thể chồng nhau: ưu tiên tường mà điểm này thật sự giáp phòng
        reason = _reason(planner, outlet, label, at)
        key = offset + (length if reason == "khong_giap_phong" else 0.0)
        if best is None or key < best[0]:
            best = (key, label, at)
    return None if best is None else best[1:]


def _nearest(
    planner: WallPlanner, outlet: PlacedOutlet, limit: float
) -> tuple[float, float] | None:
    """Chỗ hợp lệ gần nhất trên mọi tường của phòng, không xa quá ``limit``."""
    best: tuple[float, float, float] | None = None
    for label, site in planner.sites(outlet.height_m).items():
        s0, s1 = site.segment
        for k in range(int((s1 - s0) / SEARCH_STEP_M) + 1):
            at = round(s0 + k * SEARCH_STEP_M, 3)
            point = wall_point(planner.geometry, site.wall, at, 0.0)
            away = math.hypot(point.x - outlet.x_m, point.y - outlet.y_m)
            if away > limit + EPS or (best is not None and away >= best[0]):
                continue
            if _reason(planner, outlet, label, at) is None:
                best = (away, point.x, point.y)
    return None if best is None else (round(best[1], 3), round(best[2], 3))
