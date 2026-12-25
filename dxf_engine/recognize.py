"""Dựng ``BuildingDraft`` từ các mặt bằng đã đọc."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Protocol

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from contracts.building_draft import (
    XY,
    BuildingDraft,
    DraftBeam,
    DraftColumn,
    DraftFurniture,
    DraftIssue,
    DraftOpening,
    DraftRoom,
    DraftSlab,
    DraftStair,
    DraftStorey,
    DraftTread,
    DraftWall,
    Measure,
)
from dxf_engine import defaults
from dxf_engine.details import (
    beam_depths,
    flights,
    footprint,
    furniture_group,
    furniture_name,
)
from dxf_engine.openings import Found, door_table, from_arc, from_block
from dxf_engine.reading import Plan, Reading, read_plans
from dxf_engine.rooms import AREA_TOL, Region, assign_names, join_by_area, regions
from dxf_engine.walls import Strip, closed_slits, polygons, region, snapped, strips

_WIDTH_TOL_M = 0.02
_SHAFT_MAX_M2 = 1.0  # vùng nhỏ hơn mức này trùng lỗ sàn là hộp kỹ thuật, không phải thông tầng

_FURNITURE_KINDS: tuple[Literal["furniture", "sanitary"], ...] = ("furniture", "sanitary")


class _Warn(Protocol):
    def __call__(
        self, code: str, message: str, at: XY | None = None, *, error: bool = False
    ) -> None: ...


def recognize(
    files: Sequence[tuple[str, bytes]], layer_roles: Mapping[str, str] | None = None
) -> tuple[BuildingDraft, Reading]:
    reading = read_plans(files, layer_roles)
    issues = list(reading.issues)
    storeys = [_storey(reading, p, issues) for p in reading.plans]
    first = reading.plans[0]
    draft = BuildingDraft(
        axes={k: _r(v) for k, v in (first.axes_x | first.axes_y).items()},
        layers=reading.layers,
        storeys=storeys,
        issues=issues,
    )
    return draft, reading


def _storey(reading: Reading, plan: Plan, issues: list[DraftIssue]) -> DraftStorey:
    if plan.elevation is None or plan.height is None or plan.slab_thickness is None:
        raise ValueError("Mặt bằng chưa được chồng tầng")

    def warn(code: str, message: str, at: XY | None = None, *, error: bool = False) -> None:
        issues.append(
            DraftIssue(
                code=code, severity="error" if error else "warning",
                message=f"{plan.name}: {message}", storey_key=plan.key,
                at=None if at is None else _pt(at),
            )
        )  # fmt: skip

    walls = region(reading.lines(plan, "wall"))
    low = region(reading.lines(plan, "low_wall")).difference(walls)
    columns = [g for i in reading.lines(plan, "column") for g in _closed(i.points, i.closed)]
    openings = _openings(reading, plan, unary_union([walls, low, *columns]))
    gaps = unary_union([o.filling for o in openings if o.thickness])
    full = closed_slits(unary_union([walls, gaps.difference(unary_union(columns))]))
    solid = snapped(unary_union([full, low, *columns]))
    found = [] if solid.is_empty else regions(solid, reading.lines(plan, "room_boundary"))
    lost = assign_names(found, reading.texts(plan, "room_name"), reading.lines(plan, "note"))
    for r, before in join_by_area(found):
        p = r.polygon.representative_point()
        warn(
            "ROOM_JOINED",
            f"{r.names[0]} ghép thêm vùng sau vách ngăn ({before:.2f} → {r.polygon.area:.2f} m²)"
            f" theo diện tích ghi trên bản vẽ {r.noted_area:.2f} m².",
            (p.x, p.y),
        )
    voids = [g for i in reading.lines(plan, "void") for g in _closed(i.points, i.closed)]

    main, rest = strips(full)
    short, rest_low = strips(low)
    for part in (*polygons(rest), *polygons(rest_low)):
        p = part.representative_point()
        warn("WALL_NOT_STRAIGHT", "có phần tường cong hoặc xiên mặt không dựng được.", (p.x, p.y))
    enclosed = unary_union([solid, *(r.polygon for r in found)])
    height = Measure(value_m=plan.height.value_m, source=plan.height.source)
    low_height = Measure(value_m=defaults.LOW_WALL_HEIGHT_M, source="assumed")
    draft_walls = [
        DraftWall(
            wall_key=f"{plan.key}-w{n + 1}", start=_pt(s.start), end=_pt(s.end),
            thickness_m=_r(s.thickness), height=low_height if is_low else height, low=is_low,
            external=_external(s, enclosed),
        )
        for n, (s, is_low) in enumerate(
            sorted([*((s, False) for s in main), *((s, True) for s in short)],
                   key=lambda i: (i[1], _pt(i[0].start), _pt(i[0].end)))
        )
    ]  # fmt: skip
    if not walls.is_empty and not found and not plan.roof:
        warn("ROOMS_NOT_CLOSED", "tường không khép kín thành phòng nào.", error=True)
    for t in lost:
        warn("ROOM_NAME_OUTSIDE", f'chữ "{t.value}" không nằm trong vùng kín nào.', t.at)
    return DraftStorey(
        storey_key=plan.key, name=plan.name, roof=plan.roof, elevation=plan.elevation,
        height=plan.height, slab_thickness=plan.slab_thickness,
        walls=draft_walls,
        columns=[
            DraftColumn(column_key=f"{plan.key}-c{n + 1}", outline=_ring(g))
            for n, g in enumerate(sorted(columns, key=_order))
        ],
        openings=_draft_openings(plan, openings, draft_walls, warn),
        rooms=_draft_rooms(plan, found, voids, warn),
        slabs=_slabs(plan, reading, solid, voids),
        stairs=_stairs(plan, reading, warn),
        beams=_beams(plan, reading),
        furniture=_furniture(plan, reading),
    )  # fmt: skip


def _openings(reading: Reading, plan: Plan, walls: BaseGeometry) -> list[Found]:
    table = door_table(reading.texts(plan, "note"))
    kinds: tuple[Literal["door", "window"], ...] = ("door", "window")
    out = [from_block(b, k, walls, table) for k in kinds for b in reading.blocks(plan, k)]
    out += [from_arc(i, walls) for i in reading.lines(plan, "door") if i.center]
    return sorted(
        (o for o in out if o is not None),
        key=lambda o: (o.kind, round(o.at[0], 2), round(o.at[1], 2)),
    )


def _draft_openings(
    plan: Plan, found: list[Found], walls: list[DraftWall], warn: _Warn
) -> list[DraftOpening]:
    strips_ = [(w, Strip(w.start, w.end, w.thickness_m).polygon) for w in walls]
    out = []
    for n, o in enumerate(found):
        label = f"cửa {o.tag}" if o.tag else "cửa không mã"
        host = None
        if o.thickness:
            area = o.polygon.area
            # tường cao trước tường lửng, rồi tới phần chồng lớn nhất
            best = max(
                strips_,
                key=lambda i: (round(i[1].intersection(o.polygon).area / area, 2), not i[0].low),
            )
            if best[1].intersection(o.polygon).area >= 0.9 * area:
                host = best[0].wall_key
        if host is None:
            warn("OPENING_NOT_ON_WALL", f"{label} không nằm trên tường nào.", o.at)
        width = ((o.end[0] - o.start[0]) ** 2 + (o.end[1] - o.start[1]) ** 2) ** 0.5
        if abs(width - o.drawn_width) > _WIDTH_TOL_M:
            warn(
                "OPENING_WIDTH_CONFLICT",
                f"{label} ghi rộng {width * 1000:.0f} mm nhưng vẽ {o.drawn_width * 1000:.0f} mm.",
                o.at,
            )
        out.append(
            DraftOpening(
                opening_key=f"{plan.key}-o{n + 1}", kind=o.kind, tag=o.tag, wall_key=host,
                start=_pt(o.start), end=_pt(o.end), height=o.height, sill=o.sill, hinge=o.hinge,
            )
        )  # fmt: skip
    return out


def _draft_rooms(
    plan: Plan, found: list[Region], voids: list[Polygon], warn: _Warn
) -> list[DraftRoom]:
    out: list[DraftRoom] = []
    for r in found:
        p = r.polygon.representative_point()
        at = (p.x, p.y)
        if len(r.names) > 1:
            warn(
                "ROOM_MULTIPLE_NAMES",
                f"một vùng {r.polygon.area:.1f} m² mang nhiều tên ({', '.join(r.names)})."
                " Hãy vẽ nét ngăn trên layer A-RANH-PHONG.",
                at, error=True,
            )  # fmt: skip
        shape: BaseGeometry = r.polygon
        for v in voids:  # thông tầng trừ khỏi phòng; hộp kỹ thuật vốn là lỗ sàn thì giữ nguyên
            if r.polygon.area > _SHAFT_MAX_M2:
                shape = shape.difference(v)
        parts = [g for g in polygons(shape) if g.area >= 0.1]
        if not parts:
            continue
        shape = max(parts, key=lambda g: g.area)
        if not r.names and not plan.roof:
            warn("ROOM_UNNAMED", f"vùng kín {shape.area:.1f} m² chưa có tên phòng.", at)
        noted = r.noted_area
        if noted and len(r.names) == 1 and abs(shape.area - noted) > AREA_TOL * noted:
            warn(
                "ROOM_AREA_CONFLICT",
                f"{r.names[0]} ghi {noted:.2f} m² nhưng vùng kín rộng {shape.area:.2f} m².",
                at,
            )
        out.append(
            DraftRoom(
                room_key=f"{plan.key}-r{len(out) + 1}", name=r.names[0] if len(r.names) == 1 else "",
                outline=_ring(shape), holes=[_pts(i.coords) for i in shape.interiors],
                area_m2=round(shape.area, 4),
            )
        )  # fmt: skip
    return [] if plan.roof and not any(r.name for r in out) else out


def _slabs(
    plan: Plan, reading: Reading, solid: BaseGeometry, voids: list[Polygon]
) -> list[DraftSlab]:
    """Mép sàn: đường bao trên layer sàn chứa phần lớn tường; không có thì theo bao ngoài của tường."""
    if solid.is_empty:
        return []
    drawn = [g for i in reading.lines(plan, "slab") for g in _closed(i.points, i.closed)]
    around = [g for g in drawn if g.intersection(solid).area > 0.5 * solid.area]
    if around:
        outline: BaseGeometry = min(around, key=lambda g: g.area)
    else:
        outline = unary_union([Polygon(g.exterior) for g in polygons(solid)])
    for v in voids:
        outline = outline.difference(v)
    return [
        DraftSlab(
            slab_key=f"{plan.key}-s{n + 1}",
            outline=_ring(g),
            holes=[_pts(i.coords) for i in g.interiors],
        )
        for n, g in enumerate(sorted(polygons(outline), key=_order))
        if g.area > 0.1
    ]


def _stairs(plan: Plan, reading: Reading, warn: _Warn) -> list[DraftStair]:
    def treads(role: Literal["stair", "stair_hidden"]) -> list[Polygon]:
        return [g for i in reading.lines(plan, role) for g in _closed(i.points, i.closed)]

    height = plan.height.value_m if plan.height else defaults.STOREY_HEIGHT_M
    notes = reading.texts(plan, "note", "stair")
    found, unclear = flights(
        treads("stair"), treads("stair_hidden"), notes, reading.lines(plan, "note", "stair"), height
    )
    if unclear:
        warn("STAIR_DIRECTION_UNKNOWN", f"{unclear} thang không rõ chiều đi lên nên không dựng.")
    found.sort(key=lambda f: _order(f.treads[0][0]))
    return [
        DraftStair(
            stair_key=f"{plan.key}-t{n + 1}",
            rise_m=_r(f.rise),
            treads=[DraftTread(outline=_ring(g), top_m=_r(top)) for g, top in f.treads],
        )
        for n, f in enumerate(found)
    ]


def _beams(plan: Plan, reading: Reading) -> list[DraftBeam]:
    if plan.roof:  # không có sàn phía trên để đỡ
        return []
    shapes = [g for i in reading.lines(plan, "beam") for g in _closed(i.points, i.closed)]
    shapes.sort(key=_order)
    depths = beam_depths(shapes, reading.texts(plan, "beam"))
    return [
        DraftBeam(beam_key=f"{plan.key}-d{n + 1}", outline=_ring(g), depth=depth)
        for n, (g, depth) in enumerate(zip(shapes, depths, strict=True))
    ]


def _furniture(plan: Plan, reading: Reading) -> list[DraftFurniture]:
    found = [
        (shape, furniture_name(b), kind)
        for kind in _FURNITURE_KINDS
        for b in reading.blocks(plan, kind)
        if (shape := footprint(b)) is not None
    ]
    found.sort(key=lambda i: (_order(i[0]), i[1]))
    out = []
    for n, (shape, name, kind) in enumerate(found):
        group = furniture_group(name)
        height = Measure(value_m=defaults.FURNITURE_HEIGHT_M[group], source="assumed")
        out.append(
            DraftFurniture(
                furniture_key=f"{plan.key}-f{n + 1}", kind=kind, group=group, name=name,
                outline=_ring(shape), height=height,
            )
        )  # fmt: skip
    return out


def _external(strip: Strip, enclosed: BaseGeometry) -> bool:
    (ux, uy), off = strip.direction, strip.thickness / 2 + 0.05
    for sign in (1, -1):
        side = (-uy * sign * off, ux * sign * off)
        a = (strip.start[0] + side[0], strip.start[1] + side[1])
        b = (strip.end[0] + side[0], strip.end[1] + side[1])
        probe = Strip(a, b, 0.02).polygon
        if probe.difference(enclosed).area > 0.5 * probe.area:
            return True
    return False


def _closed(points: Sequence[XY], closed: bool) -> list[Polygon]:
    return polygons(Polygon(points).buffer(0)) if closed and len(points) >= 3 else []


def _order(g: Polygon) -> tuple[float, float]:
    return (round(g.bounds[0], 2), round(g.bounds[1], 2))


def _r(v: float) -> float:
    return round(v, 4)


def _pt(p: Sequence[float]) -> XY:
    return (_r(p[0]), _r(p[1]))


def _pts(coords: object) -> list[XY]:
    return [_pt(p) for p in list(coords)[:-1]]  # type: ignore[call-overload]


def _ring(g: Polygon) -> list[XY]:
    return _pts(g.exterior.coords)
