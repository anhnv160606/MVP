"""``artifacts`` + Storage với upload tất định (§4.4, RELIABILITY §5).

Upload dùng ``upsert=false`` trên đường dẫn tất định. Object đã tồn tại với cùng SHA-256 → coi là
thành công (apply chạy lại sau crash); khác SHA-256 → ``VERSION_CONFLICT``.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import JsonValue

from database.errors import VersionConflict, raise_for_conflict

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class UploadResult:
    bucket: str
    path: str
    sha256: str
    size_bytes: int
    status: str  # "uploaded" | "already_exists"


def is_duplicate_error(error: Exception) -> bool:
    """Lỗi Storage báo object đã tồn tại (upload `upsert=false` lần hai)."""
    text = str(error).lower()
    return "duplicate" in text or "already exists" in text or "409" in text


class ArtifactStore:
    def __init__(self, client: Any):
        self.client = client

    def upload(
        self, bucket: str, path: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> UploadResult:
        digest = hashlib.sha256(data).hexdigest()
        storage = self.client.storage.from_(bucket)
        try:
            storage.upload(path, data, {"content-type": content_type, "upsert": "false"})
            status = "uploaded"
        except Exception as error:
            if not is_duplicate_error(error):
                raise
            existing = storage.download(path)
            if hashlib.sha256(existing).hexdigest() != digest:
                raise VersionConflict(
                    "Object đã tồn tại với nội dung khác (SHA-256 lệch)",
                    {"bucket": bucket, "path": path},
                ) from error
            status = "already_exists"
        log.info("artifact upload", extra={"bucket": bucket, "size": len(data), "status": status})
        return UploadResult(bucket, path, digest, len(data), status)

    def set(self, project_id: str, artifact: Mapping[str, JsonValue]) -> dict[str, Any]:
        """RPC ``artifact_set``: tạo (không có ``id``) hoặc cập nhật trạng thái artifact."""
        return raise_for_conflict(
            self.client.rpc(
                "artifact_set", {"p_project_id": project_id, "p_artifact": dict(artifact)}
            )
            .execute()
            .data,
            "Cập nhật artifact",
        )

    def list(
        self, project_id: str, *, stage: str | None = None, kind: str | None = None
    ) -> list[dict[str, Any]]:
        query = self.client.table("artifacts").select("*").eq("project_id", project_id)
        if stage is not None:
            query = query.eq("stage", stage)
        if kind is not None:
            query = query.eq("kind", kind)
        return list(query.order("created_at").execute().data or [])
