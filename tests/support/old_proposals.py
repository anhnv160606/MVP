"""Đề xuất kiểu cũ (trước M42): chỉ có lời văn, đã được kỹ sư chấp nhận."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def accepted_text(
    client: Any, project_id: str, source: str, target: str, reason: str, actions: list[str]
) -> dict[str, Any]:
    row = {
        "project_id": project_id,
        "created_by": "agent",
        "source_stage": source,
        "target_stage": target,
        "reason": reason,
        "evidence": [],
        "suggested_actions": actions,
        "status": "accepted",
        "decided_at": datetime.now(UTC).isoformat(),
    }
    return dict(client.table("change_proposals").insert(row).execute().data[0])
