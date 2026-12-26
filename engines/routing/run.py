"""M22 — chạy stage ``routing`` bằng engine: chọn trục và giữ phần kỹ sư đã khóa (§12.4).

Hàm thuần, không I/O. ``RoutingDraftService.routing_run()`` (``tools/phase3/routing_drafts.py``) gọi
các hàm này rồi đi tuyến bằng ``route_feeders``/``route_circuits``.

- Trục: feeder nối hai tủ khác tầng đi qua ứng viên đứng đầu của ``list_riser_candidates`` (thứ tự
  đã xếp: số tầng có tủ không được phục vụ, điểm, ``riser_id``). Feeder cùng tầng hoặc từ điểm đấu
  nối nguồn không cần trục. Kỹ sư đã khóa ``riser_id`` của feeder thì giữ trục đó.
- Mạch nhánh có thiết bị ở tầng khác tầng đặt tủ (nhà một tủ) cũng cần trục: trục kỹ sư đã khóa cho
  mạch, rồi trục đặt tay, rồi trục các tuyến khác đã khóa, rồi ứng viên đứng đầu.
- Mạch nhánh: kỹ sư đã khóa ``stops``/``via_points`` thì đi lại đúng thứ tự/điểm đó. ``stops`` khóa
  không còn khớp thiết bị của mạch (phương án tủ đã đổi) thì engine tự xếp lại; kiểm tra khóa báo
  ``LOCK_CONFLICT`` cho kỹ sư.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence

from contracts.panels import Circuit, Feeder, Panel
from contracts.placement import PlacedDevice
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
    placed: RiserCandidate | None = None,
) -> dict[str | None, list[Feeder]]:
    """Nhóm feeder theo trục sẽ đi (``None`` = không qua trục), tất định.

    ``placed``: trục kỹ sư tự đặt (M24), thay ứng viên đứng đầu cho feeder chưa khóa trục (feeder mới,
    hoặc lượt trước không đi được nên không có route mang khóa).
    """
    storey_of = {p.panel_id: p.storey_id for p in panels}
    locked = {
        r.owner_id: r.riser_id
        for r in previous
        if r.owner_type == "feeder" and RISER_LOCK in r.meta.locked_fields
    }
    first = placed or (candidates[0] if candidates else None)
    best = first.riser_id if first else None
    groups: dict[str | None, list[Feeder]] = {}
    for feeder in sorted(feeders, key=lambda f: f.feeder_id):
        if feeder.feeder_id in locked:
            riser_id = locked[feeder.feeder_id]
        else:
            riser_id = best if crosses_storeys(feeder, storey_of) else None
        groups.setdefault(riser_id, []).append(feeder)
    return groups


def crossing_circuits(
    circuits: Sequence[Circuit], panels: Sequence[Panel], devices: Sequence[PlacedDevice]
) -> dict[str, set[str]]:
    """``circuit_id`` → các tầng có thiết bị, chỉ gồm mạch có thiết bị khác tầng với tủ của nó."""
    panel_storey = {p.panel_id: p.storey_id for p in panels}
    device_storey = {d.device_id: d.storey_id for d in devices}
    result: dict[str, set[str]] = {}
    for circuit in routable_circuits(circuits):
        home = panel_storey.get(circuit.panel_id)
        storeys = {device_storey[d] for d in circuit.device_ids if d in device_storey}
        if home is not None and storeys - {home}:
            result[circuit.circuit_id] = storeys
    return result


def assign_circuit_risers(
    crossing: Collection[str],
    candidates: Sequence[RiserCandidate],
    previous: Sequence[Route] = (),
    placed: RiserCandidate | None = None,
) -> dict[str, str]:
    """``circuit_id`` → trục phải đi, cho các mạch ``crossing``; không có trục nào thì bỏ trống."""
    locked = {
        (r.owner_type, r.owner_id): r.riser_id
        for r in previous
        if r.riser_id is not None and RISER_LOCK in r.meta.locked_fields
    }
    shared = Counter(locked.values())
    if placed is not None:
        default: str | None = placed.riser_id
    elif shared:  # mạch mới đi chung trục đã chốt cho các tuyến khác
        default = min(shared, key=lambda rid: (-shared[rid], rid))
    else:
        default = candidates[0].riser_id if candidates else None
    chosen = {c: locked.get(("circuit", c), default) for c in sorted(crossing)}
    return {c: rid for c, rid in chosen.items() if rid is not None}


def sticky_risers(
    previous: Sequence[Route], candidates: Sequence[RiserCandidate], placed: RiserCandidate | None
) -> tuple[list[Route], RiserCandidate | None]:
    """M36: tuyến phải đi lại vẫn dùng trục cũ của nó khi trục đó còn là ứng viên; tuyến mới đi trục
    đang được dùng nhiều nhất. Dời một tủ không tự đổi trục của cả nhà.

    Trả (tuyến cũ với ``riser_id`` coi như đã khóa, trục mặc định) cho ``assign_risers`` và
    ``assign_circuit_risers``."""
    usable = {c.riser_id: c for c in [*candidates, *([placed] if placed else [])]}
    used = Counter(r.riser_id for r in previous if r.riser_id in usable)
    default = placed
    if default is None and used:
        default = usable[min((r for r in used if r), key=lambda rid: (-used[rid], rid))]
    routes = []
    for route in previous:
        if route.riser_id in usable and RISER_LOCK not in route.meta.locked_fields:
            locks = [*route.meta.locked_fields, RISER_LOCK]
            route = route.model_copy(
                update={"meta": route.meta.model_copy(update={"locked_fields": locks})}
            )
        routes.append(route)
    return routes, default


def placed_riser(risers: Sequence[RiserCandidate]) -> RiserCandidate | None:
    """Trục kỹ sư tự đặt trong bản nháp trước (nhiều nhất một)."""
    return next((r for r in sorted(risers, key=lambda r: r.riser_id) if r.kind == "engineer"), None)


def routable_circuits(circuits: Sequence[Circuit]) -> list[Circuit]:
    """Mạch cần đi tuyến: không phải dự phòng và có thiết bị."""
    return sorted(
        (c for c in circuits if c.kind != "spare" and c.device_ids), key=lambda c: c.circuit_id
    )


def locked_orders(circuits: Sequence[Circuit], previous: Sequence[Route]) -> dict[str, FixedOrder]:
    """Thứ tự stops / điểm via kỹ sư đã khóa, theo ``circuit_id``."""
    devices = {c.circuit_id: sorted(c.device_ids) for c in circuits}
    fixed: dict[str, FixedOrder] = {}
    for route in previous:
        if route.owner_type != "circuit" or route.owner_id not in devices:
            continue
        locks = set(route.meta.locked_fields)
        stops = (
            list(route.stops)
            if "stops" in locks and sorted(route.stops) == devices[route.owner_id]
            else None
        )
        via = list(route.via_points) if "via_points" in locks else []
        if stops is not None or via:
            fixed[route.owner_id] = (stops, via)
    return fixed
