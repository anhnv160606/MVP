"""``questionnaire_revisions`` (RPC ``questionnaire_save``), ``project_custom_devices`` (§4, §9.4) và
``questionnaire_drafts`` (RPC ``questionnaire_draft_save``, M04: nháp do host AI điền qua chat)."""

from __future__ import annotations

import logging
from typing import Any

from database.errors import VersionConflict, raise_for_conflict

log = logging.getLogger(__name__)


class QuestionnaireStore:
    def __init__(self, client: Any):
        self.client = client

    def read(self, project_id: str, revision: int | None = None) -> dict[str, Any] | None:
        """Snapshot ``{questionnaire_revision, submission, context}`` (mới nhất nếu không chỉ định)."""
        query = (
            self.client.table("questionnaire_revisions")
            .select("snapshot")
            .eq("project_id", project_id)
        )
        if revision is not None:
            query = query.eq("revision", revision)
        rows = query.order("revision", desc=True).limit(1).execute().data
        return rows[0]["snapshot"] if rows else None

    def current_revision(self, project_id: str) -> int:
        latest = self.read(project_id)
        return int(latest["questionnaire_revision"]) if latest else 0

    def save(
        self,
        project_id: str,
        expected_revision: int | None,
        submission: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        """Lưu revision mới (transaction trong RPC). Sai ``expected_revision`` → ``VERSION_CONFLICT``.

        Nộp lại đúng bài nộp mới nhất → trả revision đã có (idempotent).
        """
        expected = expected_revision or 0
        result = (
            self.client.rpc(
                "questionnaire_save",
                {
                    "p_project_id": project_id,
                    "p_expected_revision": expected,
                    "p_submission": submission,
                    "p_context": context,
                },
            )
            .execute()
            .data
        )
        if "conflict_revision" in result:
            raise VersionConflict(
                f"Bảng hỏi đã ở revision {result['conflict_revision']}, không phải {expected}",
                {"current_revision": result["conflict_revision"]},
            )
        log.info(
            "questionnaire saved",
            extra={"project_id": project_id, "revision": result["questionnaire_revision"]},
        )
        return dict(result)

    # --- thiết bị tùy chỉnh ---------------------------------------------------------------

    def custom_devices(self, project_id: str) -> list[dict[str, Any]]:
        rows = (
            self.client.table("project_custom_devices")
            .select("request_id,load_class_id,payload,item")
            .eq("project_id", project_id)
            .order("load_class_id")
            .execute()
            .data
        )
        return list(rows or [])

    def insert_custom_device(self, row: dict[str, Any]) -> dict[str, Any]:
        return dict(self.client.table("project_custom_devices").insert(row).execute().data[0])

    # --- nháp do host AI điền (M04) ---------------------------------------------------------

    def read_draft(self, project_id: str) -> dict[str, Any] | None:
        """Dòng ``questionnaire_drafts`` của project (``None`` nếu chưa có)."""
        rows = (
            self.client.table("questionnaire_drafts")
            .select("*")
            .eq("project_id", project_id)
            .limit(1)
            .execute()
            .data
        )
        return dict(rows[0]) if rows else None

    def draft_version(self, project_id: str) -> int | None:
        """Chỉ ``version`` của nháp (dấu thay đổi cho WebSocket Workbench, không kéo cả câu trả lời)."""
        rows = (
            self.client.table("questionnaire_drafts")
            .select("version")
            .eq("project_id", project_id)
            .limit(1)
            .execute()
            .data
        )
        return int(rows[0]["version"]) if rows else None

    def save_draft(
        self,
        project_id: str,
        expected_version: int,
        base_revision: int,
        model_revision: str,
        answers: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Thay toàn bộ ``answers`` của nháp (transaction trong RPC). ``expected_version`` = 0 khi chưa
        có nháp; sai → ``VERSION_CONFLICT``."""
        result = raise_for_conflict(
            self.client.rpc(
                "questionnaire_draft_save",
                {
                    "p_project_id": project_id,
                    "p_expected_version": expected_version,
                    "p_base_revision": base_revision,
                    "p_model_revision": model_revision,
                    "p_answers": answers,
                },
            )
            .execute()
            .data,
            "questionnaire_draft_save",
        )
        draft = dict(result["draft"])
        log.info(
            "questionnaire draft saved",
            extra={"project_id": project_id, "version": draft["version"]},
        )
        return draft
