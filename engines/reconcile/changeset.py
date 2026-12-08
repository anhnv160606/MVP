"""``ChangeSet`` giữa hai revision đã duyệt của stage phía trước (docs/architecture.md §5.4 bước 2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from contracts.common import RevisionRef, Stage
from contracts.panels import LoadDevice
from contracts.reconcile import ChangeSet, FieldChange


def entity_changeset(
    stage: Stage,
    old: Mapping[str, Mapping[str, Any]],
    new: Mapping[str, Mapping[str, Any]],
    *,
    base: RevisionRef | None = None,
    target: RevisionRef | None = None,
) -> ChangeSet:
    """So sánh theo id; ``modified`` kèm danh sách trường cấp một khác nhau."""
    modified = []
    for key in sorted(set(old) & set(new)):
        a, b = old[key], new[key]
        fields = sorted(f for f in set(a) | set(b) if a.get(f) != b.get(f))
        if fields:
            modified.append(FieldChange(entity_id=key, fields=fields))
    return ChangeSet(
        stage=stage,
        base=base,
        target=target,
        added=sorted(set(new) - set(old)),
        removed=sorted(set(old) - set(new)),
        modified=modified,
    )


def device_changeset(
    old: Sequence[LoadDevice],
    new: Sequence[LoadDevice],
    *,
    base: RevisionRef | None = None,
    target: RevisionRef | None = None,
) -> ChangeSet:
    return entity_changeset(
        Stage.DEVICES,
        {d.device_id: d.model_dump(mode="json") for d in old},
        {d.device_id: d.model_dump(mode="json") for d in new},
        base=base,
        target=target,
    )
