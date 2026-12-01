"""``panel_render_sld`` — system (docs/architecture.md §11.4, §15.2). Không có trong toolset Agent.

Đọc revision ``panels`` từ ``design_revisions``, gọi ``render_preliminary_sld()`` (``sld/renderer.py``),
upload từng trang SVG lên bucket ``artifacts`` theo đường dẫn tất định (§4.4), ghi ``project_files``
(``file_kind='sld_svg'``) và một dòng ``artifacts`` (``kind='sld_preliminary'``) cho mỗi trang qua RPC
``artifact_set``. Chạy lại cho cùng revision → cùng ``file_id``/object, không tạo artifact trùng.
Render lỗi → một artifact ``failed`` kèm ``error``; revision không bị ảnh hưởng (§8.4 (5)).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Mapping
from typing import Any

from contracts.common import ArtifactRef, ErrorCode, Issue, Stage, ToolResult
from contracts.panels import PanelPlanPayload
from contracts.sld import RenderSldInput, RenderSldOutput, SldPage
from database.artifact_store import ArtifactStore
from database.project_store import create_file_record, set_file_status
from database.revision_store import RevisionStore
from sld.renderer import render_preliminary_sld

log = logging.getLogger(__name__)

ARTIFACT_BUCKET = "artifacts"
SLD_KIND = "sld_preliminary"
FILE_NAMESPACE = uuid.UUID("6f1e2d3c-4b5a-4978-8a6b-5c4d3e2f1a0b")


def sld_object_path(project_id: str, plan_id: str, version: int, page_id: str) -> str:
    return f"{project_id}/panels/{plan_id}-v{version}/sld/{page_id}.svg"


def sld_file_id(project_id: str, plan_id: str, version: int, page_id: str) -> str:
    return str(uuid.uuid5(FILE_NAMESPACE, f"{project_id}:sld:{plan_id}:v{version}:{page_id}"))


def _unverified(validation: Any) -> bool:
    issues = validation.get("issues", []) if isinstance(validation, Mapping) else []
    return any(
        isinstance(i, Mapping) and i.get("code") == ErrorCode.PLAYBOOK_UNVERIFIED for i in issues
    )


class PanelSldRenderer:
    """Renderer tiêm vào ``PanelDraftService(render_sld=...)``: gọi ``(plan_id, version)``."""

    def __init__(self, client: Any, project_id: str, revisions: RevisionStore | None = None):
        self.client = client
        self.project_id = project_id
        self.revisions = revisions or RevisionStore(client)
        self.artifacts = ArtifactStore(client)

    def __call__(self, plan_id: str, version: int) -> list[ArtifactRef]:
        return self.render(plan_id, version)

    # --- tool system ---------------------------------------------------------------------

    def panel_render_sld(self, data: RenderSldInput) -> ToolResult[RenderSldOutput]:
        if data.stage != "panels":  # SLD hoàn chỉnh (sizing) thuộc Phase 3
            return ToolResult[RenderSldOutput](
                status="error",
                issues=[
                    Issue(
                        code=ErrorCode.INVALID_TOOL_CALL,
                        severity="error",
                        message="Chỉ hỗ trợ SLD sơ bộ (stage panels) ở bước này",
                        data={"stage": data.stage},
                    )
                ],
            )
        refs = self.render(data.plan_id, data.version)
        status = "ok" if all(r.status == "ready" for r in refs) else "error"
        return ToolResult[RenderSldOutput](status=status, data=RenderSldOutput(artifacts=refs))

    # --- nội bộ --------------------------------------------------------------------------

    def render(self, plan_id: str, version: int) -> list[ArtifactRef]:
        try:
            row = self.revisions.get(self.project_id, Stage.PANELS, version)
            if row is None or str(row["plan_id"]) != plan_id:
                raise LookupError(f"Không có revision panels {plan_id} v{version}")
            payload = PanelPlanPayload.model_validate(row["payload"])
            pages = render_preliminary_sld(payload, unverified=_unverified(row.get("validation")))
        except Exception as error:  # noqa: BLE001 — artifact lỗi không làm mất revision
            log.exception("panel_render_sld failed", extra={"stage": "panels", "version": version})
            saved = self.artifacts.set(
                self.project_id,
                {
                    "stage": "panels",
                    "plan_id": plan_id,
                    "version": version,
                    "kind": SLD_KIND,
                    "status": "failed",
                    "error": {"type": type(error).__name__, "message": str(error)[:500]},
                },
            )["row"]
            return [ArtifactRef(artifact_id=str(saved["id"]), kind=SLD_KIND, status="failed")]
        existing = {
            str(r["file_id"]): r
            for r in self.artifacts.list(self.project_id, stage="panels", kind=SLD_KIND)
            if str(r.get("plan_id")) == plan_id
            and int(r.get("version") or 0) == version
            and r.get("status") == "ready"
            and r.get("file_id")
        }
        refs = [self._store_page(plan_id, version, page, existing) for page in pages]
        log.info(
            "panel sld rendered",
            extra={"project_id": self.project_id, "version": version, "pages": len(pages)},
        )
        return refs

    def _store_page(
        self, plan_id: str, version: int, page: SldPage, existing: Mapping[str, Any]
    ) -> ArtifactRef:
        data = page.svg.encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        file_id = sld_file_id(self.project_id, plan_id, version, page.page_id)
        path = sld_object_path(self.project_id, plan_id, version, page.page_id)
        rows = (
            self.client.table("project_files")
            .select("id,status")
            .eq("id", file_id)
            .limit(1)
            .execute()
            .data
        )
        if not rows:
            create_file_record(
                self.client,
                {
                    "id": file_id,
                    "project_id": self.project_id,
                    "file_kind": "sld_svg",
                    "original_name": f"{page.page_id}.svg",
                    "bucket": ARTIFACT_BUCKET,
                    "object_path": path,
                    "size_bytes": len(data),
                    "sha256": digest,
                    "status": "pending",
                },
            )
        self.artifacts.upload(ARTIFACT_BUCKET, path, data, "image/svg+xml")
        if not rows or rows[0]["status"] != "ready":
            set_file_status(self.client, file_id, "ready")
        artifact = existing.get(file_id)
        if artifact is None:
            artifact = self.artifacts.set(
                self.project_id,
                {
                    "stage": "panels",
                    "plan_id": plan_id,
                    "version": version,
                    "kind": SLD_KIND,
                    "file_id": file_id,
                    "status": "ready",
                    "content_hash": digest,
                },
            )["row"]
        artifact_id = str(artifact["id"])
        return ArtifactRef(
            artifact_id=artifact_id,
            kind=SLD_KIND,
            status="ready",
            file_id=file_id,
            download_url=f"/projects/{self.project_id}/artifacts/{artifact_id}/download",
        )
