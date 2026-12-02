"""Artifact (§16.1): liệt kê, tải (stream từ Storage), render lại SLD lỗi."""

from __future__ import annotations

import asyncio
import mimetypes
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from database.artifact_store import ArtifactStore

_MEDIA = {".svg": "image/svg+xml", ".csv": "text/csv; charset=utf-8", ".ifc": "application/x-step"}
ArtifactStage = Literal["questionnaire", "devices", "panels", "routing", "sizing", "export"]


def _with_url(project_id: str, row: dict) -> dict:
    url = f"/projects/{project_id}/artifacts/{row['id']}/download"
    return {**row, "download_url": url if row.get("status") == "ready" else None}


def create_artifact_router() -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}/artifacts", tags=["artifacts"])

    def store(request: Request) -> ArtifactStore:
        return ArtifactStore(request.app.state.backend.client)

    @router.get("")
    def list_artifacts(
        project_id: str,
        request: Request,
        stage: ArtifactStage | None = Query(None),
        kind: str | None = Query(None),
        include_replaced: bool = False,
    ):
        """Hàng SLD lỗi đã render lại thành công (``error.replaced_by``) bị ẩn mặc định."""
        request.app.state.projects.get_state(project_id)
        rows = store(request).list(project_id, stage=stage, kind=kind)
        if not include_replaced:
            rows = [r for r in rows if not (r.get("error") or {}).get("replaced_by")]
        return {"items": [_with_url(project_id, row) for row in rows]}

    @router.get("/{artifact_id}/download")
    def download(project_id: str, artifact_id: UUID, request: Request):
        artifacts = store(request)
        row = artifacts.get(project_id, str(artifact_id))
        data, name = artifacts.read(project_id, row)
        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        media = _MEDIA.get(suffix) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        return Response(
            data,
            media_type=media,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
        )

    @router.post("/{artifact_id}/retry")
    async def retry(project_id: str, artifact_id: UUID, request: Request):
        return await asyncio.to_thread(
            request.app.state.artifact_retrier.retry, project_id, str(artifact_id)
        )

    return router
