"""Ước tính cỡ tủ theo số mạch thật và đặt tủ tầng (§11.1 bước 11, M20). Engine thuần.

Tủ đã có vị trí (tủ tổng, tủ kỹ sư đặt) không bao giờ bị dời; ``validate_panel_plan`` báo lỗi kèm số cm còn
thiếu khi cỡ mới không vừa. Tủ chưa có vị trí: sát mặt ngoài hộp kỹ thuật, không được thì gần hộp, không có thì thẳng trục với tủ tổng.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from contracts.common import Dimensions, ErrorCode, Point3, Severity
from contracts.panels import (
    Circuit,
    Feeder,
    Panel,
    PanelDesignContext,
    PanelEngineNote,
    PanelLocation,
    RcdGroup,
    SuggestLocationInput,
)
from contracts.playbook import CatalogItem
from engines.circuits.common import num_parameter
from engines.location.panel_location import StoreyGeometry, reason_text, suggest_location
from engines.sizing.common import as_float, as_list
from engines.sizing.protection import poles_for
from engines.topology.suggest import envelope_for

GeometryOf = Callable[[str], StoreyGeometry | None]
MODULE_SPARE = "DU_PHONG_MO_DUN_PCT"


@dataclass(frozen=True)
class CabinetEstimate:
    size: Dimensions
    modules_required: int
    modules: int


def _device_modules(catalog: Sequence[CatalogItem], kind: str, phase_count: int) -> float | None:
    """Số mô đun nhỏ nhất của loại thiết bị trong catalog, đúng số cực."""
    values = [
        modules
        for item in catalog
        if item.category == "protective_device"
        and item.specs.get("kind") == kind
        and int(as_float(item.specs.get("poles")) or 0) in poles_for(phase_count)
        and (modules := as_float(item.specs.get("modules"))) is not None
    ]
    return min(values, default=None)


def modules_needed(
    catalog: Sequence[CatalogItem],
    spare_pct: float,
    panel: Panel,
    circuits: Sequence[Circuit],
    groups: Sequence[RcdGroup],
    feeders: Sequence[Feeder],
) -> int | None:
    """CB tổng + CB mỗi mạch (kể cả dự phòng) và mỗi feeder ra + RCCB chung, cộng dự phòng mô đun."""
    rcbo = {i for g in groups if g.implementation == "per_circuit_rcbo" for i in g.circuit_ids}
    own = {c.circuit_id: c for c in circuits if c.panel_id == panel.panel_id}
    parts = [_device_modules(catalog, "mcb", len(panel.phases))]
    for circuit in own.values():
        kind = "rcbo" if circuit.circuit_id in rcbo else "mcb"
        parts.append(_device_modules(catalog, kind, len(circuit.phases)))
    for feeder in feeders:
        if feeder.upstream_panel_id == panel.panel_id:
            parts.append(_device_modules(catalog, "mcb", len(feeder.phases)))
    for group in groups:
        if group.panel_id == panel.panel_id and group.implementation == "shared_rccb":
            phases = {p for i in group.circuit_ids if i in own for p in own[i].phases}
            parts.append(_device_modules(catalog, "rccb", len(phases)))
    known = [p for p in parts if p is not None]
    if len(known) != len(parts):
        return None
    return math.ceil(sum(known) * (1 + spare_pct / 100) - 1e-9)


def estimate_cabinet(
    catalog: Sequence[CatalogItem], panel: Panel, mounting: str, required: int
) -> CabinetEstimate | None:
    """Tủ nhỏ nhất đủ mô đun, đúng vai trò, số pha, kiểu lắp; không đủ thì lấy tủ lớn nhất."""
    found = []
    for item in catalog:
        specs = item.specs
        if item.category != "cabinet" or panel.role not in as_list(specs.get("roles")):
            continue
        modules, phases = as_float(specs.get("modules")), as_float(specs.get("phases"))
        w, h, d = (as_float(specs.get(k)) for k in ("width_mm", "height_mm", "depth_mm"))
        if modules is None or phases != (1 if len(panel.phases) <= 1 else 3):
            continue
        if specs.get("mounting") != mounting or not w or not h or not d:
            continue
        size = Dimensions(width_m=w / 1000, height_m=h / 1000, depth_m=d / 1000)
        found.append((modules, w * h * d, item.catalog_id, size))
    if not found:
        return None
    enough = [f for f in found if f[0] >= required]
    best = min(enough, key=lambda f: f[:3]) if enough else max(found, key=lambda f: f[:3])
    return CabinetEstimate(best[3], required, int(best[0]))


def locate_panels(
    context: PanelDesignContext,
    panels: Sequence[Panel],
    circuits: Sequence[Circuit],
    groups: Sequence[RcdGroup],
    feeders: Sequence[Feeder],
    catalog: Sequence[CatalogItem],
    geometry_of: GeometryOf,
) -> tuple[list[Panel], list[PanelEngineNote]]:
    notes: list[PanelEngineNote] = []
    level = {
        s.storey_id: i
        for i, s in enumerate(sorted(context.storeys, key=lambda s: (s.elevation_m, s.storey_id)))
    }
    names = {s.storey_id: s.name for s in context.storeys}
    main = next(p for p in panels if p.role == "main")
    assert main.location is not None
    axis = main.location.position_m
    spare_pct = num_parameter(context.parameters, MODULE_SPARE)

    def note(code: ErrorCode, severity: Severity, panel: Panel, message: str) -> None:
        notes.append(
            PanelEngineNote(
                code=code,
                severity=severity,
                entity_type="panel",
                entity_id=panel.panel_id,
                message=message,
            )
        )

    def size_of(panel: Panel, mounting: str) -> tuple[Dimensions, CabinetEstimate | None]:
        fallback = envelope_for(
            context.panel_envelopes, panel.role, context.supply.phases, mounting
        )
        provisional = fallback.dimensions_m if fallback else panel.envelope_m
        if "envelope_m" in panel.meta.locked_fields:
            return panel.envelope_m, None
        if spare_pct is None:
            return provisional, None
        required = modules_needed(catalog, spare_pct, panel, circuits, groups, feeders)
        if required is None:
            return provisional, None
        estimate = estimate_cabinet(catalog, panel, mounting, required)
        return (estimate.size, estimate) if estimate else (provisional, None)

    def report(panel: Panel, estimate: CabinetEstimate | None) -> None:
        if estimate is None:
            if "envelope_m" not in panel.meta.locked_fields:
                note(
                    ErrorCode.PLAYBOOK_MISSING_DATA,
                    Severity.WARNING,
                    panel,
                    f"Không ước tính được cỡ tủ {panel.name} theo số mạch; dùng cỡ tủ dự kiến",
                )
        elif estimate.modules < estimate.modules_required:
            note(
                ErrorCode.CABINET_NOT_FOUND,
                Severity.WARNING,
                panel,
                f"Tủ {panel.name} cần khoảng {estimate.modules_required} mô đun, tủ lớn nhất trong "
                f"catalog có {estimate.modules}",
            )

    result: dict[str, Panel] = {}
    for panel in panels:  # tủ đã có vị trí: giữ nguyên chỗ, chỉ cập nhật cỡ
        if panel.location is not None:
            size, estimate = size_of(panel, panel.location.mounting)
            report(panel, estimate)
            result[panel.panel_id] = panel.model_copy(update={"envelope_m": size})

    waiting = sorted(
        (p for p in panels if p.location is None),
        key=lambda p: (
            abs(level[p.storey_id] - level[main.storey_id]),
            level[p.storey_id],
            p.panel_id,
        ),
    )
    for panel in waiting:
        geometry = geometry_of(panel.storey_id)
        if geometry is None:
            note(
                ErrorCode.GEOMETRY_MISSING,
                Severity.ERROR,
                panel,
                f"Không có hình học {names[panel.storey_id]} để đặt tủ {panel.name}",
            )
            result[panel.panel_id] = panel
            continue
        obstacles = [p for p in result.values() if p.storey_id == panel.storey_id and p.location]
        geometry = replace(geometry, panels=obstacles)
        target = nearest_riser(geometry, axis) or axis
        rejected: dict[str, int] = {}
        beside = _beside_shaft(context, panel, geometry, target, size_of)
        if beside is not None:
            location, size, estimate = beside
            panel = panel.model_copy(update={"envelope_m": size, "location": location})
            report(panel, estimate)
            result[panel.panel_id] = panel
            continue
        for mounting in ("recessed", "surface"):
            size, estimate = size_of(panel, mounting)
            output, issues, _ = suggest_location(
                context,
                SuggestLocationInput(
                    panel_id=panel.panel_id,
                    panel_role=panel.role,
                    storey_id=panel.storey_id,
                    load_center_m=target,
                    envelope_m=size,
                    mounting="recessed" if mounting == "recessed" else "surface",
                    max_candidates=1,
                ),
                geometry,
            )
            panel = panel.model_copy(update={"envelope_m": size})
            if output.candidates:
                panel = panel.model_copy(update={"location": output.candidates[0].location})
                report(panel, estimate)
                break
            for issue in issues:
                if isinstance(found := issue.data.get("rejected"), dict):
                    for reason in found:
                        rejected[reason] = rejected.get(reason, 0) + 1
        if panel.location is None:
            why = "; ".join(reason_text(r) for r in sorted(rejected)) or "tầng không có phòng nào"
            note(
                ErrorCode.PANEL_LOCATION_INVALID,
                Severity.ERROR,
                panel,
                f"Chưa đặt được tủ {panel.name} ở {names[panel.storey_id]}, cả lắp âm lẫn lắp nổi: "
                f"{why}. Kỹ sư cần đặt tay",
            )
        result[panel.panel_id] = panel
    return [result[p.panel_id] for p in panels], notes


def _beside_shaft(
    context: PanelDesignContext,
    panel: Panel,
    geometry: StoreyGeometry,
    target: Point3,
    size_of: Callable[[Panel, str], tuple[Dimensions, CabinetEstimate | None]],
) -> tuple[PanelLocation, Dimensions, CabinetEstimate | None] | None:
    """Chỗ gần tâm hộp nhất trên mặt ngoài tường hộp kỹ thuật; có chỗ lắp âm thì không lắp nổi."""
    if not geometry.shaft_wall_ids:
        return None
    for mounting in ("recessed", "surface"):
        size, estimate = size_of(panel, mounting)
        output, _, _ = suggest_location(
            context,
            SuggestLocationInput(
                panel_id=panel.panel_id,
                panel_role=panel.role,
                storey_id=panel.storey_id,
                load_center_m=target,
                envelope_m=size,
                mounting="recessed" if mounting == "recessed" else "surface",
                max_candidates=1,
            ),
            geometry,
            beside_shaft=True,
        )
        if output.candidates:
            return output.candidates[0].location, size, estimate
    return None


def nearest_riser(geometry: StoreyGeometry | None, axis: Point3) -> Point3 | None:
    """Tâm hộp kỹ thuật gần trục tủ tổng nhất trên tầng."""
    return min(
        geometry.riser_points_m if geometry else (),
        key=lambda r: (round(math.hypot(r.x - axis.x, r.y - axis.y), 6), r.x, r.y),
        default=None,
    )
