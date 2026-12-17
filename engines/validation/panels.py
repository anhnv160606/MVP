"""Kiểm tra phương án tủ/mạch Phase 2 (docs/architecture.md §11.4 ``panel_validate``).

Engine thuần: nhận ``PanelPlanPayload``, ``PanelDesignContext`` đã ghim, hình học working model
theo tầng (``StoreyGeometry``, tùy chọn) và payload revision trước (để kiểm trường khóa). Các nhóm:

| Nhóm | ``checked_rules`` | Mã |
|---|---|---|
| Topology | ``panels.topology`` | ``PANEL_PLAN_INVALID`` (``data.check``), ``STALE_SOURCE`` |
| Gán thiết bị | ``panels.devices`` | ``DEVICE_UNASSIGNED``, ``PANEL_PLAN_INVALID`` |
| Quy tắc mạch | ``panels.circuit_rules`` | ``CIRCUIT_OVERLOADED``, ``PLAYBOOK_MISSING_DATA`` |
| Pha | ``panels.phases`` | ``PANEL_PLAN_INVALID`` (``phase_mismatch``), ``PHASE_UNBALANCED`` |
| RCD | ``panels.rcd`` | ``PANEL_PLAN_INVALID`` (``rcd_*``) |
| Dòng | ``panels.currents`` | ``PANEL_PLAN_INVALID`` (``currents_incomplete``, ``supply_exceeded``) |
| Hình học | ``panels.geometry`` | ``PANEL_LOCATION_INVALID``, ``GEOMETRY_MISSING`` |
| Khóa | ``panels.locks`` | ``LOCK_CONFLICT`` |

Không hard-code giá trị kỹ thuật: giới hạn mạch từ ``CircuitRule``, ngưỡng lệch pha
``LECH_PHA_MAX_PCT``, số mạch/RCCB ``SO_MACH_TOI_DA_MOI_RCCB``, công suất nguồn
``SupplyProfile.max_demand_kw``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import JsonValue

from contracts.common import EntityMeta, ErrorCode, Issue, Severity
from contracts.panels import PanelDesignContext, PanelPlanPayload
from engines.circuits.common import (
    MAX_CIRCUITS_PER_RCCB,
    MAX_PHASE_UNBALANCE_PCT,
    PlaybookBlocked,
    num_parameter,
)
from engines.circuits.currents import feeder_loads
from engines.circuits.rcd_groups import circuit_rcd_rule
from engines.location.panel_location import StoreyGeometry, location_problem

CHECKED_RULES = [
    "panels.topology",
    "panels.devices",
    "panels.circuit_rules",
    "panels.phases",
    "panels.rcd",
    "panels.currents",
    "panels.geometry",
    "panels.locks",
]

# section → (entity_type, trường id)
ENTITY_SECTIONS: dict[str, tuple[str, str]] = {
    "panels": ("panel", "panel_id"),
    "feeders": ("feeder", "feeder_id"),
    "circuits": ("circuit", "circuit_id"),
    "rcd_groups": ("rcd_group", "rcd_group_id"),
}


def _issue(
    code: ErrorCode,
    message: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    *,
    severity: Severity = Severity.ERROR,
    check: str | None = None,
    rule_id: str | None = None,
    **data: Any,
) -> Issue:
    payload: dict[str, JsonValue] = dict(data)
    if check is not None:
        payload["check"] = check
    return Issue(
        code=code.value,
        severity=severity,
        message=message,
        entity_type=entity_type,
        entity_id=entity_id,
        rule_id=rule_id,
        data=payload,
    )


def has_errors(issues: Iterable[Issue]) -> bool:
    return any(issue.severity == Severity.ERROR for issue in issues)


# --- khóa ------------------------------------------------------------------------------------


def path_value(data: Mapping[str, Any], path: str) -> Any:
    value: Any = data
    for part in path.split("."):
        value = value.get(part) if isinstance(value, Mapping) else None
    return value


def lock_conflicts(previous: PanelPlanPayload, current: PanelPlanPayload) -> list[Issue]:
    """Thực thể có ``locked_fields`` ở bản trước bị xóa hoặc đổi giá trị trường khóa."""
    issues: list[Issue] = []
    for section, (entity_type, id_field) in ENTITY_SECTIONS.items():
        new = {getattr(e, id_field): e for e in getattr(current, section)}
        for old in getattr(previous, section):
            meta: EntityMeta = old.meta
            if not meta.locked_fields:
                continue
            entity_id = getattr(old, id_field)
            now = new.get(entity_id)
            if now is None:
                issues.append(
                    _issue(
                        ErrorCode.LOCK_CONFLICT,
                        f"{entity_type} {old.name} có trường kỹ sư đã khóa nhưng bị xóa",
                        entity_type,
                        entity_id,
                        locked_fields=list(meta.locked_fields),
                    )
                )
                continue
            a = old.model_dump(mode="json", exclude={"meta"})
            b = now.model_dump(mode="json", exclude={"meta"})
            changed = [p for p in meta.locked_fields if path_value(a, p) != path_value(b, p)]
            if changed:
                issues.append(
                    _issue(
                        ErrorCode.LOCK_CONFLICT,
                        f"{entity_type} {old.name}: trường đã khóa {changed} bị thay đổi",
                        entity_type,
                        entity_id,
                        locked_fields=list(changed),
                    )
                )
    return issues


# --- các nhóm kiểm tra -----------------------------------------------------------------------


def _topology(payload: PanelPlanPayload, context: PanelDesignContext) -> list[Issue]:
    issues: list[Issue] = []
    if payload.context_id != context.context_id:
        issues.append(
            _issue(
                ErrorCode.STALE_SOURCE,
                "Payload dựng từ ngữ cảnh thiết kế khác ngữ cảnh đang ghim",
                payload_context_id=payload.context_id,
                context_id=context.context_id,
            )
        )
    if payload.supply_profile_id != context.supply.supply_profile_id:
        issues.append(
            _issue(
                ErrorCode.STALE_SOURCE,
                "Nguồn cấp của payload khác nguồn cấp trong ngữ cảnh",
                payload_supply=payload.supply_profile_id,
                context_supply=context.supply.supply_profile_id,
            )
        )
    for section, (entity_type, id_field) in ENTITY_SECTIONS.items():
        counts = Counter(getattr(e, id_field) for e in getattr(payload, section))
        for entity_id, count in sorted(counts.items()):
            if count > 1:
                issues.append(
                    _issue(
                        ErrorCode.PANEL_PLAN_INVALID,
                        f"Trùng {id_field} {entity_id} ({count} lần)",
                        entity_type,
                        entity_id,
                        check="duplicate_id",
                    )
                )

    panels = {p.panel_id: p for p in payload.panels}
    mains = [p for p in payload.panels if p.role == "main"]
    if len(mains) != 1:
        issues.append(
            _issue(
                ErrorCode.PANEL_PLAN_INVALID,
                f"Cây tủ phải có đúng một tủ tổng (role=main), hiện có {len(mains)}",
                check="single_main",
                main_panel_ids=[p.panel_id for p in mains],
            )
        )
    parents: dict[str, list[str]] = {}
    for feeder in payload.feeders:
        missing = [
            pid
            for pid in (feeder.upstream_panel_id, feeder.downstream_panel_id)
            if pid is not None and pid not in panels
        ]
        if missing:
            issues.append(
                _issue(
                    ErrorCode.PANEL_PLAN_INVALID,
                    f"Feeder {feeder.name} trỏ tới tủ không tồn tại {missing}",
                    "feeder",
                    feeder.feeder_id,
                    check="feeder_reference",
                )
            )
            continue
        if feeder.upstream_panel_id is None:
            if panels[feeder.downstream_panel_id].role != "main":
                issues.append(
                    _issue(
                        ErrorCode.PANEL_PLAN_INVALID,
                        f"Feeder từ nguồn {feeder.name} phải cấp cho tủ tổng",
                        "feeder",
                        feeder.feeder_id,
                        check="source_feeder_not_main",
                    )
                )
            continue
        parents.setdefault(feeder.downstream_panel_id, []).append(feeder.upstream_panel_id)

    children: dict[str, list[str]] = {}
    for child, ups in parents.items():
        for up in ups:
            children.setdefault(up, []).append(child)
    for panel in payload.panels:
        ups = parents.get(panel.panel_id, [])
        if panel.role == "main" and ups:
            issues.append(
                _issue(
                    ErrorCode.PANEL_PLAN_INVALID,
                    f"Tủ tổng {panel.name} không được nhận feeder từ tủ khác",
                    "panel",
                    panel.panel_id,
                    check="main_has_parent",
                )
            )
        elif panel.role != "main" and len(ups) != 1:
            issues.append(
                _issue(
                    ErrorCode.PANEL_PLAN_INVALID,
                    f"Tủ {panel.name} phải nhận đúng một feeder từ tủ cấp trên (hiện {len(ups)})",
                    "panel",
                    panel.panel_id,
                    check="panel_feed_count",
                    upstream_panel_ids=sorted(ups),
                )
            )
    if len(mains) == 1:
        reached: set[str] = set()
        stack = [mains[0].panel_id]
        while stack:
            current = stack.pop()
            if current in reached:
                continue
            reached.add(current)
            stack.extend(children.get(current, []))
        for panel in payload.panels:
            if panel.panel_id not in reached:
                issues.append(
                    _issue(
                        ErrorCode.PANEL_PLAN_INVALID,
                        f"Tủ {panel.name} không nối được về tủ tổng (cây rời hoặc chu trình)",
                        "panel",
                        panel.panel_id,
                        check="panel_disconnected",
                    )
                )
    for circuit in payload.circuits:
        if circuit.panel_id not in panels:
            issues.append(
                _issue(
                    ErrorCode.PANEL_PLAN_INVALID,
                    f"Mạch {circuit.name} thuộc tủ không tồn tại {circuit.panel_id}",
                    "circuit",
                    circuit.circuit_id,
                    check="circuit_reference",
                )
            )
    return issues


def _devices(payload: PanelPlanPayload, context: PanelDesignContext) -> list[Issue]:
    issues: list[Issue] = []
    devices = {d.device_id: d for d in context.devices}
    counts: Counter[str] = Counter()
    for circuit in payload.circuits:
        for device_id in circuit.device_ids:
            counts[device_id] += 1
            if device_id not in devices:
                issues.append(
                    _issue(
                        ErrorCode.PANEL_PLAN_INVALID,
                        f"Mạch {circuit.name} chứa thiết bị lạ {device_id}",
                        "circuit",
                        circuit.circuit_id,
                        check="unknown_device",
                        device_id=device_id,
                    )
                )
    for device in sorted(context.devices, key=lambda d: d.device_id):
        if not device.requires_supply:
            continue
        count = counts.get(device.device_id, 0)
        if count != 1:
            issues.append(
                _issue(
                    ErrorCode.DEVICE_UNASSIGNED,
                    (
                        f"Thiết bị {device.device_id} chưa thuộc mạch nào"
                        if count == 0
                        else f"Thiết bị {device.device_id} thuộc {count} mạch"
                    ),
                    "device",
                    device.device_id,
                    check="unassigned" if count == 0 else "multiple_circuits",
                    circuit_count=count,
                )
            )
    return issues


def _circuit_rules(payload: PanelPlanPayload, context: PanelDesignContext) -> list[Issue]:
    issues: list[Issue] = []
    devices = {d.device_id: d for d in context.devices}
    rules = {r.circuit_group: r for r in context.circuit_rules}
    for circuit in payload.circuits:
        supplied = [
            devices[i] for i in circuit.device_ids if i in devices and devices[i].requires_supply
        ]
        if circuit.kind == "spare":
            if supplied:
                issues.append(
                    _issue(
                        ErrorCode.PANEL_PLAN_INVALID,
                        f"Mạch dự phòng {circuit.name} không được có thiết bị",
                        "circuit",
                        circuit.circuit_id,
                        check="spare_not_empty",
                    )
                )
            continue
        rule = rules.get(circuit.circuit_group)
        rule_id = f"quy_tac_phan_mach:{circuit.circuit_group}"
        if rule is None:
            issues.append(
                _issue(
                    ErrorCode.PLAYBOOK_MISSING_DATA,
                    f"Không có quy tắc phân mạch cho nhóm {circuit.circuit_group}",
                    "circuit",
                    circuit.circuit_id,
                    rule_id=rule_id,
                )
            )
            continue
        if rule.max_points is not None and len(supplied) > rule.max_points:
            issues.append(
                _issue(
                    ErrorCode.CIRCUIT_OVERLOADED,
                    f"Mạch {circuit.name} có {len(supplied)} điểm, vượt {rule.max_points}",
                    "circuit",
                    circuit.circuit_id,
                    check="max_points",
                    rule_id=rule_id,
                    points=len(supplied),
                    limit=rule.max_points,
                )
            )
        p_w = sum(d.p_w or 0.0 for d in supplied)
        if rule.max_p_w is not None and p_w > rule.max_p_w:
            issues.append(
                _issue(
                    ErrorCode.CIRCUIT_OVERLOADED,
                    f"Mạch {circuit.name} có Pb {p_w:g} W, vượt {rule.max_p_w:g} W",
                    "circuit",
                    circuit.circuit_id,
                    check="max_p_w",
                    rule_id=rule_id,
                    p_installed_w=p_w,
                    limit_w=rule.max_p_w,
                )
            )
        allowed = {circuit.circuit_group, *rule.mixable_with}
        mixed = sorted({d.circuit_group or "" for d in supplied} - allowed)
        if mixed:
            issues.append(
                _issue(
                    ErrorCode.CIRCUIT_OVERLOADED,
                    f"Mạch {circuit.name} trộn nhóm không cho phép {mixed}",
                    "circuit",
                    circuit.circuit_id,
                    check="mixed_groups",
                    rule_id=rule_id,
                    groups=list(mixed),
                )
            )
        needs_own = circuit.dedicated or rule.dedicated or circuit.kind == "dedicated"
        needs_own = needs_own or any(
            d.dedicated_circuit or d.phases_required == 3 for d in supplied
        )
        in_circuit = {d.device_id for d in supplied}
        machines = [d for d in supplied if d.circuit_with_device_id not in in_circuit]
        if needs_own and len(machines) > 1:  # M13: bộ điều hòa (dàn nóng + dàn lạnh) là một tải
            issues.append(
                _issue(
                    ErrorCode.CIRCUIT_OVERLOADED,
                    f"Mạch chuyên dụng {circuit.name} cấp cho {len(machines)} thiết bị",
                    "circuit",
                    circuit.circuit_id,
                    check="dedicated_shared",
                    rule_id=rule_id,
                )
            )
    return issues


def _phases(
    payload: PanelPlanPayload, context: PanelDesignContext, topology_ok: bool
) -> list[Issue]:
    issues: list[Issue] = []
    panels = {p.panel_id: p for p in payload.panels}
    devices = {d.device_id: d for d in context.devices}

    def mismatch(entity_type: str, entity_id: str, message: str) -> None:
        issues.append(
            _issue(
                ErrorCode.PANEL_PLAN_INVALID,
                message,
                entity_type,
                entity_id,
                check="phase_mismatch",
            )
        )

    for panel in payload.panels:
        if len(panel.phases) not in (1, 3) or len(set(panel.phases)) != len(panel.phases):
            mismatch("panel", panel.panel_id, f"Tủ {panel.name} có pha không hợp lệ")
        elif len(panel.phases) == 3 and context.supply.phases == 1:
            mismatch("panel", panel.panel_id, f"Tủ 3 pha {panel.name} trên nguồn 1 pha")
    for circuit in payload.circuits:
        owner = panels.get(circuit.panel_id)
        if owner is None:
            continue
        if len(circuit.phases) not in (1, 3) or not set(circuit.phases) <= set(owner.phases):
            mismatch(
                "circuit",
                circuit.circuit_id,
                f"Mạch {circuit.name} pha {circuit.phases} không thuộc pha tủ {owner.phases}",
            )
            continue
        if len(circuit.phases) == 1 and any(
            devices[i].phases_required == 3
            for i in circuit.device_ids
            if i in devices and devices[i].requires_supply
        ):
            mismatch("circuit", circuit.circuit_id, f"Mạch 1 pha {circuit.name} cấp thiết bị 3 pha")
    for feeder in payload.feeders:
        down = panels.get(feeder.downstream_panel_id)
        up = panels.get(feeder.upstream_panel_id or "")
        if down is not None and len(feeder.phases) < len(down.phases):
            mismatch(
                "feeder", feeder.feeder_id, f"Feeder {feeder.name} 1 pha cấp tủ 3 pha {down.name}"
            )
        elif up is not None and not set(feeder.phases) <= set(up.phases):
            mismatch(
                "feeder",
                feeder.feeder_id,
                f"Feeder {feeder.name} pha {feeder.phases} không thuộc tủ {up.name}",
            )

    three_phase = [p for p in payload.panels if len(p.phases) == 3]
    if not topology_ok or not three_phase or issues:
        return issues
    try:
        _, phase_loads, _ = feeder_loads(context, payload.panels, payload.feeders, payload.circuits)
    except (ValueError, KeyError):
        return issues
    limit = num_parameter(context.parameters, MAX_PHASE_UNBALANCE_PCT)
    if limit is None:
        issues.append(
            _issue(
                ErrorCode.PLAYBOOK_MISSING_DATA,
                f"Thiếu ngưỡng lệch pha cho phép {MAX_PHASE_UNBALANCE_PCT}",
                "design_parameter",
                MAX_PHASE_UNBALANCE_PCT,
            )
        )
        return issues
    for load in phase_loads:
        if len(panels[load.panel_id].phases) == 3 and load.unbalance_pct > limit:
            issues.append(
                _issue(
                    ErrorCode.PHASE_UNBALANCED,
                    f"Lệch pha {load.unbalance_pct:.1f}% vượt {limit:g}%",
                    "panel",
                    load.panel_id,
                    severity=Severity.WARNING,
                    rule_id=f"tham_so_thiet_ke:{MAX_PHASE_UNBALANCE_PCT}",
                    unbalance_pct=load.unbalance_pct,
                    limit_pct=limit,
                )
            )
    return issues


def _rcd(payload: PanelPlanPayload, context: PanelDesignContext) -> list[Issue]:
    issues: list[Issue] = []
    circuits = {c.circuit_id: c for c in payload.circuits}
    groups = {g.rcd_group_id: g for g in payload.rcd_groups}

    def bad(entity_type: str, entity_id: str, check: str, message: str, **data: Any) -> None:
        issues.append(
            _issue(
                ErrorCode.PANEL_PLAN_INVALID, message, entity_type, entity_id, check=check, **data
            )
        )

    membership: Counter[str] = Counter()
    for group in payload.rcd_groups:
        for circuit_id in group.circuit_ids:
            membership[circuit_id] += 1
            circuit = circuits.get(circuit_id)
            if circuit is None or circuit.rcd_group_id != group.rcd_group_id:
                bad(
                    "rcd_group",
                    group.rcd_group_id,
                    "rcd_reference",
                    f"Nhóm {group.name} liệt kê mạch {circuit_id} không trỏ về nhóm",
                    circuit_id=circuit_id,
                )
            elif circuit.panel_id != group.panel_id:
                bad(
                    "rcd_group",
                    group.rcd_group_id,
                    "rcd_panel_mismatch",
                    f"Nhóm {group.name} và mạch {circuit.name} khác tủ",
                    circuit_id=circuit_id,
                )
        if group.implementation == "per_circuit_rcbo" and len(group.circuit_ids) > 1:
            bad(
                "rcd_group",
                group.rcd_group_id,
                "rcbo_shared",
                f"RCBO {group.name} chỉ bảo vệ một mạch",
            )
    shared = [g for g in payload.rcd_groups if g.implementation == "shared_rccb"]
    if shared:
        limit = num_parameter(context.parameters, MAX_CIRCUITS_PER_RCCB)
        if limit is None:
            issues.append(
                _issue(
                    ErrorCode.PLAYBOOK_MISSING_DATA,
                    f"Thiếu số mạch tối đa sau một RCCB ({MAX_CIRCUITS_PER_RCCB})",
                    "design_parameter",
                    MAX_CIRCUITS_PER_RCCB,
                )
            )
        else:
            for group in shared:
                if len(group.circuit_ids) > limit:
                    bad(
                        "rcd_group",
                        group.rcd_group_id,
                        "rccb_too_many_circuits",
                        f"RCCB {group.name} có {len(group.circuit_ids)} mạch, vượt {limit:g}",
                        limit=limit,
                    )
    for circuit_id, count in sorted(membership.items()):
        if count > 1 and circuit_id in circuits:
            bad("circuit", circuit_id, "rcd_multi_group", f"Mạch thuộc {count} nhóm RCD")

    for circuit in payload.circuits:
        if circuit.rcd_group_id is not None:
            member_of = groups.get(circuit.rcd_group_id)
            if member_of is None or circuit.circuit_id not in member_of.circuit_ids:
                bad(
                    "circuit",
                    circuit.circuit_id,
                    "rcd_reference",
                    f"Mạch {circuit.name} trỏ tới nhóm RCD không chứa nó",
                )
                continue
        if circuit.kind == "spare":
            continue
        rule, _ = circuit_rcd_rule(context, circuit)
        if rule is None:
            continue
        if circuit.rcd_group_id is None:
            bad(
                "circuit",
                circuit.circuit_id,
                "rcd_required",
                f"Mạch {circuit.name} bắt buộc chống dòng rò nhưng chưa thuộc nhóm RCD",
                rule_id=rule.rule_id,
            )
            continue
        group = groups[circuit.rcd_group_id]
        if (
            rule.idn_ma is not None
            and group.required_idn_ma is not None
            and group.required_idn_ma > rule.idn_ma
        ):
            bad(
                "circuit",
                circuit.circuit_id,
                "rcd_insufficient",
                f"Nhóm {group.name} IΔn {group.required_idn_ma} mA lớn hơn yêu cầu {rule.idn_ma} mA",
                rule_id=rule.rule_id,
            )
    return issues


def _currents(payload: PanelPlanPayload, context: PanelDesignContext) -> list[Issue]:
    issues: list[Issue] = []
    devices = {d.device_id: d for d in context.devices}
    for circuit in payload.circuits:
        has_load = any(i in devices and devices[i].requires_supply for i in circuit.device_ids)
        if circuit.kind != "spare" and has_load and circuit.ib_a is None:
            issues.append(
                _issue(
                    ErrorCode.PANEL_PLAN_INVALID,
                    f"Mạch {circuit.name} chưa tính được Ib (thiếu Pb/hệ số)",
                    "circuit",
                    circuit.circuit_id,
                    check="currents_incomplete",
                )
            )
    for feeder in payload.feeders:
        if feeder.ib_a is None:
            issues.append(
                _issue(
                    ErrorCode.PANEL_PLAN_INVALID,
                    f"Feeder {feeder.name} chưa tính được Ib",
                    "feeder",
                    feeder.feeder_id,
                    check="currents_incomplete",
                )
            )
    max_kw = context.supply.max_demand_kw
    source = [f for f in payload.feeders if f.upstream_panel_id is None]
    if max_kw is not None and source:
        total_w = sum(f.p_demand_w or 0.0 for f in source)
        if total_w > max_kw * 1000.0:
            issues.append(
                _issue(
                    ErrorCode.PANEL_PLAN_INVALID,
                    f"Tổng Ptt {total_w / 1000.0:.2f} kW vượt công suất nguồn {max_kw:g} kW",
                    "supply",
                    context.supply.supply_profile_id,
                    check="supply_exceeded",
                    p_demand_w=total_w,
                    max_demand_kw=max_kw,
                )
            )
    return issues


def _geometry(
    payload: PanelPlanPayload,
    context: PanelDesignContext,
    geometries: Mapping[str, StoreyGeometry] | None,
) -> list[Issue]:
    issues: list[Issue] = []
    for panel in payload.panels:
        location = panel.location
        if location is None:
            issues.append(
                _issue(
                    ErrorCode.PANEL_LOCATION_INVALID,
                    f"Tủ {panel.name} chưa có vị trí",
                    "panel",
                    panel.panel_id,
                    check="location_missing",
                )
            )
            continue
        geometry = geometries.get(panel.storey_id) if geometries is not None else None
        if geometry is None:
            issues.append(
                _issue(
                    ErrorCode.GEOMETRY_MISSING,
                    f"Không có hình học tầng của tủ {panel.name}: chưa kiểm va chạm",
                    "panel",
                    panel.panel_id,
                    severity=Severity.WARNING,
                    check="storey_geometry_missing",
                )
            )
            continue
        try:
            problem = location_problem(
                context,
                panel.panel_id,
                panel.role,
                panel.storey_id,
                panel.envelope_m,
                location,
                geometry,
            )
        except PlaybookBlocked as blocked:
            issues += [
                _issue(
                    ErrorCode.PLAYBOOK_MISSING_DATA,
                    f"Playbook thiếu dữ liệu: {m.reason}",
                    m.entity_type,
                    m.entity_id,
                )
                for m in blocked.missing
            ]
            continue
        reason = problem.reason if problem else None
        if reason == "geometry_missing":
            issues.append(
                _issue(
                    ErrorCode.GEOMETRY_MISSING,
                    f"Phòng đặt tủ {panel.name} không có hình học đọc được",
                    "panel",
                    panel.panel_id,
                    severity=Severity.WARNING,
                    check=reason,
                )
            )
        elif problem is not None:
            issues.append(
                _issue(
                    ErrorCode.PANEL_LOCATION_INVALID,
                    f"Vị trí tủ {panel.name} không hợp lệ: {problem.message}",
                    "panel",
                    panel.panel_id,
                    check=reason,
                    shortfall_m=problem.shortfall_m,
                    space_id=location.space_id,
                    host_id=location.host_id,
                )
            )
    return issues


def validate_panel_plan(
    payload: PanelPlanPayload,
    context: PanelDesignContext,
    geometries: Mapping[str, StoreyGeometry] | None = None,
    previous: PanelPlanPayload | None = None,
) -> list[Issue]:
    """Chạy mọi nhóm kiểm tra; trả issue sắp xếp tất định."""
    topology = _topology(payload, context)
    topology_ok = not any(
        i.code == ErrorCode.PANEL_PLAN_INVALID.value for i in topology
    )  # STALE_SOURCE không chặn tính tải
    issues = (
        topology
        + _devices(payload, context)
        + _circuit_rules(payload, context)
        + _phases(payload, context, topology_ok)
        + _rcd(payload, context)
        + _currents(payload, context)
        + _geometry(payload, context, geometries)
        + (lock_conflicts(previous, payload) if previous is not None else [])
    )
    return sorted(
        issues,
        key=lambda i: (i.code, i.entity_type or "", i.entity_id or "", str(i.data.get("check"))),
    )
