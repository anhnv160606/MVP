"""Tiện ích dùng chung cho engine sizing: tra playbook, id tất định, meta."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from contracts.common import EntityMeta, ErrorCode, Issue, Severity, canonical_hash
from contracts.sizing import SizingWorkspace

SIZING_NAMESPACE = uuid.UUID("5e2b8c4a-7d1f-5a93-b6e0-3c9d1f7a2e48")

MAX_ITERATIONS = "SO_VONG_LAP_TOI_DA"
DEFAULT_REACTANCE = "LAMBDA_MAC_DINH_OHM_M"


def sizing_id(owner_type: str, owner_id: str) -> str:
    return str(uuid.uuid5(SIZING_NAMESPACE, f"line:{owner_type}:{owner_id}"))


def protective_device_id(owner_type: str, owner_id: str) -> str:
    return str(uuid.uuid5(SIZING_NAMESPACE, f"protection:{owner_type}:{owner_id}"))


def sizing_meta(
    ws: SizingWorkspace, kind: str, key: str, inputs: Any, notes: Iterable[str] = ()
) -> EntityMeta:
    fingerprint = canonical_hash(
        {
            "kind": kind,
            "key": key,
            "playbook_revision": ws.playbook.playbook_revision,
            "routing_graph_revision": ws.routing.routing_graph_revision,
            "inputs": inputs,
        }
    )
    return EntityMeta(
        origin="rule", inputs_fingerprint=fingerprint, updated_in_version=1, notes=list(notes)
    )


def missing(
    message: str,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    data: Mapping[str, Any] | None = None,
) -> Issue:
    return Issue(
        code=ErrorCode.PLAYBOOK_MISSING_DATA,
        severity=Severity.ERROR,
        message=message,
        entity_type=entity_type,
        entity_id=entity_id,
        data=dict(data or {}),
    )


def as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]
