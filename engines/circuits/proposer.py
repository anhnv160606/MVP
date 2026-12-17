"""Đề xuất phân mạch (docs/architecture.md §11.4 ``panel_propose_circuits``).

Engine thuần, tất định:

1. Thiết bị ``dedicated_circuit=True``, ``CircuitRule.dedicated=True`` hoặc cần 3 pha → mỗi thiết bị
   một mạch ``kind="dedicated"``.
2. Còn lại gom theo ``(tủ, circuit_group)``; sắp theo ``(tầng, phòng, khoảng cách tới tủ)``.
3. Cắt nhóm thành mạch không vượt ``max_points``/``max_p_w`` của ``CircuitRule``; ưu tiên không tách
   thiết bị cùng phòng.
4. Công tắc đi theo mạch của thiết bị nó điều khiển.
5. Thêm ``SO_MACH_DU_PHONG_MOI_TU`` mạch dự phòng mỗi tủ (không thêm khi đối soát ``device_ids``).

Tủ chưa có vị trí → khoảng cách đo tới tâm tải của các thiết bị gán vào tủ.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from contracts.common import ErrorCode, Issue, MissingData, PhaseName, Point3, Severity
from contracts.panels import (
    Circuit,
    CircuitKind,
    LoadDevice,
    Panel,
    PanelDesignContext,
    ProposeCircuitsInput,
    ProposeCircuitsOutput,
)
from contracts.playbook import CircuitRule
from engines.circuits.common import (
    SPARE_PER_PANEL,
    missing_parameter,
    num_parameter,
    rule_meta,
    stable_id,
)
from engines.load.summary import dedupe_missing, supply_devices

SPARE_GROUP = "Dự phòng"
_KIND_ORDER = {"lighting": 0, "socket": 1, "dedicated": 2}


@dataclass
class _Draft:
    panel_id: str
    circuit_group: str
    kind: CircuitKind
    dedicated: bool
    devices: list[LoadDevice]
    phases: list[PhaseName]
    demand_factor: float | None
    sort_key: tuple[object, ...]
    switch_ids: list[str] = field(default_factory=list)


def _distance(a: Point3, b: Point3) -> float:
    return math.dist((a.x, a.y, a.z), (b.x, b.y, b.z))


def _reference_point(panel: Panel, devices: Sequence[LoadDevice]) -> Point3 | None:
    """Vị trí tủ nếu đã có; chưa có → trọng tâm (theo Pb, thiếu thì đều nhau) của thiết bị."""
    if panel.location is not None:
        return panel.location.position_m
    if not devices:
        return None
    weights = [d.p_w if d.p_w and d.p_w > 0 else 0.0 for d in devices]
    if sum(weights) <= 0:
        weights = [1.0] * len(devices)
    total = sum(weights)
    return Point3(
        x=sum(d.position_m.x * w for d, w in zip(devices, weights, strict=True)) / total,
        y=sum(d.position_m.y * w for d, w in zip(devices, weights, strict=True)) / total,
        z=sum(d.position_m.z * w for d, w in zip(devices, weights, strict=True)) / total,
    )


def _fits(rule: CircuitRule, points: int, p_w: float) -> bool:
    if rule.max_points is not None and points > rule.max_points:
        return False
    return rule.max_p_w is None or p_w <= rule.max_p_w


def _power(devices: Sequence[LoadDevice]) -> float:
    return sum(d.p_w for d in devices if d.p_w is not None)


def _split(rule: CircuitRule, devices: Sequence[LoadDevice]) -> list[list[LoadDevice]]:
    """Cắt danh sách đã sắp thành các mạch; khối cùng phòng giữ nguyên nếu vừa một mạch."""
    blocks: list[list[LoadDevice]] = []
    for device in devices:
        if blocks and blocks[-1][0].space_id == device.space_id:
            blocks[-1].append(device)
        else:
            blocks.append([device])
    chunks: list[list[LoadDevice]] = []
    current: list[LoadDevice] = []
    for block in blocks:
        if _fits(rule, len(current) + len(block), _power(current) + _power(block)):
            current += block
            continue
        if current:
            chunks.append(current)
            current = []
        if _fits(rule, len(block), _power(block)):
            current = list(block)
            continue
        for device in block:  # khối một phòng vượt giới hạn → tách theo thiết bị
            if current and not _fits(rule, len(current) + 1, _power(current) + _power([device])):
                chunks.append(current)
                current = []
            current.append(device)
    if current:
        chunks.append(current)
    return chunks


def propose_circuits(
    context: PanelDesignContext, request: ProposeCircuitsInput
) -> tuple[ProposeCircuitsOutput, list[MissingData], list[Issue]]:
    """Đề xuất mạch cho các tủ. Trả (output, missing_data, issues).

    ``ValueError`` khi ``storey_to_panel``/``circuit_group_to_panel`` trỏ tới tủ không tồn tại.
    """
    panels = {p.panel_id: p for p in request.panels}
    for mapping_name, mapping in (
        ("storey_to_panel", request.storey_to_panel),
        ("circuit_group_to_panel", request.circuit_group_to_panel),
    ):
        unknown = sorted(set(mapping.values()) - set(panels))
        if unknown:
            raise ValueError(f"{mapping_name} trỏ tới tủ không tồn tại: {', '.join(unknown)}")

    rules = {r.circuit_group: r for r in context.circuit_rules}
    order = {
        s.storey_id: i
        for i, s in enumerate(sorted(context.storeys, key=lambda s: (s.elevation_m, s.storey_id)))
    }
    storey_names = {s.storey_id: s.name for s in context.storeys}
    selected = set(request.device_ids) if request.device_ids is not None else None

    missing: list[MissingData] = []
    issues: list[Issue] = []
    unassigned: list[str] = []
    by_panel: dict[str, list[tuple[LoadDevice, CircuitRule]]] = {}
    chosen = {
        d.device_id: d
        for d in supply_devices(context.devices)
        if selected is None or d.device_id in selected
    }
    for device in chosen.values():
        # M13: dàn nóng trên mái theo tủ của dàn lạnh dẫn mạch, không theo tủ tầng mái.
        leader = chosen.get(device.circuit_with_device_id or "", device)
        panel_id = request.circuit_group_to_panel.get(
            device.circuit_group or ""
        ) or request.storey_to_panel.get(leader.storey_id)
        rule = rules.get(device.circuit_group or "")
        if panel_id is None:
            unassigned.append(device.device_id)
            issues.append(
                Issue(
                    code=ErrorCode.DEVICE_UNASSIGNED.value,
                    severity=Severity.ERROR,
                    message="Thiết bị không thuộc tủ nào (tầng/nhóm mạch chưa được gán tủ)",
                    entity_type="device",
                    entity_id=device.device_id,
                )
            )
            continue
        if rule is None:
            unassigned.append(device.device_id)
            missing.append(
                MissingData(
                    entity_type="circuit_rule",
                    entity_id=device.circuit_group,
                    field="circuit_group",
                    source="playbook",
                    reason="Không có quy_tac_phan_mach cho nhóm mạch của thiết bị",
                )
            )
            continue
        if device.phases_required == 3 and len(panels[panel_id].phases) < 3:
            unassigned.append(device.device_id)
            issues.append(
                Issue(
                    code=ErrorCode.DEVICE_UNASSIGNED.value,
                    severity=Severity.ERROR,
                    message="Thiết bị 3 pha nhưng tủ/nguồn chỉ có 1 pha",
                    entity_type="device",
                    entity_id=device.device_id,
                )
            )
            continue
        if device.p_w is None:
            missing.append(
                MissingData(
                    entity_type="device",
                    entity_id=device.device_id,
                    field="p_w",
                    source="upstream",
                    reason="Thiết bị chưa có công suất đặt; không tính vào giới hạn max_p_w",
                )
            )
        by_panel.setdefault(panel_id, []).append((device, rule))

    drafts: list[_Draft] = []
    applied: set[str] = set()
    for panel_id in sorted(by_panel):
        items = by_panel[panel_id]
        panel = panels[panel_id]
        ref = _reference_point(panel, [d for d, _ in items])

        def place_key(device: LoadDevice, ref: Point3 | None = ref) -> tuple[object, ...]:
            dist = _distance(device.position_m, ref) if ref is not None else 0.0
            return (
                order.get(device.storey_id, len(order)),
                device.space_id,
                dist,
                device.device_id,
            )

        shared: dict[str, list[LoadDevice]] = {}
        here = {d.device_id for d, _ in items}
        followers: dict[str, list[LoadDevice]] = {}
        for device, _rule in items:
            if device.circuit_with_device_id in here:
                followers.setdefault(str(device.circuit_with_device_id), []).append(device)
        for device, rule in items:
            applied.add(f"quy_tac_phan_mach:{rule.circuit_group}")
            if device.circuit_with_device_id in here:
                continue  # M13: dàn nóng/dàn lạnh đi chung mạch với máy dẫn
            if device.dedicated_circuit or rule.dedicated or device.phases_required == 3:
                drafts.append(
                    _Draft(
                        panel_id=panel_id,
                        circuit_group=rule.circuit_group,
                        kind="dedicated",
                        dedicated=True,
                        devices=[device, *followers.get(device.device_id, ())],
                        phases=list(panel.phases) if device.phases_required == 3 else ["L1"],
                        demand_factor=rule.demand_factor,
                        sort_key=(1, *place_key(device)),
                    )
                )
            else:
                shared.setdefault(rule.circuit_group, []).extend(
                    [device, *followers.get(device.device_id, ())]
                )
        for group in sorted(shared, key=lambda g: (_KIND_ORDER[rules[g].kind], g)):
            rule = rules[group]
            for index, chunk in enumerate(_split(rule, sorted(shared[group], key=place_key))):
                too_big = rule.max_p_w is not None and _power(chunk) > rule.max_p_w
                if too_big:
                    issues.append(
                        Issue(
                            code=ErrorCode.CIRCUIT_OVERLOADED.value,
                            severity=Severity.WARNING,
                            message="Một thiết bị đã vượt max_p_w của nhóm mạch",
                            entity_type="device",
                            entity_id=chunk[0].device_id,
                            rule_id=f"quy_tac_phan_mach:{group}",
                        )
                    )
                drafts.append(
                    _Draft(
                        panel_id=panel_id,
                        circuit_group=group,
                        kind=rule.kind,
                        dedicated=False,
                        devices=chunk,
                        phases=["L1"],
                        demand_factor=rule.demand_factor,
                        sort_key=(0, _KIND_ORDER[rule.kind], group, index),
                    )
                )
    drafts.sort(key=lambda d: (d.panel_id, d.sort_key))

    # Công tắc theo mạch đầu tiên chứa thiết bị nó điều khiển.
    circuit_of = {dev.device_id: draft for draft in drafts for dev in draft.devices}
    for switch in sorted(
        (d for d in context.devices if not d.requires_supply), key=lambda d: d.device_id
    ):
        targets = [circuit_of[i] for i in switch.controls_device_ids if i in circuit_of]
        if targets:
            target = min(targets, key=lambda d: (d.panel_id, d.sort_key))
            target.switch_ids.append(switch.device_id)

    project_id = context.source_refs.project_id
    circuits: list[Circuit] = []
    numbers: dict[str, int] = {}
    for draft in drafts:
        number = numbers.get(draft.panel_id, 0) + 1
        numbers[draft.panel_id] = number
        supply_ids = [d.device_id for d in draft.devices]
        storeys = sorted({d.storey_id for d in draft.devices}, key=lambda s: order.get(s, 0))
        label = "+".join(storey_names.get(s, s) for s in storeys)
        key = f"{draft.panel_id}:{draft.circuit_group}:{','.join(sorted(supply_ids))}"
        circuits.append(
            Circuit(
                circuit_id=stable_id(project_id, "circuit", key),
                panel_id=draft.panel_id,
                name=f"C{number} – {draft.circuit_group} {label}".strip(),
                number=number,
                kind=draft.kind,
                circuit_group=draft.circuit_group,
                device_ids=supply_ids + draft.switch_ids,
                phases=draft.phases,
                p_installed_w=None,
                demand_factor=draft.demand_factor,
                p_demand_w=None,
                power_factor=None,
                ib_a=None,
                rcd_group_id=None,
                dedicated=draft.dedicated,
                meta=rule_meta(context, "circuit", key, supply_ids + draft.switch_ids),
            )
        )

    if request.device_ids is None:
        spare_count = num_parameter(context.parameters, SPARE_PER_PANEL)
        if spare_count is None:
            missing.append(
                missing_parameter(
                    SPARE_PER_PANEL, "Thiếu số mạch dự phòng mỗi tủ (tham_so_thiet_ke)"
                )
            )
        else:
            applied.add(f"tham_so_thiet_ke:{SPARE_PER_PANEL}")
            for panel in request.panels:
                for index in range(int(spare_count)):
                    number = numbers.get(panel.panel_id, 0) + 1
                    numbers[panel.panel_id] = number
                    key = f"{panel.panel_id}:spare:{index + 1}"
                    circuits.append(
                        Circuit(
                            circuit_id=stable_id(project_id, "circuit", key),
                            panel_id=panel.panel_id,
                            name=f"C{number} – {SPARE_GROUP}",
                            number=number,
                            kind="spare",
                            circuit_group=SPARE_GROUP,
                            device_ids=[],
                            phases=["L1"],
                            p_installed_w=None,
                            demand_factor=None,
                            p_demand_w=None,
                            power_factor=None,
                            ib_a=None,
                            rcd_group_id=None,
                            dedicated=False,
                            meta=rule_meta(context, "circuit", key, []),
                        )
                    )

    output = ProposeCircuitsOutput(
        circuits=circuits,
        unassigned_device_ids=sorted(unassigned),
        applied_rules=sorted(applied),
    )
    return output, dedupe_missing(missing), issues
