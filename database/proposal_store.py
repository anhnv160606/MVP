"""``change_proposals`` (§4.2, §5.5). Proposal đã quyết định không đổi trạng thái lại (trigger DB)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict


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

    def decide(self, project_id: str, proposal_id: str, status: str, decided_at: str) -> dict:
        """Chuyển ``pending`` → ``accepted``/``rejected`` (có điều kiện ``status=pending``)."""
        if status not in {"accepted", "rejected"}:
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
            raise StoreConflict(ErrorCode.INVALID_TRANSITION, "Proposal không còn ở trạng thái chờ")
        return dict(rows[0])
