"""``design_approvals`` và RPC ``design_finalize``, ``design_finalize_done`` (docs/agent-flow.md §3.4)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from contracts.approval import BundleItem, DesignApproval
from contracts.common import Stage
from database.errors import raise_for_conflict
from database.revision_overlay import refuse_in_overlay


def _from_row(row: Mapping[str, Any]) -> DesignApproval:
    return DesignApproval(
        approval_id=str(row["id"]),
        project_id=str(row["project_id"]),
        bundle=row["bundle"],
        reviewer=row["reviewer"],
        acknowledged=row.get("acknowledged") or [],
        status=row["status"],
        error=row.get("error"),
        created_at=None if row.get("created_at") is None else str(row["created_at"]),
        finished_at=None if row.get("finished_at") is None else str(row["finished_at"]),
    )


class ApprovalStore:
    def __init__(self, client: Any):
        self.client = client

    def finalize(
        self,
        project_id: str,
        bundle: Mapping[Stage, BundleItem],
        *,
        reviewer: str,
        request_id: str,
        acknowledged: Iterable[str] = (),
    ) -> DesignApproval:
        """Chốt bộ bốn version nếu đủ điều kiện. Trả lượt đang ghi dở nếu gọi lại cùng bộ."""
        refuse_in_overlay(project_id, "Duyệt cuối")
        result = raise_for_conflict(
            self.client.rpc(
                "design_finalize",
                {
                    "p_project_id": project_id,
                    "p_bundle": {str(s): i.model_dump(mode="json") for s, i in bundle.items()},
                    "p_reviewer": reviewer,
                    "p_request_id": request_id,
                    "p_acknowledged": sorted(set(acknowledged)),
                },
            )
            .execute()
            .data,
            "Duyệt cuối",
        )
        return _from_row(result["approval"])

    def done(
        self,
        project_id: str,
        approval_id: str,
        *,
        files: Mapping[Stage, Iterable[Mapping[str, Any]]] | None = None,
        error: Mapping[str, Any] | None = None,
    ) -> DesignApproval:
        """Ghi IFC xong, hoặc đóng lượt duyệt vì lỗi (``error``): bộ đã duyệt trước đó giữ nguyên."""
        refuse_in_overlay(project_id, "Ghi nhận duyệt cuối")
        result = raise_for_conflict(
            self.client.rpc(
                "design_finalize_done",
                {
                    "p_project_id": project_id,
                    "p_approval_id": approval_id,
                    "p_files": {str(s): [dict(f) for f in i] for s, i in (files or {}).items()},
                    "p_error": None if error is None else dict(error),
                },
            )
            .execute()
            .data,
            "Ghi nhận duyệt cuối",
        )
        return _from_row(result["approval"])

    def latest(self, project_id: str, status: str | None = None) -> DesignApproval | None:
        query = self.client.table("design_approvals").select("*").eq("project_id", project_id)
        if status is not None:
            query = query.eq("status", status)
        rows = query.order("seq", desc=True).limit(1).execute().data
        return _from_row(rows[0]) if rows else None
