"""Đối soát stage ``sizing`` (docs/agent-flow.md §4.1, §4.2): chỉ chọn lại cáp/CB cho tuyến bị ảnh hưởng.

1. Đầu vào của chính tuyến đổi (Ib, số pha, loại thiết bị, chiều dài, cách lắp đặt không kể số mạch đi
   chung) hoặc tuyến mới → chọn lại, giữ trường khóa.
2. Tuyến khác giữ cáp và CB, cập nhật điều kiện lắp đặt rồi **kiểm lại**. Quá tải, sụt áp, ngắn mạch hay
   quy tắc mạch không còn đạt → cũng chọn lại, kèm lý do (đi chung ống/máng, hoặc feeder phía trên đổi).
3. Mạch đã chọn lại mà vẫn sụt áp thì mở thêm feeder phía trên. Mỗi tuyến vào danh sách một lần nên dừng.

Sụt áp, ngắn mạch, RCD, vỏ tủ, ống/máng luôn tính cho cả hệ thống (``run_sizing``). Hàm thuần.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from contracts.common import RevisionRef, Stage
from contracts.reconcile import ReconcileEntity, ReconcileReport
from contracts.sizing import InstallationCondition, LineSizing, SizingWorkspace
from engines.reconcile.changeset import entity_changeset
from engines.sizing.cable import Owner, apply_locked, line_owners
from engines.sizing.installation import assign_installation
from engines.sizing.network import Network
from engines.sizing.protection import protection_candidates
from engines.sizing.runner import SizingLoopResult, run_sizing

TOL = 1e-6
_CHOICES = ("cable", "protection")

NEW = "tuyến mới"
OWN_INPUT = "đầu vào của tuyến thay đổi"
SHARED = "đổi do đi chung ống/máng"
UPSTREAM = "đổi do feeder phía trên thay đổi"
RULE = "không còn đúng quy tắc mạch"
SELECTIVITY = "CB đầu feeder đổi theo điều kiện chọn lọc"
STILL_FAILING = "kiểm tra không đạt, chọn lại"
FEEDER_FOR_CIRCUIT = "tăng feeder để mạch phía sau đạt sụt áp"


@dataclass(frozen=True)
class SizingReconcile:
    result: SizingLoopResult
    report: ReconcileReport


def _own_inputs(condition: InstallationCondition) -> tuple[object, ...]:
    """Điều kiện lắp đặt do chính tuyến quyết định, không kể số mạch đi chung."""
    return (condition.method, condition.ambient_c, condition.k_temperature, condition.insulation)


def _own_change(
    owner: Owner, line: LineSizing, length_m: float, now: InstallationCondition
) -> bool:
    return (
        owner.ib_a is None
        or abs(owner.ib_a - line.ib_a) > TOL
        or len(owner.phases) != len(line.phases)
        or line.protection.kind not in owner.kinds
        or abs(length_m - line.length_m) > TOL
        or _own_inputs(now) != _own_inputs(line.installation)
    )


def _rule_ok(ws: SizingWorkspace, owner: Owner, line: LineSizing) -> bool:
    rule = owner.rule
    if rule is None:
        return owner.owner_type == "feeder"
    allowed = protection_candidates(ws.playbook.catalog, owner.kinds, len(owner.phases), rule)
    return (
        line.cable.phase_mm2 + TOL >= rule.min_phase_mm2
        and line.protection.in_a + TOL >= (rule.min_in_a or 0.0)
        and any(catalog_id == line.protection.catalog_id for _, _, catalog_id, _, _ in allowed)
    )


def recheck_line(
    ws: SizingWorkspace,
    owner: Owner,
    line: LineSizing,
    route_id: str,
    condition: InstallationCondition,
) -> LineSizing:
    """Giữ cáp và CB của ``line``, tính lại quá tải với điều kiện lắp đặt mới."""
    frozen = line.model_copy(
        update={"meta": line.meta.model_copy(update={"locked_fields": list(_CHOICES)})}
    )
    moved = line.model_copy(
        update={"route_id": route_id, "installation": condition, "phases": list(owner.phases)}
    )
    return apply_locked(ws, moved, frozen).model_copy(update={"meta": line.meta})


def _passes(line: LineSizing) -> bool:
    sc = line.short_circuit
    return (
        line.overload.ok
        and line.voltage_drop.ok
        and sc.breaking_ok
        and sc.disconnection_ok
        and sc.thermal_ok is not False
    )


def _view(owner: Owner, length_m: float | None) -> dict[str, object]:
    return {"ib_a": owner.ib_a, "phases": len(owner.phases), "length_m": length_m}


def reconcile_sizing(
    ws: SizingWorkspace,
    previous: Sequence[LineSizing],
    *,
    locked_cabinets: Mapping[str, str] | None = None,
    locked_containments: Mapping[str, str] | None = None,
    base: RevisionRef | None = None,
    target: RevisionRef | None = None,
) -> SizingReconcile:
    owners = {o.owner_id: o for o in line_owners(ws)}
    routes = {(r.owner_type, r.owner_id): r for r in ws.routing.routes}
    conditions = {c.route_id: c for c in assign_installation(ws)[0]}
    before = {line.owner_id: line for line in previous}

    reasons: dict[str, str] = {}  # owner_id phải chọn lại → lý do
    shared: set[str] = set()  # số mạch đi chung đổi
    kept: dict[str, LineSizing] = {}
    for owner_id, owner in owners.items():
        route = routes.get((owner.owner_type, owner_id))
        condition = conditions.get(route.route_id) if route is not None else None
        line = before.get(owner_id)
        if line is None or route is None or condition is None:
            reasons[owner_id] = NEW if line is None else OWN_INPUT
            continue
        kept[owner_id] = line  # bản cũ cũng cần cho tuyến chọn lại: giữ trường khóa
        if _own_change(owner, line, route.length_total_m, condition):
            reasons[owner_id] = OWN_INPUT
            continue
        if abs(condition.k_total - line.installation.k_total) > TOL:
            shared.add(owner_id)
        kept[owner_id] = recheck_line(ws, owner, line, route.route_id, condition)
        if not _rule_ok(ws, owner, line):
            reasons[owner_id] = RULE

    network = Network.of(ws)
    while True:
        # ``run_sizing`` hiểu danh sách trước rỗng là chạy hết; khi đó mọi tuyến đều là tuyến mới.
        result = run_sizing(
            ws,
            mode="affected_only",
            affected_owner_ids=sorted(reasons),
            previous=list(kept.values()),
            locked_cabinets=locked_cabinets,
            locked_containments=locked_containments,
        )
        more: dict[str, str] = {}
        for line in result.lines:
            if _passes(line):
                continue
            if line.owner_id not in reasons:
                if line.protection != kept[line.owner_id].protection:
                    more[line.owner_id] = SELECTIVITY
                elif line.owner_id in shared and not line.overload.ok:
                    more[line.owner_id] = SHARED
                elif any(f.feeder_id in reasons for f in network.upstream(line)):
                    more[line.owner_id] = UPSTREAM
                else:
                    more[line.owner_id] = SHARED if line.owner_id in shared else STILL_FAILING
            elif not line.voltage_drop.ok:
                for feeder in network.upstream(line):
                    if feeder.feeder_id not in reasons and feeder.feeder_id in kept:
                        more.setdefault(feeder.feeder_id, FEEDER_FOR_CIRCUIT)
        if not more:
            break
        reasons |= more

    entities = []
    for line in result.lines:
        old = before.get(line.owner_id)
        reason = reasons.get(line.owner_id)
        if old is None:
            status, reason = "new", reason or NEW
        elif reason is not None:
            status = "affected"
        elif (old.cable, old.protection) != (line.cable, line.protection):
            status, reason = "affected", SELECTIVITY
        else:
            status = "unchanged"
        entities.append(
            ReconcileEntity(
                entity_type="line",
                entity_id=line.owner_id,
                status=status,
                reason=reason,
            )
        )
    present = {line.owner_id for line in result.lines}
    entities += [
        ReconcileEntity(
            entity_type="line",
            entity_id=owner_id,
            status="removed",
            reason="tuyến không còn trong phương án" if owner_id not in owners else "chưa có tuyến",
        )
        for owner_id in sorted(set(before) - present)
    ]
    now = {
        oid: _view(o, r.length_total_m if (r := routes.get((o.owner_type, oid))) else None)
        for oid, o in owners.items()
    }
    old_view: dict[str, dict[str, object]] = {
        oid: {"ib_a": x.ib_a, "phases": len(x.phases), "length_m": x.length_m}
        for oid, x in before.items()
    }
    changes = entity_changeset(Stage.ROUTING, old_view, now, base=base, target=target)
    lines = [
        line.model_copy(update={"meta": line.meta.model_copy(update={"origin": "reconcile"})})
        if line.owner_id in reasons and not line.meta.locked_fields
        else line
        for line in result.lines
    ]
    return SizingReconcile(
        result=SizingLoopResult(**{**result.__dict__, "lines": lines}),
        report=ReconcileReport(
            stage=Stage.SIZING,
            changeset=changes,
            entities=sorted(entities, key=lambda e: (e.entity_type, e.entity_id)),
        ),
    )
