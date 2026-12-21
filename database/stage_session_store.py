"""``stage_sessions`` qua RPC (docs/mcp-architecture.md §4, M02).

Mở và đóng phiên đổi ``stage_states`` trong cùng transaction (RPC ``stage_session_open`` /
``stage_session_close``); bảng chỉ đọc trực tiếp.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from contracts.common import Stage
from database.errors import raise_for_conflict
from database.revision_store import StageStateRecord


@dataclass(frozen=True)
class StageSession:
    session_id: str
    project_id: str
    stage: Stage
    run_id: str
    playbook_revision: str | None
    reconcile: bool
    feedback: str
    previous_status: str
    baseline_draft_version: int | None
    opened_at: str
    closed_at: str | None = None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> StageSession:
        return cls(
            session_id=str(row["id"]),
            project_id=str(row["project_id"]),
            stage=Stage(row["stage"]),
            run_id=str(row["run_id"]),
            playbook_revision=row.get("playbook_revision"),
            reconcile=bool(row.get("reconcile")),
            feedback=row.get("feedback") or "",
            previous_status=row["previous_status"],
            baseline_draft_version=row.get("baseline_draft_version"),
            opened_at=str(row["opened_at"]),
            closed_at=None if row.get("closed_at") is None else str(row["closed_at"]),
        )


@dataclass(frozen=True)
class SessionOpened:
    session: StageSession
    created: bool  # False: đã có phiên mở, trả lại phiên đó
    stage_state: StageStateRecord


@dataclass(frozen=True)
class SessionClosed:
    session: StageSession
    status: str  # trạng thái stage sau khi đóng
    saved: bool  # có draft mới hơn lúc mở phiên
    stage_state: StageStateRecord


class StageSessionStore:
    def __init__(self, client: Any):
        self.client = client

    def open(
        self,
        project_id: str,
        stage: Stage,
        *,
        run_id: str,
        playbook_revision: str | None,
        reconcile: bool,
        feedback: str,
        expected_status: str,
    ) -> SessionOpened:
        """Mở phiên và đưa stage sang ``running``; đã có phiên mở thì trả lại phiên đó.

        ``VERSION_CONFLICT`` khi trạng thái stage khác ``expected_status`` (tiến trình khác vừa đổi)."""
        result = raise_for_conflict(
            self.client.rpc(
                "stage_session_open",
                {
                    "p_project_id": project_id,
                    "p_stage": str(stage),
                    "p_run_id": run_id,
                    "p_playbook_revision": playbook_revision,
                    "p_reconcile": reconcile,
                    "p_feedback": feedback,
                    "p_expected_status": expected_status,
                },
            )
            .execute()
            .data,
            "stage_session_open",
        )
        return SessionOpened(
            session=StageSession.from_row(result["session"]),
            created=result["status"] == "opened",
            stage_state=StageStateRecord.from_row(result["stage_state"]),
        )

    def close(self, session_id: str, action: Literal["submit", "cancel"]) -> SessionClosed:
        """Đóng phiên. ``submit``: có draft mới → ``in_review``, không → trạng thái trước;
        ``cancel``: luôn về trạng thái trước. Draft đã lưu không bị xóa."""
        result = raise_for_conflict(
            self.client.rpc("stage_session_close", {"p_session_id": session_id, "p_action": action})
            .execute()
            .data,
            "stage_session_close",
        )
        return SessionClosed(
            session=StageSession.from_row(result["session"]),
            status=result["status"],
            saved=bool(result["saved"]),
            stage_state=StageStateRecord.from_row(result["stage_state"]),
        )

    def open_sessions(self, project_id: str) -> list[StageSession]:
        rows = (
            self.client.table("stage_sessions")
            .select("*")
            .eq("project_id", project_id)
            .is_("closed_at", "null")
            .execute()
            .data
        )
        return [StageSession.from_row(row) for row in rows]

    def current(self, project_id: str, stage: Stage) -> StageSession | None:
        for session in self.open_sessions(project_id):
            if session.stage == stage:
                return session
        return None
