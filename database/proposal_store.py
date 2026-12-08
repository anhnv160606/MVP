"""``change_proposals`` (§4.2, §5.5). Proposal đã quyết định không đổi trạng thái lại (trigger DB).

Proposal ``accepted`` mang ``suggested_actions`` làm feedback cho lượt chạy kế tiếp của stage đích;
``consumed_run_id``/``consumed_at`` đánh dấu lượt chạy đã dùng feedback đó (chỉ đặt một lần).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict

DECIDED_STATUSES = frozenset({"accepted", "rejected"})


class ProposalStore:
    def __init__(self, client: Any):
        self.client = client

    def create(
        self,
        project_id: str,
        *,
        created_by: str,
        source_stage: Stage,
        target_stage: Stage,
        reason: str,
        evidence: Sequence[JsonValue],
        suggested_actions: Sequence[str],
    ) -> dict[str, Any]:
        rows = (
            self.client.table("change_proposals")
            .insert(
                {
                    "project_id": project_id,
                    "created_by": created_by,
                    "source_stage": str(source_stage),
                    "target_stage": str(target_stage),
                    "reason": reason,
                    "evidence": list(evidence),
                    "suggested_actions": list(suggested_actions),
                }
            )
            .execute()
            .data
        )
        return dict(rows[0])

    def get(self, project_id: str, proposal_id: str) -> dict[str, Any]:
        rows = (
            self.client.table("change_proposals")
            .select("*")
            .eq("project_id", project_id)
            .eq("id", proposal_id)
            .limit(1)
            .execute()
            .data
        )
        if not rows:
            raise KeyError(proposal_id)
        return dict(rows[0])

    def list(
        self,
        project_id: str,
        *,
        status: str | None = None,
        target_stage: Stage | None = None,
    ) -> list[dict[str, Any]]:
        """Proposal của project, cũ nhất trước."""
        query = self.client.table("change_proposals").select("*").eq("project_id", project_id)
        if status is not None:
            query = query.eq("status", status)
        if target_stage is not None:
            query = query.eq("target_stage", str(target_stage))
        rows = query.order("created_at").execute().data
        return [dict(row) for row in rows or []]

    def decide(self, project_id: str, proposal_id: str, status: str, decided_at: str) -> dict:
        """Chuyển ``pending`` → ``accepted``/``rejected`` (có điều kiện ``status=pending``)."""
        if status not in DECIDED_STATUSES:
            raise ValueError(f"status không hợp lệ: {status}")
        rows = (
            self.client.table("change_proposals")
            .update({"status": status, "decided_at": decided_at})
            .eq("project_id", project_id)
            .eq("id", proposal_id)
            .eq("status", "pending")
            .execute()
            .data
        )
        if not rows:
            raise StoreConflict(
                ErrorCode.INVALID_TRANSITION,
                "Proposal không còn ở trạng thái chờ",
                {"reason": "proposal_not_pending", "proposal_id": proposal_id},
            )
        return dict(rows[0])

    def pending_feedback(self, project_id: str, stage: Stage) -> list[dict[str, Any]]:
        """Proposal ``accepted`` nhắm ``stage`` chưa được lượt chạy nào dùng làm feedback."""
        rows = (
            self.client.table("change_proposals")
            .select("*")
            .eq("project_id", project_id)
            .eq("target_stage", str(stage))
            .eq("status", "accepted")
            .is_("consumed_at", "null")
            .order("decided_at")
            .execute()
            .data
        )
        return [dict(row) for row in rows or []]

    def mark_consumed(
        self, project_id: str, proposal_ids: Sequence[str], run_id: str, consumed_at: str
    ) -> int:
        """Đánh dấu feedback đã dùng (chỉ proposal ``accepted`` chưa dùng; gọi lại không đổi gì)."""
        if not proposal_ids:
            return 0
        rows = (
            self.client.table("change_proposals")
            .update({"consumed_run_id": run_id, "consumed_at": consumed_at})
            .eq("project_id", project_id)
            .in_("id", list(proposal_ids))
            .eq("status", "accepted")
            .is_("consumed_at", "null")
            .execute()
            .data
        )
        return len(rows or [])
