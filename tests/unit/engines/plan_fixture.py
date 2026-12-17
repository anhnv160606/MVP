"""Nhà giả lập 3 tầng cho test M20: mỗi tầng một phòng 10 × 3 m. Giá trị playbook chỉ dùng trong test."""

from __future__ import annotations

from dataclasses import replace

from contracts.common import BBox3, EntityMeta, Point3
from contracts.panels import Panel, PanelDesignContext, PanelPlanPayload
from contracts.playbook import CatalogItem
from contracts.project import Space, SpaceGeometry, WallFace
from engines.location.panel_location import StoreyGeometry
from engines.panels.main_panel import check_main_panel
from engines.panels.plan import main_only_plan
from tests.unit.engines.panel_context import (
    T1,
    T2,
    T3,
    context,
    device,
    envelope,
    panel,
    param,
    rule,
)

FLOOR = {T1: 0.0, T2: 3.6, T3: 7.2}
ROOM = {s: s[0] + "R" * 21 for s in FLOOR}
SOUTH = {s: s[0] + "A" * 21 for s in FLOOR}
NORTH = {s: s[0] + "B" * 21 for s in FLOOR}
THRESHOLDS = {
    "TU_DON_SO_TANG_TOI_DA": 2,
    "TU_DON_SO_MACH_TOI_DA": 18,
    "TU_TANG_SO_MACH_TOI_THIEU": 4,
}
PARAMS = {
    **THRESHOLDS,
    "SO_MACH_DU_PHONG_MOI_TU": 1,
    "SO_MACH_TOI_DA_MOI_RCCB": 6,
    "HE_SO_DONG_THOI_TU_TONG": 0.8,
    "HE_SO_DONG_THOI_TU_TANG": 0.9,
    "LECH_PHA_MAX_PCT": 15,
    "DU_PHONG_MO_DUN_PCT": 20,
    "CAO_DO_DAY_TU_M": 1.5,
    "BUOC_QUET_VI_TRI_TU_M": 0.1,
    "LOP_TRAT_TOI_THIEU_M": 0.03,
}


def house(
    counts: dict[str, int], *, phases: int = 1, drop: tuple[str, ...] = (), extra=(), **updates
) -> PanelDesignContext:
    """``counts``: tầng → số mạch. Mỗi ổ cắm 2000 W chiếm trọn một mạch (giới hạn 2000 W)."""
    devices, n = [], 1
    for storey, count in counts.items():
        for i in range(count):
            d = device(n, storey, 0.5 + 0.4 * i, 1.0, p_w=2000.0)
            devices.append(d.model_copy(update={"space_id": ROOM[storey]}))
            n += 1
    base = context(
        devices=[*devices, *extra],
        rules=[rule("Ổ cắm", 0.5), rule("Chiếu sáng", 1.0)],
        envelopes=[
            envelope(role, phases, mounting)
            for role in ("main", "storey", "sub")
            for mounting in ("recessed", "surface")
        ],
        phases=phases,
    )
    params = [param(code, value) for code, value in PARAMS.items() if code not in drop]
    return base.model_copy(update={"parameters": params, **updates})


def wall(wid: str, y: float, z: float, thickness: float) -> WallFace:
    return WallFace(
        wall_id=wid,
        start=Point3(x=0, y=y, z=z),
        end=Point3(x=10, y=y, z=z),
        thickness_m=thickness,
        height_m=3.0,
        is_external=None,
        openings=[],
    )


def geometry_of(storey: str, thickness: float = 0.25) -> StoreyGeometry:
    """Tường nam (mặt y = 0) và tường bắc (mặt y = 3), không cửa, không hộp kỹ thuật."""
    z = FLOOR[storey]
    outline = [Point3(x=x, y=y, z=z) for x, y in ((0, 0), (10, 0), (10, 3), (0, 3))]
    space = Space(
        space_id=ROOM[storey],
        storey_id=storey,
        name="Phòng",
        long_name=None,
        space_type="phong_khach",
        area_m2=30.0,
        bbox=BBox3(min=outline[0], max=Point3(x=10, y=3, z=z + 3)),
    )
    shape = SpaceGeometry(
        space_id=ROOM[storey],
        footprint=outline,
        floor_z_m=z,
        ceiling_z_m=None,
        slab_above_bottom_z_m=None,
        walls=[
            wall(SOUTH[storey], -thickness / 2, z, thickness),
            wall(NORTH[storey], 3 + thickness / 2, z, thickness),
        ],
    )
    return StoreyGeometry(
        spaces=[space], geometries={space.space_id: shape}, openings={}, devices=[]
    )


def with_riser(storey: str, x: float, y: float) -> StoreyGeometry:
    return replace(geometry_of(storey), riser_points_m=[Point3(x=x, y=y, z=FLOOR[storey])])


def main_draft(
    ctx: PanelDesignContext, storey: str = T1, x: float = 5.0, y: float = 0.1
) -> PanelPlanPayload:
    """Bản nháp chỉ có tủ tổng kỹ sư đã đặt (khóa vị trí)."""
    check = check_main_panel(ctx, storey, x, y, "recessed", geometry_of(storey))
    main: Panel = panel("main", phases=ctx.supply.phases, storey=storey)
    return main_only_plan(
        ctx,
        main.model_copy(
            update={
                "envelope_m": check.envelope_m,
                "location": check.location,
                "meta": EntityMeta(
                    origin="engineer",
                    locked_fields=["location", "storey_id"],
                    inputs_fingerprint="b" * 64,
                    updated_in_version=1,
                ),
            }
        ),
    )


def cabinet(modules: int, role: str, mounting: str, width_mm: float, phases: int = 1):
    return item(
        f"TU-{role}-{mounting}-{modules}",
        "cabinet",
        roles=[role],
        phases=phases,
        modules=modules,
        mounting=mounting,
        width_mm=width_mm,
        height_mm=400,
        depth_mm=90,
    )


def item(catalog_id: str, category: str, **specs) -> CatalogItem:
    return CatalogItem(
        catalog_id=catalog_id,
        category=category,
        manufacturer="TEST",
        display_name=catalog_id,
        product_code=catalog_id,
        specs=specs,
        verification_status="Cần xác minh",
    )


def breakers() -> list[CatalogItem]:
    """1P và 3P; mỗi cực một mô đun."""
    return [
        item(f"{kind}-{poles}", "protective_device", kind=kind, poles=poles, modules=poles)
        for kind in ("mcb", "rcbo", "rccb")
        for poles in (1, 2, 3, 4)
    ]
