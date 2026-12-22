"""Nhóm RCD (docs/architecture.md §11.4 ``panel_group_rcd``).

Với mỗi mạch có thiết bị: tra ``RcdRule`` khớp ``circuit_group`` (NULL = mọi nhóm) và
``space_type`` của từng thiết bị (NULL = mọi phòng); mỗi loại phòng lấy quy tắc ``priority`` cao
nhất (hòa → ``rule_id``). Mạch bắt buộc nếu một loại phòng bất kỳ ra ``bat_buoc``; khi nhiều quy tắc
bắt buộc, chọn nghiêm nhất (IΔn nhỏ nhất, rồi loại RCD B > F > A > AC, rồi ``per_circuit_rcbo``).

Mạch bắt buộc gom theo ``(tủ, tầng, pha, idn_ma, rcd_type)`` để một RCCB không ôm nhiều mạch 1 pha khác
pha (M20); nhóm ``shared_rccb`` tối đa ``SO_MACH_TOI_DA_MOI_RCCB`` mạch, chia đều (7 mạch → 4 + 3); ``per_circuit_rcbo`` mỗi mạch một nhóm.
``khuyen_nghi`` → ghi chú (assumption), không tự gom.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal

from contracts.panels import (
    Circuit,
    GroupRcdInput,
    GroupRcdOutput,
    PanelDesignContext,
    RcdGroup,
)
from contracts.playbook import RcdRule
from engines.circuits.common import (
    MAX_CIRCUITS_PER_RCCB,
    PlaybookBlocked,
    missing_parameter,
    num_parameter,
    rule_meta,
    stable_id,
)

Impl = Literal["shared_rccb", "per_circuit_rcbo"]
_TYPE_STRICTNESS = {"B": 0, "F": 1, "A": 2, "AC": 3, None: 4}
_IMPL_ORDER = {"per_circuit_rcbo": 0, "shared_rccb": 1}


def best_rcd_rule(
    rules: Sequence[RcdRule],
    circuit_group: str,
    space_type: str | None,
    earthing_system: str | None = None,
) -> RcdRule | None:
    """Quy tắc ưu tiên cao nhất khớp nhóm mạch, loại phòng và hệ nối đất (quy tắc ghi hệ nối đất
    chỉ áp dụng cho đúng hệ đó)."""
    matches = [
        r
        for r in rules
        if (r.circuit_group is None or r.circuit_group == circuit_group)
        and (r.space_type is None or r.space_type == space_type)
        and (r.earthing_system is None or r.earthing_system == earthing_system)
    ]
    if not matches:
        return None
    return min(matches, key=lambda r: (-r.priority, r.rule_id))


def circuit_rcd_rule(
    context: PanelDesignContext, circuit: Circuit
) -> tuple[RcdRule | None, list[RcdRule]]:
    """(quy tắc bắt buộc nghiêm nhất hoặc None, các quy tắc khuyến nghị)."""
    devices = {d.device_id: d for d in context.devices}
    space_types = sorted(
        {
            devices[i].space_type or ""
            for i in circuit.device_ids
            if i in devices and devices[i].requires_supply
        }
    )
    chosen = [
        rule
        for space_type in space_types
        if (
            rule := best_rcd_rule(
                context.rcd_rules,
                circuit.circuit_group,
                space_type or None,
                context.supply.earthing_system,
            )
        )
        is not None
    ]
    required = [r for r in chosen if r.requirement == "bat_buoc"]
    advised = [r for r in chosen if r.requirement == "khuyen_nghi"]
    if not required:
        return None, advised
    strictest = min(
        required,
        key=lambda r: (
            r.idn_ma if r.idn_ma is not None else 10**9,
            _TYPE_STRICTNESS[r.rcd_type],
            _IMPL_ORDER[r.implementation],
            r.rule_id,
        ),
    )
    return strictest, advised


def group_rcd(
    context: PanelDesignContext, request: GroupRcdInput
) -> tuple[GroupRcdOutput, list[str]]:
    """Gom mạch bắt buộc RCD thành nhóm; trả (output, ghi chú khuyến nghị). ``PlaybookBlocked`` khi cần RCCB chung mà thiếu tham số."""
    panels = {p.panel_id: p for p in request.panels}
    notes: list[str] = []
    storey_of = {d.device_id: d.storey_id for d in context.devices}
    shared: dict[tuple[object, ...], list[tuple[Circuit, RcdRule]]] = {}
    single: list[tuple[Circuit, RcdRule]] = []
    for circuit in sorted(request.circuits, key=lambda c: (c.panel_id, c.number, c.circuit_id)):
        if circuit.panel_id not in panels:
            raise ValueError(f"Mạch {circuit.name} thuộc tủ không tồn tại")
        if circuit.kind == "spare":
            continue
        rule, advised = circuit_rcd_rule(context, circuit)
        if rule is None:
            if advised:
                rule_ids = ", ".join(sorted({r.rule_id for r in advised}))
                notes.append(f"Khuyến nghị (không bắt buộc) RCD cho {circuit.name} ({rule_ids})")
            continue
        if rule.implementation == "per_circuit_rcbo":
            single.append((circuit, rule))
        else:
            storey = next((storey_of[i] for i in circuit.device_ids if i in storey_of), None)
            key = (circuit.panel_id, storey, tuple(circuit.phases), rule.idn_ma, rule.rcd_type)
            shared.setdefault(key, []).append((circuit, rule))

    limit_value = num_parameter(context.parameters, MAX_CIRCUITS_PER_RCCB) if shared else None
    if shared and (limit_value is None or limit_value < 1):
        raise PlaybookBlocked(
            [
                missing_parameter(
                    MAX_CIRCUITS_PER_RCCB, "Thiếu số mạch tối đa sau một RCCB dùng chung"
                )
            ]
        )

    raw: list[tuple[str, Impl, list[tuple[Circuit, RcdRule]]]] = []
    for items in shared.values():
        count = math.ceil(len(items) / int(limit_value or 1))
        size, extra = divmod(len(items), count)
        start = 0
        for index in range(count):
            end = start + size + (index < extra)
            raw.append((items[0][0].panel_id, "shared_rccb", items[start:end]))
            start = end
    for circuit, rule in single:
        raw.append((circuit.panel_id, "per_circuit_rcbo", [(circuit, rule)]))
    raw.sort(key=lambda g: (g[0], g[2][0][0].number, g[2][0][0].circuit_id))

    project_id = context.source_refs.project_id
    groups: list[RcdGroup] = []
    group_of: dict[str, str] = {}
    counters: dict[str, int] = {}
    for panel_id, implementation, items in raw:
        counters[panel_id] = counters.get(panel_id, 0) + 1
        circuit_ids = [c.circuit_id for c, _ in items]
        rule = items[0][1]
        group_key = f"{panel_id}:{implementation}:{','.join(circuit_ids)}"
        group_id = stable_id(project_id, "rcd_group", group_key)
        labels = ", ".join(dict.fromkeys(c.circuit_group for c, _ in items))
        group_rule_ids = sorted({r.rule_id for _, r in items})
        groups.append(
            RcdGroup(
                rcd_group_id=group_id,
                panel_id=panel_id,
                name=f"RCD{counters[panel_id]} – {labels}",
                circuit_ids=circuit_ids,
                implementation=implementation,
                required_idn_ma=rule.idn_ma,
                required_type=rule.rcd_type,
                reason=(
                    f"Bắt buộc chống dòng rò theo quy_tac_bao_ve_dong_ro ({', '.join(group_rule_ids)})"
                ),
                rule_ids=group_rule_ids,
                meta=rule_meta(context, "rcd_group", group_key, circuit_ids),
            )
        )
        for circuit_id in circuit_ids:
            group_of[circuit_id] = group_id

    circuits = [
        c.model_copy(update={"rcd_group_id": group_of.get(c.circuit_id)}) for c in request.circuits
    ]
    return GroupRcdOutput(rcd_groups=groups, circuits=circuits), notes
