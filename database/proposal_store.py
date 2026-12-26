"""``change_proposals`` (docs/agent-flow.md §5.4): đề xuất do engine tìm, kỹ sư quyết định.

``candidate`` không sửa được sau khi ghi; trạng thái chỉ đi xuôi (trigger DB). Đồng ý được đánh dấu trong
RPC ``design_save_batch`` cùng lúc với bản nháp, không qua ``decide``.

Dòng cũ (trước M42) chỉ có lời văn: đã chấp nhận thì ``suggested_actions`` vẫn là ý kiến cho lượt chạy kế
của stage đích, ``consumed_run_id``/``consumed_at`` đánh dấu lượt đã dùng (chỉ đặt một lần).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from contracts.common import ErrorCode, Stage
from contracts.proposals import Proposal, ProposalCandidate, ProposalStatus
from database.errors import StoreConflict

OPEN_STATUSES = ("found", "pending")


def to_proposal(row: Mapping[str, Any]) -> Proposal:
    return Proposal.model_validate(
        {
            **row["candidate"],
            "proposal_id": str(row["id"]),
            "status": row["status"],
            "explanation": row.get("explanation"),
            "replaced_by": None if row.get("replaced_by") is None else str(row["replaced_by"]),
            "created_at": None if row.get("created_at") is None else str(row["created_at"]),
        }
    )


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ProposalStore:
    def __init__(self, client: Any):
        self.client = client

    def add(self, project_id: str, candidate: ProposalCandidate, *, created_by: str) -> Proposal:
        """Ghi một phương án ở trạng thái ``found`` (chưa hiện cho kỹ sư)."""
        reason = candidate.problem.message
        rows = (
            self.client.table("change_proposals")
            .insert(
                {
                    "project_id": project_id,
                    "created_by": created_by,
                    "source_stage": str(candidate.target_stage),
                    "target_stage": str(candidate.target_stage),
                    "reason": reason[:1000].ljust(10, "."),
                    "evidence": [candidate.problem.model_dump(mode="json")],
                    "suggested_actions": [candidate.summary],
                    "status": "found",
                    "candidate": candidate.model_dump(mode="json"),
                    "situation_hash": candidate.situation_hash,
                }
            )
            .execute()
            .data
        )
        return to_proposal(rows[0])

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
        """Mọi dòng của project (kể cả ghi chú cũ), cũ nhất trước."""
        query = self.client.table("change_proposals").select("*").eq("project_id", project_id)
        if status is not None:
            query = query.eq("status", status)
        if target_stage is not None:
            query = query.eq("target_stage", str(target_stage))
        rows = query.order("created_at").execute().data
        return [dict(row) for row in rows or []]

    def proposals(
        self, project_id: str, statuses: Sequence[ProposalStatus] = ("pending",)
    ) -> list[Proposal]:
        """Đề xuất có phương án, cũ nhất trước."""
        rows = (
            self.client.table("change_proposals")
            .select("*")
            .eq("project_id", project_id)
            .in_("status", list(statuses))
            .order("created_at")
            .execute()
            .data
        )
        return [to_proposal(row) for row in rows or [] if row.get("candidate") is not None]

    def find(self, project_id: str, proposal_id: str) -> Proposal:
        row = self.get(project_id, proposal_id)
        if row.get("candidate") is None:
            raise KeyError(proposal_id)
        return to_proposal(row)

    def present(self, project_id: str, proposal_id: str, explanation: str | None) -> Proposal:
        """``found`` → ``pending``: hiện thẻ cho kỹ sư."""
        return self._move(
            project_id, proposal_id, "found", {"status": "pending", "explanation": explanation}
        )

    def decide(
        self,
        project_id: str,
        proposal_id: str,
        status: ProposalStatus,
        *,
        replaced_by: str | None = None,
    ) -> Proposal:
        """Đóng thẻ đang chờ: ``kept``, ``replaced`` hoặc ``outdated``."""
        if status not in ("kept", "replaced", "outdated"):
            raise ValueError(f"status không hợp lệ: {status}")
        values = {"status": status, "decided_at": _now(), "replaced_by": replaced_by}
        return self._move(project_id, proposal_id, "pending", values)

    def drop_found(self, project_id: str) -> None:
        """Phương án của lần tìm trước mà chưa đưa ra thì bỏ khi tìm lại."""
        (
            self.client.table("change_proposals")
            .update({"status": "outdated", "decided_at": _now()})
            .eq("project_id", project_id)
            .eq("status", "found")
            .execute()
        )

    def _move(
        self, project_id: str, proposal_id: str, expected: str, values: Mapping[str, Any]
    ) -> Proposal:
        rows = (
            self.client.table("change_proposals")
            .update(dict(values))
            .eq("project_id", project_id)
            .eq("id", proposal_id)
            .eq("status", expected)
            .execute()
            .data
        )
        if not rows:
            raise not_pending(proposal_id)
        return to_proposal(rows[0])

    def pending_feedback(self, project_id: str, stage: Stage) -> list[dict[str, Any]]:
        """Dòng cũ ``accepted`` nhắm ``stage`` chưa được lượt chạy nào dùng làm feedback."""
        rows = (
            self.client.table("change_proposals")
            .select("*")
            .eq("project_id", project_id)
            .eq("target_stage", str(stage))
            .eq("status", "accepted")
            .is_("candidate", "null")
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


def not_pending(proposal_id: str) -> StoreConflict:
    return StoreConflict(
        ErrorCode.INVALID_TRANSITION,
        "Đề xuất không còn chờ quyết định",
        {"reason": "proposal_not_pending", "proposal_id": proposal_id},
    )
