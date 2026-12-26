"""``design_revisions`` + ``stage_states`` qua RPC (docs/architecture.md §4.2–§4.3)."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from pydantic import JsonValue

from contracts.common import ErrorCode, Stage
from database.errors import StoreConflict, VersionConflict, raise_for_conflict
from database.revision_overlay import active_overlay, refuse_in_overlay

log = logging.getLogger(__name__)

STAGE_STATUSES = frozenset(
    {"not_started", "running", "in_review", "applying", "approved", "stale", "failed"}
)
_UNSET: Any = object()


@dataclass(frozen=True)
class StageStateRecord:
    project_id: str
    stage: Stage
    status: str
    draft_plan_id: str | None = None
    draft_version: int | None = None
    approved_plan_id: str | None = None
    approved_version: int | None = None
    stale_reason: dict[str, Any] | None = None
    agreed_version: int | None = None  # mốc "Đồng ý, đi tiếp" (M33), chỉ để hiển thị

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> StageStateRecord:
        return cls(
            project_id=str(row["project_id"]),
            stage=Stage(row["stage"]),
            status=row["status"],
            draft_plan_id=None if row.get("draft_plan_id") is None else str(row["draft_plan_id"]),
            draft_version=row.get("draft_version"),
            approved_plan_id=None
            if row.get("approved_plan_id") is None
            else str(row["approved_plan_id"]),
            approved_version=row.get("approved_version"),
            stale_reason=row.get("stale_reason"),
            agreed_version=row.get("agreed_version"),
        )

    @property
    def has_pending_draft(self) -> bool:
        """Có draft mới hơn bản đã duyệt (hoặc chưa từng duyệt)."""
        if self.draft_version is None:
            return False
        return self.approved_version is None or self.draft_version > self.approved_version


class RevisionStore:
    """Mọi ghi nhiều bảng đi qua RPC; chỉ ``stage_states.status`` được cập nhật trực tiếp."""

    def __init__(self, client: Any):
        self.client = client

    def _rpc(self, name: str, params: dict[str, Any], action: str) -> dict[str, Any]:
        return raise_for_conflict(self.client.rpc(name, params).execute().data, action)

    # --- revisions ---------------------------------------------------------

    def save(
        self,
        project_id: str,
        stage: Stage,
        row: Mapping[str, JsonValue],
        expected_version: int | None,
    ) -> dict[str, Any]:
        """Lưu revision mới (idempotent theo ``request_id``). Trả ``{status, row}``."""
        layer = active_overlay(project_id)
        if layer is not None:
            return layer.save(Stage(stage), row, expected_version, self.latest(project_id, stage))
        result = self._rpc(
            "design_save_revision",
            {
                "p_project_id": project_id,
                "p_stage": str(stage),
                "p_row": dict(row),
                "p_expected_version": expected_version,
            },
            "Lưu revision",
        )
        log.info(
            "revision saved",
            extra={"project_id": project_id, "stage": str(stage), "status": result["status"]},
        )
        return result

    def get(self, project_id: str, stage: Stage, version: int) -> dict[str, Any] | None:
        layer = active_overlay(project_id)
        if layer is not None and (found := layer.get(Stage(stage), version)) is not None:
            return found
        rows = (
            self.client.table("design_revisions")
            .select("*")
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .eq("version", version)
            .limit(1)
            .execute()
            .data
        )
        return rows[0] if rows else None

    def history(self, project_id: str, stage: Stage) -> list[dict[str, Any]]:
        """Lịch sử revision của stage (§16.1), mới nhất trước, không kèm payload."""
        rows = (
            self.client.table("design_revisions")
            .select(
                "plan_id,version,parent_version,restored_from,review_status,created_by,created_at,"
                "reviewed_by,reviewed_at,applied_at,validation,diff"
            )
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .order("version", desc=True)
            .execute()
            .data
            or []
        )
        keys = (
            "plan_id",
            "version",
            "parent_version",
            "restored_from",
            "review_status",
            "created_by",
            "created_at",
            "reviewed_by",
            "reviewed_at",
            "applied_at",
        )
        return [
            {
                **{key: row.get(key) for key in keys},
                "valid": (row.get("validation") or {}).get("valid"),
                "changes": len((row.get("diff") or {}).get("changes") or []),
            }
            for row in rows
        ]

    def edit_log(self, project_id: str, stage: Stage) -> list[dict[str, Any]]:
        """Dòng tối thiểu để suy ra Undo/Redo (F047): version, người tạo, request_id."""
        rows = (
            self.client.table("design_revisions")
            .select("version,created_by,request_id")
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .order("version")
            .execute()
            .data
            or []
        )
        layer = active_overlay(project_id)
        return rows if layer is None else [*rows, *layer.rows.get(Stage(stage), [])]

    def latest(self, project_id: str, stage: Stage) -> dict[str, Any] | None:
        layer = active_overlay(project_id)
        if layer is not None and (found := layer.latest(Stage(stage))) is not None:
            return found
        rows = (
            self.client.table("design_revisions")
            .select("*")
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .order("version", desc=True)
            .limit(1)
            .execute()
            .data
        )
        return rows[0] if rows else None

    def heads(
        self, project_id: str, versions: Mapping[Stage, int], *, validation: bool = False
    ) -> dict[Stage, dict[str, Any]]:
        """Dòng revision của đúng version đã cho ở mỗi stage, không tải payload; ``validation``: kèm
        báo cáo kiểm tra."""
        if not versions:
            return {}
        columns = "stage,version,plan_id,payload_hash,source_refs,created_at"
        rows = (
            self.client.table("design_revisions")
            .select(f"{columns},validation" if validation else columns)
            .eq("project_id", project_id)
            .in_("version", sorted(set(versions.values())))
            .execute()
            .data
            or []
        )
        layer = active_overlay(project_id)
        if layer is not None:
            rows = [*rows, *(r for found in layer.rows.values() for r in found)]
        return {
            Stage(row["stage"]): dict(row)
            for row in rows
            if versions.get(Stage(row["stage"])) == row["version"]
        }

    def engine_playbook(
        self, project_id: str, heads: Mapping[Stage, Mapping[str, Any]]
    ) -> str | None:
        """Playbook mà bộ bản nháp phải theo: của lượt engine gần nhất (engine luôn ghim playbook hiện
        hành; sửa tay giữ playbook cũ nên không tính). Chỉ truy vấn khi các bản nháp lệch nhau."""
        used = {(row.get("source_refs") or {}).get("playbook_revision") for row in heads.values()}
        if len(used) <= 1:
            return next(iter(used), None)
        layer = active_overlay(project_id)
        if layer is not None:
            for item in reversed(layer.items):
                if item["row"]["created_by"] == "system":
                    return (item["row"]["source_refs"] or {}).get("playbook_revision")
        rows = (
            self.client.table("design_revisions")
            .select("source_refs,created_at")
            .eq("project_id", project_id)
            .eq("created_by", "system")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
            .data
        )
        return (rows[0]["source_refs"] or {}).get("playbook_revision") if rows else None

    def approve(
        self, project_id: str, stage: Stage, plan_id: str, version: int, reviewer: str
    ) -> dict[str, Any]:
        refuse_in_overlay(project_id, "Duyệt revision")
        return self._rpc(
            "design_approve_revision",
            {
                "p_project_id": project_id,
                "p_stage": str(stage),
                "p_plan_id": plan_id,
                "p_version": version,
                "p_reviewer": reviewer,
            },
            "Duyệt revision",
        )

    def mark_applied(
        self,
        project_id: str,
        stage: Stage,
        plan_id: str,
        version: int,
        files: Iterable[Mapping[str, JsonValue]] = (),
    ) -> dict[str, Any]:
        refuse_in_overlay(project_id, "Ghi nhận apply")
        return self._rpc(
            "stage_mark_applied",
            {
                "p_project_id": project_id,
                "p_stage": str(stage),
                "p_plan_id": plan_id,
                "p_version": version,
                "p_files": [dict(item) for item in files],
            },
            "Ghi nhận apply",
        )

    def reopen(
        self, project_id: str, stage: Stage, from_version: int | None, reason: str
    ) -> dict[str, Any]:
        refuse_in_overlay(project_id, "Mở lại stage")
        return self._rpc(
            "stage_reopen",
            {
                "p_project_id": project_id,
                "p_stage": str(stage),
                "p_from_version": from_version,
                "p_reason": reason,
            },
            "Mở lại stage",
        )

    # --- stage_states ------------------------------------------------------

    def advance(
        self,
        project_id: str,
        current_stage: Stage,
        *,
        agreed: tuple[Stage, int] | None = None,
    ) -> None:
        """RPC ``stage_advance`` (M33): đổi phase đang làm, kèm mốc "Đồng ý, đi tiếp" nếu có."""
        refuse_in_overlay(project_id, "Đi tiếp")
        self._rpc(
            "stage_advance",
            {
                "p_project_id": project_id,
                "p_stage": None if agreed is None else str(agreed[0]),
                "p_version": None if agreed is None else agreed[1],
                "p_current_stage": str(current_stage),
            },
            "Đi tiếp",
        )

    def stage_states(self, project_id: str) -> dict[Stage, StageStateRecord]:
        rows = (
            self.client.table("stage_states").select("*").eq("project_id", project_id).execute()
        ).data
        states = {stage: StageStateRecord(project_id, stage, "not_started") for stage in Stage}
        for row in rows or []:
            record = StageStateRecord.from_row(row)
            states[record.stage] = record
        layer = active_overlay(project_id)
        for stage in layer.stages if layer is not None else []:
            head = layer.latest(stage) if layer is not None else None
            if head is not None:
                states[stage] = replace(
                    states[stage], draft_plan_id=head["plan_id"], draft_version=head["version"]
                )
        return states

    def stage_state(self, project_id: str, stage: Stage) -> StageStateRecord:
        return self.stage_states(project_id)[stage]

    def set_stage_status(
        self,
        project_id: str,
        stage: Stage,
        status: str,
        *,
        expected: str | Iterable[str],
        stale_reason: dict[str, Any] | None = _UNSET,
    ) -> StageStateRecord:
        """Đổi ``status`` nếu trạng thái hiện tại thuộc ``expected``; ngược lại ``VERSION_CONFLICT``."""
        refuse_in_overlay(project_id, "Đổi trạng thái stage")
        if status not in STAGE_STATUSES:
            raise StoreConflict(ErrorCode.INVALID_TOOL_CALL, f"status không hợp lệ: {status}")
        expected_set = [expected] if isinstance(expected, str) else sorted(set(expected))
        values: dict[str, Any] = {"status": status}
        if stale_reason is not _UNSET:
            values["stale_reason"] = stale_reason
        rows = (
            self.client.table("stage_states")
            .update(values)
            .eq("project_id", project_id)
            .eq("stage", str(stage))
            .in_("status", expected_set)
            .execute()
            .data
        )
        if not rows:
            current = self.stage_state(project_id, stage)
            raise VersionConflict(
                f"stage {stage} đang ở '{current.status}', không thuộc {expected_set}",
                {"stage": str(stage), "status": current.status},
            )
        return StageStateRecord.from_row(rows[0])
