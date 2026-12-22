"""M22 — chạy stage ``routing`` bằng engine: chọn trục và giữ phần kỹ sư đã khóa (§12.4).

Hàm thuần, không I/O. ``RoutingDraftService.routing_run()`` (``tools/phase3/routing_drafts.py``) gọi
các hàm này rồi đi tuyến bằng ``route_feeders``/``route_circuits``.

- Trục: feeder nối hai tủ khác tầng đi qua ứng viên đứng đầu của ``list_riser_candidates`` (thứ tự
  đã xếp: số tầng có tủ không được phục vụ, điểm, ``riser_id``). Feeder cùng tầng hoặc từ điểm đấu
  nối nguồn không cần trục. Kỹ sư đã khóa ``riser_id`` của feeder thì giữ trục đó.
- Mạch nhánh: ``stops``/``via_points`` kỹ sư đã khóa, hoặc AI/kỹ sư đã chỉnh (``meta.origin``), thì
  đi lại đúng thứ tự/điểm đó (``kept_orders``). Thiết bị của mạch đổi (phương án tủ đã đổi) thì giữ thứ
  tự tương đối của thiết bị còn lại và cảnh báo ``LOCK_CONFLICT`` (warning); kiểm tra khóa vẫn báo
  ``LOCK_CONFLICT`` cho trường kỹ sư khóa bị đổi.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from contracts.common import ErrorCode, Issue, Severity
from contracts.panels import Circuit, Feeder, Panel
from contracts.routing import RiserCandidate, Route
from engines.routing.router import FixedOrder

RISER_LOCK = "riser_id"


def crosses_storeys(feeder: Feeder, storey_of: Mapping[str, str]) -> bool:
    if feeder.upstream_panel_id is None:
        return False  # từ điểm đấu nối nguồn: ngoài đồ thị, router báo NO_ROUTE (warning)
    return storey_of.get(feeder.upstream_panel_id) != storey_of.get(feeder.downstream_panel_id)


def assign_risers(
    feeders: Sequence[Feeder],
    panels: Sequence[Panel],
    candidates: Sequence[RiserCandidate],
    previous: Sequence[Route] = (),
) -> dict[str | None, list[Feeder]]:
    """Nhóm feeder theo trục sẽ đi (``None`` = không qua trục), tất định."""
    storey_of = {p.panel_id: p.storey_id for p in panels}
    locked = {
        r.owner_id: r.riser_id
        for r in previous
        if r.owner_type == "feeder" and RISER_LOCK in r.meta.locked_fields
    }
    best = candidates[0].riser_id if candidates else None
    groups: dict[str | None, list[Feeder]] = {}
    for feeder in sorted(feeders, key=lambda f: f.feeder_id):
        if feeder.feeder_id in locked:
            riser_id = locked[feeder.feeder_id]
        else:
            riser_id = best if crosses_storeys(feeder, storey_of) else None
        groups.setdefault(riser_id, []).append(feeder)
    return groups


def routable_circuits(circuits: Sequence[Circuit]) -> list[Circuit]:
    """Mạch cần đi tuyến: không phải dự phòng và có thiết bị."""
    return sorted(
        (c for c in circuits if c.kind != "spare" and c.device_ids), key=lambda c: c.circuit_id
    )


MANUAL_ORIGINS = ("agent", "engineer")


@dataclass
class KeptOrders:
    """Phần chỉnh tay (thứ tự stops, điểm via) mang sang lần đi tuyến mới (N2)."""

    fixed: dict[str, FixedOrder] = field(default_factory=dict)
    relative: set[str] = field(default_factory=set)  # mạch: stops chỉ là thứ tự tương đối
    carried: dict[str, Route] = field(default_factory=dict)  # circuit_id mới ← route cũ khác id
    issues: list[Issue] = field(default_factory=list)


def _manual(route: Route) -> tuple[bool, bool]:
    """(giữ stops, giữ via): trường kỹ sư khóa, hoặc route do AI/kỹ sư chỉnh (đã có trong bản nháp
    kỹ sư xem/duyệt) — lần chạy lại engine không được âm thầm xếp lại."""
    locks = set(route.meta.locked_fields)
    manual = route.meta.origin in MANUAL_ORIGINS
    return "stops" in locks or manual, "via_points" in locks or (manual and bool(route.via_points))


def _warn(route: Route, message: str, **data: Any) -> Issue:
    return Issue(
        code=ErrorCode.LOCK_CONFLICT.value,
        severity=Severity.WARNING,
        message=message,
        entity_type="route",
        entity_id=route.route_id,
        data={"circuit_id": route.owner_id, **data},
    )


def kept_orders(circuits: Sequence[Circuit], previous: Sequence[Route]) -> KeptOrders:
    """Thứ tự stops / điểm via đã chỉnh tay (khóa của kỹ sư hoặc sửa của AI), theo ``circuit_id``.

    - Mạch còn đúng các thiết bị cũ: giữ nguyên thứ tự.
    - Mạch thêm/bớt thiết bị: giữ thứ tự tương đối của các thiết bị còn lại (engine chèn thiết bị
      mới), kèm cảnh báo để kỹ sư xem lại.
    - Mạch đổi id nhưng cùng bộ thiết bị: mang chỉnh tay sang mạch mới.
    - Không áp dụng được (mạch mất, còn < 2 thiết bị cũ): cảnh báo, không bỏ âm thầm.
    """
    devices = {c.circuit_id: set(c.device_ids) for c in circuits}
    by_set = {frozenset(v): k for k, v in devices.items()}
    out = KeptOrders()
    manual_routes = [r for r in previous if r.owner_type == "circuit" and any(_manual(r))]
    taken = {r.owner_id for r in manual_routes if r.owner_id in devices}
    for route in sorted(manual_routes, key=lambda r: r.route_id):
        keep_stops, keep_via = _manual(route)
        target = route.owner_id
        if target not in devices:
            match = by_set.get(frozenset(route.stops))
            if match is None or match in taken:
                out.issues.append(
                    _warn(
                        route,
                        f"Chỉnh tay thứ tự đi dây của mạch {route.owner_id} không còn áp dụng: "
                        "mạch không còn trong phương án tủ. Kỹ sư xem lại tuyến mạch mới.",
                        stops=list(route.stops),
                    )
                )
                continue
            taken.add(match)
            target = match
            out.carried[target] = route
        current = devices[target]
        stops: list[str] | None = None
        if keep_stops:
            if set(route.stops) == current:
                stops = list(route.stops)
            else:
                kept = [d for d in route.stops if d in current]
                added = sorted(current - set(route.stops))
                removed = sorted(set(route.stops) - current)
                if len(kept) >= 2:
                    stops = kept
                    out.relative.add(target)
                    text = "giữ thứ tự đã chỉnh cho các thiết bị còn lại"
                else:
                    text = "không còn đủ thiết bị cũ để giữ thứ tự đã chỉnh"
                out.issues.append(
                    _warn(
                        route,
                        f"Mạch {target} đổi thiết bị sau khi chỉnh tay thứ tự đi dây "
                        f"(thêm {added or 'không'}, bớt {removed or 'không'}): {text}. "
                        "Kỹ sư xem lại thứ tự.",
                        added=list(added),
                        removed=list(removed),
                    )
                )
        via = list(route.via_points) if keep_via else []
        if stops is not None or via:
            out.fixed[target] = (stops, via)
    return out


def locked_orders(circuits: Sequence[Circuit], previous: Sequence[Route]) -> dict[str, FixedOrder]:
    """Thứ tự stops / điểm via mang sang lần chạy mới (xem ``kept_orders``)."""
    return kept_orders(circuits, previous).fixed
