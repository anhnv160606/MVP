"""Thuật toán đối soát ``reconcile(stage)`` (docs/architecture.md §5.4).

Khung chung (``classify``) dùng cho mọi stage; ``reconcile_panels`` hiện thực cho stage ``panels``:

1. ``ChangeSet`` devices: context cũ (đã ghim cho revision panels đã duyệt) → context mới.
2. Mỗi thực thể của bản đã duyệt: fingerprint mới bằng ``meta.inputs_fingerprint`` (hoặc bằng
   fingerprint tính trên context cũ — tương thích meta cũ) → **giữ nguyên**; khác và không khóa →
   **tính lại** bằng engine (``origin="reconcile"``); khác và có khóa → giữ trường khóa, tính lại
   phần còn lại; vi phạm ràng buộc (mạch khóa ``device_ids`` chứa device đã xóa) → issue
   ``LOCK_CONFLICT`` mức ``error``.
3. Device mới (hoặc đổi nhóm mạch) chưa có mạch → ``unassigned`` (Agent gán ở bước sau).
4. Mạch / nhóm RCD rỗng vì device bị xóa → xóa, ghi lý do.

Cân pha và gom lại RCD cho tủ bị ảnh hưởng do tầng tool thực hiện khi lưu draft.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from pydantic import JsonValue

from contracts.common import EntityMeta, ErrorCode, Issue, Severity, Stage
from contracts.panels import Circuit, LoadDevice, PanelDesignContext, PanelPlanPayload, RcdGroup
from contracts.reconcile import ChangeSet, ReconcileEntity, ReconcileReport, ReconcileStatus
from engines.circuits.currents import circuit_currents
from engines.reconcile.changeset import device_changeset
from engines.reconcile.fingerprint import (
    circuit_inputs,
    feeder_inputs,
    fingerprint,
    panel_inputs,
    rcd_group_inputs,
)

Decision = Literal["unchanged", "recompute", "recompute_locked"]


def classify(meta: EntityMeta, fp_new: str, fp_old: str | None = None) -> Decision:
    """Bước 3 §5.4 — dùng chung mọi stage."""
    if fp_new == meta.inputs_fingerprint or (fp_old is not None and fp_new == fp_old):
        return "unchanged"
    return "recompute_locked" if meta.locked_fields else "recompute"


def _locked(meta: EntityMeta, path: str) -> bool:
    return any(
        lock == path or lock.startswith(path + ".") or path.startswith(lock + ".")
        for lock in meta.locked_fields
    )


def _reconciled(meta: EntityMeta, note: str) -> EntityMeta:
    origin = meta.origin if meta.locked_fields else "reconcile"
    return meta.model_copy(update={"origin": origin, "notes": [*meta.notes, note][-5:]})


def _lock_issue(message: str, entity_type: str, entity_id: str, **data: JsonValue) -> Issue:
    return Issue(
        code=ErrorCode.LOCK_CONFLICT,
        severity=Severity.ERROR,
        message=message,
        entity_type=entity_type,
        entity_id=entity_id,
        data=dict(data),
    )


@dataclass
class PanelReconcile:
    payload: PanelPlanPayload
    report: ReconcileReport
    affected_panel_ids: set[str] = field(default_factory=set)
    removed_reasons: dict[tuple[str, str], str] = field(default_factory=dict)


def reconcile_panels(
    previous: PanelPlanPayload,
    old_context: PanelDesignContext,
    new_context: PanelDesignContext,
    changeset: ChangeSet | None = None,
) -> PanelReconcile:
    changes = changeset or device_changeset(old_context.devices, new_context.devices)
    old_dev: Mapping[str, LoadDevice] = {d.device_id: d for d in old_context.devices}
    new_dev: Mapping[str, LoadDevice] = {d.device_id: d for d in new_context.devices}
    entities: list[ReconcileEntity] = []
    issues: list[Issue] = []
    removed: dict[tuple[str, str], str] = {}
    affected_panels: set[str] = set()
    requeue: set[str] = set()

    def mark(
        entity_type: str, entity_id: str, status: ReconcileStatus, reason: str | None = None
    ) -> None:
        entities.append(
            ReconcileEntity(
                entity_type=entity_type, entity_id=entity_id, status=status, reason=reason
            )
        )

    # --- mạch --------------------------------------------------------------------------------
    circuits: list[Circuit] = []
    for circuit in previous.circuits:
        fp_new = fingerprint(circuit_inputs(circuit, new_dev))
        fp_old = fingerprint(circuit_inputs(circuit, old_dev))
        decision = classify(circuit.meta, fp_new, fp_old)
        if decision == "unchanged":
            circuits.append(circuit)
            mark("circuit", circuit.circuit_id, "unchanged")
            continue
        gone = [i for i in circuit.device_ids if i not in new_dev]
        regrouped = [
            i
            for i in circuit.device_ids
            if i in new_dev
            and new_dev[i].requires_supply
            and new_dev[i].circuit_group not in (None, circuit.circuit_group)
        ]
        affected_panels.add(circuit.panel_id)
        if _locked(circuit.meta, "device_ids"):
            if gone:
                issues.append(
                    _lock_issue(
                        f"Mạch {circuit.name} có device_ids đã khóa nhưng chứa thiết bị đã bị xóa "
                        f"({', '.join(gone)}); kỹ sư phải xử lý trước khi duyệt",
                        "circuit",
                        circuit.circuit_id,
                        removed_device_ids=list(gone),
                        locked_fields=list(circuit.meta.locked_fields),
                    )
                )
                circuits.append(circuit)
                mark(
                    "circuit",
                    circuit.circuit_id,
                    "lock_conflict",
                    "device_ids khóa chứa device đã xóa",
                )
                continue
            device_ids = list(circuit.device_ids)
        else:
            requeue |= set(regrouped)
            device_ids = [i for i in circuit.device_ids if i not in gone and i not in regrouped]
        has_load = any(new_dev[i].requires_supply for i in device_ids if i in new_dev)
        if not has_load and circuit.kind != "spare":
            if circuit.meta.locked_fields:
                issues.append(
                    _lock_issue(
                        f"Mạch {circuit.name} có trường đã khóa nhưng không còn thiết bị",
                        "circuit",
                        circuit.circuit_id,
                        locked_fields=list(circuit.meta.locked_fields),
                    )
                )
                circuits.append(circuit.model_copy(update={"device_ids": device_ids}))
                mark("circuit", circuit.circuit_id, "lock_conflict", "mạch khóa không còn thiết bị")
                continue
            reason = "Mọi thiết bị của mạch đã bị xóa hoặc chuyển nhóm"
            removed[("circuits", circuit.circuit_id)] = reason
            mark("circuit", circuit.circuit_id, "removed", reason)
            continue
        updated, _ = circuit_currents(
            new_context, circuit.model_copy(update={"device_ids": device_ids})
        )
        updated = updated.model_copy(
            update={"meta": _reconciled(circuit.meta, "Đối soát: đầu vào thiết bị thay đổi")}
        )
        circuits.append(updated)
        mark("circuit", circuit.circuit_id, "affected", "đầu vào thiết bị thay đổi")

    kept_circuits = {c.circuit_id for c in circuits}

    # --- nhóm RCD ----------------------------------------------------------------------------
    groups: list[RcdGroup] = []
    for group in previous.rcd_groups:
        ids = [i for i in group.circuit_ids if i in kept_circuits]
        if not ids:
            if group.meta.locked_fields:
                issues.append(
                    _lock_issue(
                        f"Nhóm RCD {group.name} có trường đã khóa nhưng mọi mạch đã bị xóa",
                        "rcd_group",
                        group.rcd_group_id,
                    )
                )
                groups.append(group)
                mark("rcd_group", group.rcd_group_id, "lock_conflict")
                continue
            reason = "Mọi mạch của nhóm đã bị xóa"
            removed[("rcd_groups", group.rcd_group_id)] = reason
            mark("rcd_group", group.rcd_group_id, "removed", reason)
            affected_panels.add(group.panel_id)
            continue
        candidate = group.model_copy(update={"circuit_ids": ids})
        fp_new = fingerprint(rcd_group_inputs(candidate, circuits, new_dev))
        fp_old = fingerprint(rcd_group_inputs(group, previous.circuits, old_dev))
        if classify(group.meta, fp_new, fp_old) == "unchanged":
            groups.append(group)
            mark("rcd_group", group.rcd_group_id, "unchanged")
            continue
        groups.append(
            candidate.model_copy(
                update={"meta": _reconciled(group.meta, "Đối soát: mạch thay đổi")}
            )
        )
        affected_panels.add(group.panel_id)
        mark("rcd_group", group.rcd_group_id, "affected", "mạch trong nhóm thay đổi")
    group_ids = {g.rcd_group_id for g in groups}
    circuits = [
        c
        if c.rcd_group_id is None or c.rcd_group_id in group_ids
        else c.model_copy(update={"rcd_group_id": None})
        for c in circuits
    ]

    # --- feeder: đầu vào là Ptt/pha của mọi mạch phía dưới. Tủ có mạch đổi đã nằm trong
    # ``affected_panels``; tủ phía trên không có mạch đổi nên không cân pha hay gom RCD lại.
    for feeder in previous.feeders:
        fp_new = fingerprint(feeder_inputs(feeder, circuits, previous.feeders))
        fp_old = fingerprint(feeder_inputs(feeder, previous.circuits, previous.feeders))
        if classify(feeder.meta, fp_new, fp_old) == "unchanged":
            mark("feeder", feeder.feeder_id, "unchanged")
        else:
            mark("feeder", feeder.feeder_id, "affected", "tải phía dưới thay đổi")

    # --- vị trí tủ: tâm tải ----------------------------------------------------------------
    model_new = new_context.source_refs.model_revision
    model_old = old_context.source_refs.model_revision
    for panel in previous.panels:
        fp_new = fingerprint(panel_inputs(panel, circuits, new_dev, model_new))
        fp_old = fingerprint(panel_inputs(panel, previous.circuits, old_dev, model_old))
        if classify(panel.meta, fp_new, fp_old) == "unchanged":
            mark("panel", panel.panel_id, "unchanged")
            continue
        mark("panel", panel.panel_id, "affected", "tâm tải thay đổi; giữ vị trí, cần xem lại")
        if panel.location is not None and not _locked(panel.meta, "location"):
            issues.append(
                Issue(
                    code=ErrorCode.STALE_SOURCE,
                    severity=Severity.WARNING,
                    message=f"Tâm tải của tủ {panel.name} thay đổi sau đối soát; xem lại vị trí tủ",
                    entity_type="panel",
                    entity_id=panel.panel_id,
                    data={"check": "reconcile_load_center"},
                )
            )

    # --- thiết bị chưa có mạch ----------------------------------------------------------------
    assigned = {i for c in circuits for i in c.device_ids}
    unassigned = sorted(
        d.device_id
        for d in new_context.devices
        if d.requires_supply and d.device_id not in assigned
    )
    for device_id in unassigned:
        mark(
            "device",
            device_id,
            "new",
            "đổi nhóm mạch" if device_id in requeue else "thiết bị mới chưa gán mạch",
        )

    payload = previous.model_copy(
        update={
            "context_id": new_context.context_id,
            "circuits": circuits,
            "rcd_groups": groups,
            "unassigned_device_ids": unassigned,
        }
    )
    report = ReconcileReport(
        stage=Stage.PANELS,
        changeset=changes,
        entities=entities,
        unassigned_ids=unassigned,
        issues=issues,
    )
    valid = {p.panel_id for p in previous.panels}
    return PanelReconcile(payload, report, affected_panels & valid, removed)
