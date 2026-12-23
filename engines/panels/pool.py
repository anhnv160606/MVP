"""Thiết bị cần chia mạch và phần kỹ sư đã thêm/khóa phải giữ (§11.1 bước 2, M20). Engine thuần."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel

from contracts.common import EntityMeta, ErrorCode
from contracts.panels import (
    Circuit,
    Feeder,
    LoadDevice,
    Panel,
    PanelDesignContext,
    PanelEngineNote,
    PanelPlanPayload,
    RcdGroup,
)

E = TypeVar("E", bound=BaseModel)


def is_kept(meta: EntityMeta) -> bool:
    return meta.origin == "engineer" or bool(meta.locked_fields)


@dataclass
class Pool:
    devices: list[LoadDevice]  # thiết bị cần cấp điện còn phải chia mạch
    main: Panel
    baseline: (
        PanelPlanPayload  # bản trước sau khi rút thiết bị không còn tồn tại; dùng để kiểm khóa
    )
    panels: list[Panel] = field(default_factory=list)  # tủ phải giữ, không gồm tủ tổng
    feeders: list[Feeder] = field(default_factory=list)
    circuits: list[Circuit] = field(default_factory=list)
    rcd_groups: list[RcdGroup] = field(default_factory=list)
    notes: list[PanelEngineNote] = field(default_factory=list)


def main_panel(payload: PanelPlanPayload | None) -> Panel | None:
    """Tủ tổng kỹ sư hoặc host AI đã đặt (vị trí bị khóa); tủ do engine cũ đặt không tính."""
    for panel in payload.panels if payload else []:
        placed = any(f.split(".")[0] == "location" for f in panel.meta.locked_fields)
        if panel.role == "main" and panel.location is not None and placed:
            return panel
    return None


def _drop_lost_panels(
    context: PanelDesignContext, previous: PanelPlanPayload
) -> tuple[PanelPlanPayload, list[PanelEngineNote]]:
    """Tủ ở tầng không còn trong model bị bỏ; mạch và nhóm RCD của nó chuyển về tủ tổng."""
    storeys = {s.storey_id for s in context.storeys}
    lost = {p.panel_id: p for p in previous.panels if p.storey_id not in storeys}
    main = next(p for p in previous.panels if p.role == "main")
    lost.pop(main.panel_id, None)
    if not lost:
        return previous, []
    move = {"panel_id": main.panel_id}
    payload = previous.model_copy(
        update={
            "panels": [p for p in previous.panels if p.panel_id not in lost],
            "feeders": [
                f
                for f in previous.feeders
                if f.downstream_panel_id not in lost and f.upstream_panel_id not in lost
            ],
            "circuits": [
                c.model_copy(update=move) if c.panel_id in lost else c for c in previous.circuits
            ],
            "rcd_groups": [
                g.model_copy(update=move) if g.panel_id in lost else g for g in previous.rcd_groups
            ],
        }
    )
    return payload, [
        PanelEngineNote(
            code=ErrorCode.STALE_SOURCE,
            entity_type="plan",
            message=f"Tủ {p.name} ở tầng không còn trong model nên đã bỏ; mạch giữ lại về tủ tổng",
        )
        for p in lost.values()
        if is_kept(p.meta)
    ]


def load_pool(context: PanelDesignContext, previous: PanelPlanPayload) -> Pool:
    main = main_panel(previous)
    if main is None:
        raise ValueError("Bản nháp chưa có tủ tổng do kỹ sư đặt")
    known = {d.device_id for d in context.devices}
    notes: list[PanelEngineNote] = []
    circuits = []
    for circuit in previous.circuits:
        gone = [i for i in circuit.device_ids if i not in known]
        if gone:
            circuit = circuit.model_copy(
                update={"device_ids": [i for i in circuit.device_ids if i in known]}
            )
            if is_kept(circuit.meta):
                notes.append(
                    PanelEngineNote(
                        code=ErrorCode.STALE_SOURCE,
                        entity_type="circuit",
                        entity_id=circuit.circuit_id,
                        message=(
                            f"Mạch {circuit.name} kỹ sư đã khóa có {len(gone)} thiết bị không còn "
                            "trong bố trí mới; đã rút khỏi mạch"
                        ),
                    )
                )
        circuits.append(circuit)
    previous, lost = _drop_lost_panels(context, previous.model_copy(update={"circuits": circuits}))
    notes += lost
    circuits = previous.circuits
    baseline = previous

    by_id = {c.circuit_id: c for c in circuits}
    groups = [
        g
        for g in previous.rcd_groups
        if is_kept(g.meta)
        or any("rcd_group_id" in by_id[i].meta.locked_fields for i in g.circuit_ids if i in by_id)
    ]
    in_group = {i for g in groups for i in g.circuit_ids}
    kept_circuits = [c for c in circuits if is_kept(c.meta) or c.circuit_id in in_group]

    feeders = [f for f in previous.feeders if is_kept(f.meta)]
    needed = {c.panel_id for c in kept_circuits} | {g.panel_id for g in groups}
    for feeder in feeders:
        needed |= {feeder.downstream_panel_id, feeder.upstream_panel_id or main.panel_id}
    panels = [
        p
        for p in previous.panels
        if p.panel_id != main.panel_id and (is_kept(p.meta) or p.panel_id in needed)
    ]
    taken = {i for c in kept_circuits for i in c.device_ids}
    return Pool(
        devices=sorted(
            (d for d in context.devices if d.requires_supply and d.device_id not in taken),
            key=lambda d: d.device_id,
        ),
        main=main,
        baseline=baseline,
        panels=sorted(panels, key=lambda p: p.panel_id),
        feeders=feeders,
        circuits=kept_circuits,
        rcd_groups=groups,
        notes=notes,
    )


def reapply_locks(previous: Mapping[str, E], entities: list[E], id_field: str) -> list[E]:
    """Đặt lại giá trị mọi trường đã khóa, để lượt chạy lại không bao giờ sinh ``LOCK_CONFLICT``."""
    result = []
    for entity in entities:
        before = previous.get(str(getattr(entity, id_field)))
        locked = before.meta.locked_fields if before is not None else []  # type: ignore[attr-defined]
        if before is None or not locked:
            result.append(entity)
            continue
        old, new = before.model_dump(mode="json"), entity.model_dump(mode="json")
        for path in sorted(locked):
            _copy_path(old, new, path.split("."))
        result.append(type(entity).model_validate(new))
    return result


def _copy_path(old: Any, new: Any, parts: list[str]) -> None:
    for part in parts[:-1]:
        if not isinstance(old, dict) or not isinstance(new, dict):
            return
        old, new = old.get(part), new.get(part)
    if isinstance(old, dict) and isinstance(new, dict) and parts[-1] in old:
        new[parts[-1]] = old[parts[-1]]
