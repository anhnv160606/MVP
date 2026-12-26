"""``design_change_sets`` và RPC ``design_save_batch`` (docs/agent-flow.md §3.3, §5.2)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from contracts.changes import DesignChangeSet
from contracts.common import SourceRefs
from database.context_store import ContextStore
from database.errors import raise_for_conflict
from database.revision_overlay import RevisionOverlay, refuse_in_overlay

log = logging.getLogger(__name__)


def _from_row(row: Mapping[str, Any], undone: bool = False) -> DesignChangeSet:
    return DesignChangeSet(
        change_set_id=str(row["id"]),
        project_id=str(row["project_id"]),
        actor=row["actor"],
        basis=row["basis"],
        request_message_id=row.get("request_message_id"),
        request_quote=row.get("request_quote"),
        versions=row["versions"],
        changes=row["changes"],
        undo_of=None if row.get("undo_of") is None else str(row["undo_of"]),
        proposal_id=None if row.get("proposal_id") is None else str(row["proposal_id"]),
        undone=undone,
        created_at=None if row.get("created_at") is None else str(row["created_at"]),
    )


class ChangeSetStore:
    def __init__(self, client: Any):
        self.client = client

    def save_batch(
        self, layer: RevisionOverlay, change_set: DesignChangeSet, base: Mapping[str, Any]
    ) -> DesignChangeSet:
        """Lưu mọi revision của lớp tạm và dòng thay đổi trong một transaction."""
        project_id = layer.project_id
        refuse_in_overlay(project_id, "Lưu cả đợt")
        contexts = ContextStore(self.client)
        for (stage, context_id), row in layer.contexts.items():
            # Ghi trước, idempotent; đợt bị từ chối thì chỉ thừa một context không ai tham chiếu.
            refs = SourceRefs.model_validate(row["source_refs"])
            contexts.register(project_id, stage, context_id, row["snapshot"], refs)
        data = change_set.model_dump(mode="json")
        result = raise_for_conflict(
            self.client.rpc(
                "design_save_batch",
                {
                    "p_project_id": project_id,
                    "p_base": dict(base),
                    "p_items": layer.items,
                    "p_change_set": {
                        "id": data["change_set_id"],
                        **{
                            key: data[key]
                            for key in (
                                "actor",
                                "basis",
                                "request_message_id",
                                "request_quote",
                                "versions",
                                "changes",
                                "undo_of",
                                "proposal_id",
                            )
                        },
                    },
                },
            )
            .execute()
            .data,
            "Lưu cả đợt",
        )
        log.info(
            "design batch saved",
            extra={
                "project_id": project_id,
                "status": result["status"],
                "stages": [str(s) for s in layer.stages],
                "changes": len(change_set.changes),
            },
        )
        return _from_row(result["change_set"])

    def get(self, project_id: str, change_set_id: str) -> DesignChangeSet | None:
        rows = (
            self.client.table("design_change_sets")
            .select("*")
            .eq("project_id", project_id)
            .eq("id", change_set_id)
            .limit(1)
            .execute()
            .data
        )
        if not rows:
            return None
        return _from_row(rows[0], undone=bool(self._undone(project_id) & {change_set_id}))

    def list(self, project_id: str, limit: int = 50) -> list[DesignChangeSet]:
        """Đợt thay đổi gần nhất trước."""
        rows = (
            self.client.table("design_change_sets")
            .select("*")
            .eq("project_id", project_id)
            .order("seq", desc=True)
            .limit(limit)
            .execute()
            .data
            or []
        )
        undone = self._undone(project_id) if rows else set()
        return [_from_row(row, undone=str(row["id"]) in undone) for row in rows]

    def _undone(self, project_id: str) -> set[str]:
        rows = (
            self.client.table("design_change_sets")
            .select("undo_of")
            .eq("project_id", project_id)
            .execute()
            .data
            or []
        )
        return {str(r["undo_of"]) for r in rows if r.get("undo_of") is not None}
