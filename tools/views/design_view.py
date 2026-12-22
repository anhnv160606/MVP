"""Dựng ``DesignView`` (M09): mặt bằng một tầng + SLD + lỗi từ draft mới nhất, chỉ đọc.

Hàm thuần: nhận payload draft, phòng, tầng đã đọc sẵn; không gọi Supabase hay IFC. Phía gọi
(``HostTools.design_view``) lo đọc dữ liệu.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from contracts.project import Space, Storey
from contracts.views import (
    DesignView,
    ViewIssue,
    ViewItem,
    ViewRoom,
    ViewRoute,
    ViewStage,
    ViewStorey,
)

MAX_VIEW_ISSUES = 50
MAX_SLD_BYTES = 400_000  # SVG lớn hơn thì không nhúng, chỉ đưa link Workbench
STAGES: tuple[ViewStage, ...] = ("devices", "panels", "routing", "sizing")
SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def view_storeys(storeys: Iterable[Storey]) -> list[ViewStorey]:
    return [
        ViewStorey(storey_id=s.storey_id, name=s.name, elevation_m=round(s.elevation_m, 3))
        for s in sorted(storeys, key=lambda s: s.elevation_m)
    ]


def view_rooms(
    spaces: Iterable[Space], footprint: Callable[[str], Sequence[tuple[float, float]] | None]
) -> list[ViewRoom]:
    rooms = []
    for space in spaces:
        outline = None
        try:
            outline = footprint(space.space_id)
        except Exception:  # hình phòng hỏng: dùng hộp bao, không làm hỏng cả khung xem
            outline = None
        if not outline:
            lo, hi = space.bbox.min, space.bbox.max
            outline = [(lo.x, lo.y), (hi.x, lo.y), (hi.x, hi.y), (lo.x, hi.y)]
        rooms.append(
            ViewRoom(
                space_id=space.space_id,
                name=space.long_name or space.name,
                outline_m=[(round(x, 3), round(y, 3)) for x, y in outline],
            )
        )
    return rooms


def _locked(entity: Mapping[str, Any]) -> bool:
    return bool(((entity.get("meta") or {}).get("locked_fields")) or [])


def device_items(
    payload: Mapping[str, Any], storey_id: str, circuit_of: Mapping[str, str]
) -> list[ViewItem]:
    items = []
    for device in payload.get("devices") or []:
        pos = device.get("position_m") or {}
        if device.get("storey_id") != storey_id or "x" not in pos:
            continue
        items.append(
            ViewItem(
                kind="device",
                entity_id=str(device["device_id"]),
                type=str(device.get("device_type") or "device"),
                name=str(device.get("name") or ""),
                x_m=round(float(pos["x"]), 3),
                y_m=round(float(pos["y"]), 3),
                circuit_id=circuit_of.get(str(device["device_id"])),
                locked=_locked(device),
            )
        )
    return items


def panel_items(payload: Mapping[str, Any], storey_id: str) -> list[ViewItem]:
    items = []
    for panel in payload.get("panels") or []:
        location = panel.get("location") or {}
        pos = location.get("position_m") or {}
        if panel.get("storey_id") != storey_id or "x" not in pos:
            continue
        items.append(
            ViewItem(
                kind="panel",
                entity_id=str(panel["panel_id"]),
                type=str(panel.get("role") or "panel"),
                name=str(panel.get("name") or ""),
                x_m=round(float(pos["x"]), 3),
                y_m=round(float(pos["y"]), 3),
                locked=_locked(panel),
            )
        )
    return items


def circuit_index(panels_payload: Mapping[str, Any] | None) -> dict[str, str]:
    """device_id → circuit_id từ phương án tủ."""
    index: dict[str, str] = {}
    for circuit in (panels_payload or {}).get("circuits") or []:
        for device_id in circuit.get("device_ids") or []:
            index[str(device_id)] = str(circuit["circuit_id"])
    return index


def route_lines(payload: Mapping[str, Any], storey_id: str) -> list[ViewRoute]:
    """Đường gấp khúc XY của từng tuyến trên tầng; đoạn đứng (chỉ đổi Z) bị bỏ."""
    routes = []
    for route in payload.get("routes") or []:
        points: list[tuple[float, float]] = []
        for segment in route.get("segments") or []:
            if segment.get("storey_id") != storey_id:
                continue
            a, b = segment["start"], segment["end"]
            pa, pb = (round(a["x"], 3), round(a["y"], 3)), (round(b["x"], 3), round(b["y"], 3))
            if pa == pb:
                continue
            if not points or points[-1] != pa:
                if points:  # tuyến bị ngắt trên tầng: tách thành đoạn riêng
                    routes.append(_route(route, points))
                points = [pa]
            points.append(pb)
        if len(points) > 1:
            routes.append(_route(route, points))
    return routes


def _route(route: Mapping[str, Any], points: list[tuple[float, float]]) -> ViewRoute:
    return ViewRoute(
        route_id=str(route["route_id"]),
        owner_type=route.get("owner_type", "circuit"),
        owner_id=str(route.get("owner_id") or ""),
        points_m=list(points),
    )


def view_issues(validation: Mapping[str, Any] | None) -> tuple[list[ViewIssue], int]:
    issues = list((validation or {}).get("issues") or [])
    issues.sort(key=lambda i: SEVERITY_ORDER.get(str(i.get("severity")), 3))
    return [
        ViewIssue(
            code=str(i.get("code") or ""),
            severity=str(i.get("severity") or ""),
            message=str(i.get("message") or "")[:300],
            entity_id=i.get("entity_id"),
        )
        for i in issues[:MAX_VIEW_ISSUES]
    ], len(issues)


def summary_text(view: DesignView, storey_name: str | None) -> str:
    counts: dict[str, int] = {}
    for item in view.items:
        counts[item.type] = counts.get(item.type, 0) + 1
    errors = sum(1 for i in view.issues if i.severity == "error")
    lines = [
        f"{view.project_name}: stage {view.stage} ({view.stage_status}"
        + (f", bản nháp v{view.version}" if view.version else "")
        + ")",
        f"Tầng {storey_name or '?'}: {len(view.rooms)} phòng, "
        + (", ".join(f"{n} {t}" for t, n in sorted(counts.items())) or "chưa có ký hiệu")
        + (f", {len(view.routes)} đoạn tuyến" if view.routes else ""),
        f"Lỗi/cảnh báo: {view.issue_count} (lỗi {errors} trong {len(view.issues)} đầu)",
        f"Xem đầy đủ, sửa và duyệt ở Workbench: {view.review_url}",
    ]
    return "\n".join(lines)


def build_design_view(
    *,
    project_id: str,
    project_name: str,
    stage: ViewStage,
    stage_status: str,
    review_url: str,
    storeys: Iterable[Storey],
    storey_id: str | None,
    rooms: list[ViewRoom],
    drafts: Mapping[str, Mapping[str, Any] | None],
    sld_svg: str | None = None,
) -> DesignView:
    """``drafts``: hàng ``design_revisions`` mới nhất theo stage (có ``payload``, ``validation``,
    ``version``). Mặt bằng gồm thiết bị (devices), tủ (panels) và tuyến (routing) đã có tới ``stage``."""
    order = STAGES.index(stage)
    current = drafts.get(stage) or {}
    devices = (drafts.get("devices") or {}).get("payload") or {}
    panels = (drafts.get("panels") or {}).get("payload") if order >= 1 else None
    routing = (drafts.get("routing") or {}).get("payload") if order >= 2 else None
    items: list[ViewItem] = []
    routes: list[ViewRoute] = []
    if storey_id is not None:
        items = device_items(devices, storey_id, circuit_index(panels))
        if panels:
            items += panel_items(panels, storey_id)
        if routing:
            routes = route_lines(routing, storey_id)
    issues, total = view_issues(current.get("validation"))
    if sld_svg is not None and len(sld_svg.encode()) > MAX_SLD_BYTES:
        sld_svg = None
    view = DesignView(
        project_id=project_id,
        project_name=project_name,
        stage=stage,
        stage_status=stage_status,
        version=current.get("version"),
        review_url=review_url,
        storeys=view_storeys(storeys),
        storey_id=storey_id,
        rooms=rooms,
        items=items,
        routes=routes,
        issues=issues,
        issue_count=total,
        sld_svg=sld_svg,
        summary="",
    )
    names = {s.storey_id: s.name for s in view.storeys}
    return view.model_copy(update={"summary": summary_text(view, names.get(storey_id or ""))})
