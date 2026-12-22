"""Dựng cả phương án tủ và mạch (docs/architecture.md §11.1 bước 13, M20). Engine thuần, tất định.

``geometry_of(storey_id)`` do tầng tool cung cấp (đọc IFC có cache); engine không tự đọc file.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from contracts.common import MissingData
from contracts.panels import (
    BalancePhasesInput,
    CalcCurrentsInput,
    Circuit,
    Feeder,
    GroupRcdInput,
    Panel,
    PanelDesignContext,
    PanelPlanPayload,
    PanelTreeMode,
    PlanBasis,
)
from contracts.playbook import CatalogItem
from engines.circuits.common import PlaybookBlocked, rule_meta
from engines.circuits.currents import calc_currents, feeder_loads
from engines.circuits.phase_balance import balance_phases
from engines.circuits.rcd_groups import group_rcd
from engines.circuits.split import Vec, classify_devices, shared_drafts
from engines.load.summary import dedupe_missing
from engines.location.panel_location import StoreyGeometry
from engines.panels.assign import assign_circuits
from engines.panels.locate import locate_panels, nearest_riser
from engines.panels.pool import Pool, load_pool, reapply_locks
from engines.topology.suggest import envelope_for, topology_id
from engines.topology.tree import plan_panel_tree

PHASES = ("L1", "L2", "L3")


@dataclass
class BuiltPlan:
    payload: PanelPlanPayload
    baseline: PanelPlanPayload  # so khóa với bản này (đã rút thiết bị không còn tồn tại)
    missing: list[MissingData]


def start_point(panel: Panel, storey_id: str, geometry: StoreyGeometry | None) -> Vec:
    """Điểm bắt đầu xếp phòng: tủ tổng ở tầng của nó; tầng khác là hộp kỹ thuật, không có thì thẳng trục."""
    assert panel.location is not None
    axis = panel.location.position_m
    if storey_id != panel.storey_id and (riser := nearest_riser(geometry, axis)) is not None:
        return riser.x, riser.y
    return axis.x, axis.y


def build_panel_plan(
    context: PanelDesignContext,
    previous: PanelPlanPayload,
    tree_mode: PanelTreeMode,
    geometry_of: Callable[[str], StoreyGeometry | None],
    catalog: Sequence[CatalogItem] = (),
) -> BuiltPlan:
    """``previous`` phải có tủ tổng do kỹ sư đặt. ``PlaybookBlocked`` khi thiếu tham số bắt buộc."""
    pool = load_pool(context, previous)
    main = pool.main
    assert main.location is not None
    found = classify_devices(context, pool.devices)
    starts = {
        s: start_point(main, s, None if s == main.storey_id else geometry_of(s))
        for s in sorted({key.storey_id for key in found.shared})
    }
    shared, split_notes = shared_drafts(context, found.shared, starts)
    drafts = [*found.dedicated, *shared]

    counts: dict[str, int] = {}
    for draft in drafts:
        counts[draft.storey_id] = counts.get(draft.storey_id, 0) + 1
    storey_of = {d.device_id: d.storey_id for d in context.devices}
    kept_loads = [c for c in pool.circuits if c.kind != "spare"]
    kept_storeys: dict[str, Panel] = {}
    for panel in sorted(
        (p for p in pool.panels if p.role == "storey"),
        key=lambda p: (p.panel_id != _panel_id(context, p.storey_id), p.panel_id),
    ):
        kept_storeys.setdefault(panel.storey_id, panel)
    tree = plan_panel_tree(
        context,
        tree_mode,
        main.storey_id,
        counts,
        kept_storeys={s: p.name for s, p in kept_storeys.items()},
        kept_circuits=len(kept_loads),
        kept_loaded_storeys=sorted(
            {storey_of[i] for c in kept_loads for i in c.device_ids if i in storey_of}
        ),
    )

    panels = _panels(context, pool, sorted(set(tree.host.values())), kept_storeys)
    at_storey = {p.storey_id: p for p in panels if p.role == "storey"} | kept_storeys
    main_now = panels[0]
    panel_of = {
        s: main_now if host == main.storey_id else at_storey[host] for s, host in tree.host.items()
    }
    circuits = assign_circuits(context, drafts, panel_of, panels, pool.circuits)
    feeders = _feeders(context, pool, panels)
    missing = list(found.missing)

    currents, lack = calc_currents(
        context, CalcCurrentsInput(circuits=circuits, feeders=feeders, panels=panels)
    )
    missing += lack
    # Mạch trong nhóm RCD giữ lại không đổi pha, để nhóm không ôm mạch khác pha.
    grouped_ids = {i for g in pool.rcd_groups for i in g.circuit_ids}
    metas = {c.circuit_id: c.meta for c in currents.circuits}
    balanced, lack, _ = balance_phases(
        context,
        BalancePhasesInput(
            circuits=[_pin(c) if c.circuit_id in grouped_ids else c for c in currents.circuits],
            panels=panels,
            feeders=currents.feeders,
        ),
    )
    missing += lack
    circuits = [c.model_copy(update={"meta": metas[c.circuit_id]}) for c in balanced.circuits]

    fixed = {
        c.circuit_id
        for c in circuits
        if c.circuit_id in grouped_ids or "rcd_group_id" in c.meta.locked_fields
    }
    grouped, _ = group_rcd(
        context,
        GroupRcdInput(circuits=[c for c in circuits if c.circuit_id not in fixed], panels=panels),
    )
    regrouped = {c.circuit_id: c for c in grouped.circuits}
    circuits = [regrouped.get(c.circuit_id, c) for c in circuits]
    groups = [*pool.rcd_groups, *grouped.rcd_groups]

    served: dict[str, set[str]] = {}
    for circuit in circuits:
        served.setdefault(circuit.panel_id, set()).update(
            storey_of[i] for i in circuit.device_ids if i in storey_of
        )
    order = [
        s.storey_id for s in sorted(context.storeys, key=lambda s: (s.elevation_m, s.storey_id))
    ]
    panels = [
        p.model_copy(
            update={"served_storey_ids": [s for s in order if s in served.get(p.panel_id, ())]}
        )
        for p in panels
    ]
    panels, place_notes = locate_panels(
        context, panels, circuits, groups, balanced.feeders, catalog, geometry_of
    )

    base = pool.baseline
    panels = reapply_locks({p.panel_id: p for p in base.panels}, panels, "panel_id")
    circuits = reapply_locks({c.circuit_id: c for c in base.circuits}, circuits, "circuit_id")
    groups = reapply_locks({g.rcd_group_id: g for g in base.rcd_groups}, groups, "rcd_group_id")
    feeders, phase_loads, _ = feeder_loads(context, panels, balanced.feeders, circuits)
    feeders = reapply_locks({f.feeder_id: f for f in base.feeders}, feeders, "feeder_id")

    assigned = {i for c in circuits for i in c.device_ids}
    roles = {p.role for p in panels}
    main_now = next(p for p in panels if p.role == "main")
    assert main_now.location is not None
    payload = PanelPlanPayload(
        context_id=context.context_id,
        topology_mode=(
            "service_groups"
            if "sub" in roles
            else "per_storey"
            if "storey" in roles
            else "centralized"
        ),
        supply_profile_id=context.supply.supply_profile_id,
        panels=panels,
        feeders=feeders,
        circuits=circuits,
        rcd_groups=groups,
        phase_loads=phase_loads,
        unassigned_device_ids=sorted(
            d.device_id
            for d in context.devices
            if d.requires_supply and d.device_id not in assigned
        ),
        basis=PlanBasis(
            tree_mode=tree_mode,
            main_storey_id=main_now.storey_id,
            main_location=main_now.location,
        ),
        rationale=tree.rationale,
        engine_notes=[*pool.notes, *found.notes, *split_notes, *place_notes],
    )
    return BuiltPlan(payload, base, dedupe_missing(missing))


def _pin(circuit: Circuit) -> Circuit:
    locked = sorted({*circuit.meta.locked_fields, "phases"})
    return circuit.model_copy(
        update={"meta": circuit.meta.model_copy(update={"locked_fields": locked})}
    )


def _panel_id(context: PanelDesignContext, storey_id: str) -> str:
    return topology_id(context.source_refs.project_id, "panel", f"storey:{storey_id}")


def _panels(
    context: PanelDesignContext, pool: Pool, hosts: Sequence[str], kept_storeys: dict[str, Panel]
) -> list[Panel]:
    """Tủ tổng trước, rồi tủ tầng mới và tủ giữ lại."""
    phases = list(PHASES) if context.supply.phases == 3 else ["L1"]
    names = {s.storey_id: s.name for s in context.storeys}
    fresh = []
    for storey_id in hosts:
        if storey_id == pool.main.storey_id or storey_id in kept_storeys:
            continue
        envelope = envelope_for(
            context.panel_envelopes, "storey", context.supply.phases, "recessed"
        )
        if envelope is None:
            raise PlaybookBlocked(
                [
                    MissingData(
                        entity_type="panel_envelope",
                        entity_id=f"storey/{context.supply.phases}P",
                        field="dimensions_m",
                        source="playbook",
                        reason="Playbook chưa có kích thước tủ dự kiến cho tủ tầng",
                    )
                ]
            )
        fresh.append(
            Panel(
                panel_id=_panel_id(context, storey_id),
                name=f"TĐ-{names[storey_id]}",
                role="storey",
                storey_id=storey_id,
                served_storey_ids=[],
                phases=phases,
                envelope_m=envelope.dimensions_m,
                location=None,
                meta=rule_meta(context, "panel", f"storey:{storey_id}", []),
            )
        )
    # M11: số pha của tủ tầng kỹ sư đã khóa thì giữ; tủ khác theo nguồn cấp.
    kept = [
        p
        if p.role != "main" and "phases" in p.meta.locked_fields
        else p.model_copy(update={"phases": phases})
        for p in [pool.main, *pool.panels]
    ]
    return [kept[0], *fresh, *kept[1:]]


def _feeders(context: PanelDesignContext, pool: Pool, panels: Sequence[Panel]) -> list[Feeder]:
    """Mỗi tủ một đường cấp: tủ tổng từ nguồn, tủ khác từ tủ tổng (hình sao); đường khóa giữ nguyên."""
    kept = {f.downstream_panel_id: f for f in pool.feeders}
    main = panels[0]
    feeders = []
    for panel in panels:
        if panel.panel_id in kept:
            feeders.append(kept[panel.panel_id])
            continue
        is_main = panel.panel_id == main.panel_id
        key = "main" if is_main else panel.panel_id
        if panel.role == "storey" and panel.panel_id == _panel_id(context, panel.storey_id):
            key = f"storey:{panel.storey_id}"
        feeders.append(
            Feeder(
                feeder_id=topology_id(context.source_refs.project_id, "feeder", key),
                name=f"{'Nguồn' if is_main else main.name} → {panel.name}",
                upstream_panel_id=None if is_main else main.panel_id,
                downstream_panel_id=panel.panel_id,
                phases=panel.phases,
                p_installed_w=0.0,
                simultaneity_factor=None,
                p_demand_w=None,
                power_factor=None,
                ib_a=None,
                meta=rule_meta(context, "feeder", key, []),
            )
        )
    return feeders


def main_only_plan(
    context: PanelDesignContext, panel: Panel, previous: PanelPlanPayload | None = None
) -> PanelPlanPayload:
    """Bản nháp trước lần chạy đầu: chỉ có tủ tổng kỹ sư vừa đặt. Đã có phương án thì chỉ thay tủ tổng."""
    if previous is not None:
        panels = [panel if p.panel_id == panel.panel_id else p for p in previous.panels]
        return previous.model_copy(update={"panels": panels})
    return PanelPlanPayload(
        context_id=context.context_id,
        topology_mode="centralized",
        supply_profile_id=context.supply.supply_profile_id,
        panels=[panel],
        feeders=[],
        circuits=[],
        rcd_groups=[],
        phase_loads=[],
        unassigned_device_ids=sorted(d.device_id for d in context.devices if d.requires_supply),
    )
