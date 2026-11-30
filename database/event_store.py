"""``pipeline_events`` và ``agent_turns`` (§4.2, §7.1, RELIABILITY §2)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import JsonValue

from contracts.common import Stage

MAX_HISTORY_TURNS = 20


class EventStore:
    def __init__(self, client: Any):
        self.client = client

    # --- pipeline_events ---------------------------------------------------

    def append(
        self,
        project_id: str,
        run_id: str,
        seq: int,
        type: str,
        payload: Mapping[str, JsonValue] | None = None,
    ) -> None:
        self.client.table("pipeline_events").insert(
            {
                "project_id": project_id,
                "run_id": run_id,
                "seq": seq,
                "type": type,
                "payload": dict(payload or {}),
            }
        ).execute()

    def events(self, project_id: str, run_id: str) -> list[dict[str, Any]]:
        return list(
            self.client.table("pipeline_events")
            .select("*")
            .eq("project_id", project_id)
            .eq("run_id", run_id)
            .order("seq")
            .execute()
            .data
            or []
        )

    # --- agent_turns -------------------------------------------------------

    def append_turn(self, project_id: str, stage: Stage, role: str, content: str) -> None:
        if role not in {"user", "assistant"}:
            raise ValueError("Chỉ lưu lượt hội thoại đã hoàn tất (user/assistant)")
        self.client.table("agent_turns").insert(
            {"project_id": project_id, "stage": str(stage), "role": role, "content": content}
        ).execute()

    def turns(
        self, project_id: str, stage: Stage, limit: int = MAX_HISTORY_TURNS
    ) -> list[dict[str, str]]:
        """Tối đa ``limit`` lượt gần nhất của **cùng stage**, thứ tự cũ → mới."""
        rows = (
            self.client.table("agent_turns")
            .select("id,role,content")
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .order("id", desc=True)
            .limit(min(limit, MAX_HISTORY_TURNS))
            .execute()
            .data
            or []
        )
        return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]
