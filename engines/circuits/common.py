"""Tiện ích dùng chung cho engine mạch Phase 2 (tham số playbook, id tất định, meta)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from contracts.common import EntityMeta, MissingData, canonical_hash
from contracts.panels import PanelDesignContext
from contracts.playbook import DesignParameter

CIRCUIT_NAMESPACE = uuid.UUID("0b7c1e52-3d84-5a19-9f6e-7c2a4d8b1e35")

SPARE_PER_PANEL = "SO_MACH_DU_PHONG_MOI_TU"
MAX_PHASE_UNBALANCE_PCT = "LECH_PHA_MAX_PCT"
MAX_CIRCUITS_PER_RCCB = "SO_MACH_TOI_DA_MOI_RCCB"
SIMULTANEITY_STOREY = "HE_SO_DONG_THOI_TU_TANG"
SIMULTANEITY_MAIN = "HE_SO_DONG_THOI_TU_TONG"


class PlaybookBlocked(Exception):
    """Thiếu dữ liệu playbook chặn bước tính; kèm ``missing_data``."""

    def __init__(self, missing: list[MissingData]):
        super().__init__("; ".join(f"{m.field}: {m.reason}" for m in missing))
        self.missing = missing


def num_parameter(parameters: Sequence[DesignParameter], code: str) -> float | None:
    for parameter in parameters:
        if parameter.code == code and parameter.value_num is not None:
            return parameter.value_num
    return None


def missing_parameter(code: str, reason: str) -> MissingData:
    return MissingData(
        entity_type="design_parameter",
        entity_id=code,
        field="value_num",
        source="playbook",
        reason=reason,
    )


def stable_id(project_id: str, kind: str, key: str) -> str:
    return str(uuid.uuid5(CIRCUIT_NAMESPACE, f"{project_id}:{kind}:{key}"))


def rule_meta(context: PanelDesignContext, kind: str, key: str, ids: Iterable[str]) -> EntityMeta:
    fingerprint = canonical_hash(
        {
            "kind": kind,
            "key": key,
            "playbook_revision": context.source_refs.playbook_revision,
            "model_revision": context.source_refs.model_revision,
            "ids": sorted(ids),
        }
    )
    return EntityMeta(origin="rule", inputs_fingerprint=fingerprint, updated_in_version=1)


def is_locked(meta: EntityMeta, field: str) -> bool:
    return field in meta.locked_fields
