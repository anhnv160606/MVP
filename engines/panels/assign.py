"""Gán mạch đã chia vào tủ, công tắc, mạch dự phòng và đánh số (§11.1 bước 7, M20). Engine thuần."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from contracts.panels import Circuit, Panel, PanelDesignContext
from engines.circuits.common import (
    SPARE_PER_PANEL,
    PlaybookBlocked,
    missing_parameter,
    num_parameter,
    rule_meta,
    stable_id,
)
from engines.circuits.split import KIND_ORDER, CircuitDraft

SPARE_GROUP = "Dự phòng"


def make_circuit(
    context: PanelDesignContext,
    panel: Panel,
    draft: CircuitDraft,
    number: int,
    switch_ids: Sequence[str] = (),
) -> Circuit:
    supply_ids = [d.device_id for d in draft.devices]
    storey = next((s.name for s in context.storeys if s.storey_id == draft.storey_id), "")
    group = draft.rule.circuit_group
    key = f"{panel.panel_id}:{group}:{','.join(sorted(supply_ids))}"
    label = " ".join(x for x in (group, draft.room_label, storey) if x)
    return Circuit(
        circuit_id=stable_id(context.source_refs.project_id, "circuit", key),
        panel_id=panel.panel_id,
        name=f"C{number} – {label}",
        number=number,
        kind=draft.kind,
        circuit_group=group,
        device_ids=[*supply_ids, *switch_ids],
        phases=list(panel.phases) if draft.three_phase else [panel.phases[0]],
        p_installed_w=None,
        demand_factor=draft.rule.demand_factor,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        rcd_group_id=None,
        dedicated=draft.dedicated,
        meta=rule_meta(context, "circuit", key, [*supply_ids, *switch_ids]),
    )


def assign_circuits(
    context: PanelDesignContext,
    drafts: Sequence[CircuitDraft],
    panel_of_storey: Mapping[str, Panel],
    panels: Sequence[Panel],
    kept: Sequence[Circuit] = (),
) -> list[Circuit]:
    """Thứ tự trong tủ: đèn, ổ cắm, mạch riêng, dự phòng. Mạch giữ lại giữ nguyên số và tên; mạch mới dùng
    các số còn trống. Công tắc đi theo mạch đầu tiên chứa thiết bị nó điều khiển."""
    spare_count = num_parameter(context.parameters, SPARE_PER_PANEL)
    if spare_count is None:
        raise PlaybookBlocked([missing_parameter(SPARE_PER_PANEL, "Thiếu số mạch dự phòng mỗi tủ")])
    level = {
        s.storey_id: i
        for i, s in enumerate(sorted(context.storeys, key=lambda s: (s.elevation_m, s.storey_id)))
    }
    ordered = sorted(
        drafts,
        key=lambda d: (
            KIND_ORDER[d.kind],
            level[d.storey_id],
            d.rule.circuit_group,
            d.room_label or "",
            d.index,
            d.devices[0].device_id,
        ),
    )

    # Công tắc chưa nằm trong mạch giữ lại nào.
    placed = {i for c in kept for i in c.device_ids}
    kept_of = {i: n for n, c in enumerate(kept) for i in c.device_ids}
    draft_of = {d.device_id: n for n, draft in enumerate(ordered) for d in draft.devices}
    kept_switches: dict[int, list[str]] = {}
    draft_switches: dict[int, list[str]] = {}
    for switch in sorted(context.devices, key=lambda d: d.device_id):
        if switch.requires_supply or switch.device_id in placed:
            continue
        targets = [draft_of[i] for i in switch.controls_device_ids if i in draft_of]
        if targets:
            draft_switches.setdefault(min(targets), []).append(switch.device_id)
            continue
        owners = [
            kept_of[i]
            for i in switch.controls_device_ids
            if i in kept_of and "device_ids" not in kept[kept_of[i]].meta.locked_fields
        ]
        if owners:
            kept_switches.setdefault(min(owners), []).append(switch.device_id)

    circuits = [
        c.model_copy(update={"device_ids": [*c.device_ids, *kept_switches[n]]})
        if n in kept_switches
        else c
        for n, c in enumerate(kept)
    ]
    for panel in panels:
        used = {c.number for c in kept if c.panel_id == panel.panel_id}
        number = 0

        def next_number(used: set[int] = used) -> int:
            nonlocal number
            number += 1
            while number in used:
                number += 1
            return number

        for n, draft in enumerate(ordered):
            if panel_of_storey[draft.storey_id].panel_id == panel.panel_id:
                circuits.append(
                    make_circuit(context, panel, draft, next_number(), draft_switches.get(n, ()))
                )
        have = sum(1 for c in kept if c.panel_id == panel.panel_id and c.kind == "spare")
        for index in range(max(0, int(spare_count) - have)):
            circuits.append(_spare(context, panel, index + have, next_number()))
    return circuits


def _spare(context: PanelDesignContext, panel: Panel, index: int, number: int) -> Circuit:
    key = f"{panel.panel_id}:spare:{index + 1}"
    return Circuit(
        circuit_id=stable_id(context.source_refs.project_id, "circuit", key),
        panel_id=panel.panel_id,
        name=f"C{number} – {SPARE_GROUP}",
        number=number,
        kind="spare",
        circuit_group=SPARE_GROUP,
        device_ids=[],
        phases=[panel.phases[0]],
        p_installed_w=None,
        demand_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        rcd_group_id=None,
        dedicated=False,
        meta=rule_meta(context, "circuit", key, []),
    )
