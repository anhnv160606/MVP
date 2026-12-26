"""``design_contexts``: ngữ cảnh thiết kế đã ghim theo stage (§4.2, RPC ``context_register``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import JsonValue

from contracts.common import SourceRefs, Stage
from database.errors import raise_for_conflict
from database.revision_overlay import active_overlay


class ContextStore:
    def __init__(self, client: Any):
        self.client = client

    def register(
        self,
        project_id: str,
        stage: Stage,
        context_id: str,
        snapshot: Mapping[str, JsonValue],
        source_refs: SourceRefs,
    ) -> dict[str, Any]:
        """Ghim context mới làm ``is_current`` (idempotent theo ``context_id`` + nội dung)."""
        layer = active_overlay(project_id)
        if layer is not None:
            row = {
                "project_id": project_id,
                "stage": str(stage),
                "context_id": context_id,
                "snapshot": dict(snapshot),
                "source_refs": source_refs.model_dump(mode="json"),
            }
            layer.contexts[Stage(stage), context_id] = row
            return {"status": "created", "row": row}
        return raise_for_conflict(
            self.client.rpc(
                "context_register",
                {
                    "p_project_id": project_id,
                    "p_stage": str(stage),
                    "p_context": {
                        "context_id": context_id,
                        "snapshot": dict(snapshot),
                        "source_refs": source_refs.model_dump(mode="json"),
                    },
                },
            )
            .execute()
            .data,
            "Ghim context",
        )

    def get(self, project_id: str, stage: Stage, context_id: str) -> dict[str, Any] | None:
        """Context đã ghim theo ``context_id`` (draft cũ tham chiếu context không còn current)."""
        layer = active_overlay(project_id)
        if layer is not None and (found := layer.contexts.get((Stage(stage), context_id))):
            return found
        rows = (
            self.client.table("design_contexts")
            .select("*")
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .eq("context_id", context_id)
            .limit(1)
            .execute()
            .data
        )
        return rows[0] if rows else None

    def current(self, project_id: str, stage: Stage) -> dict[str, Any] | None:
        rows = (
            self.client.table("design_contexts")
            .select("*")
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .eq("is_current", True)
            .limit(1)
            .execute()
            .data
        )
        return rows[0] if rows else None
