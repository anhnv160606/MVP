"""``panel_render_sld`` — system (docs/architecture.md §11.4, §12.6, §15.2). Không có trong toolset Agent.

``stage="panels"``: SLD sơ bộ (``sld_preliminary``). ``stage="sizing"`` (F027): SLD hoàn chỉnh
(``sld_final``, ``render_final_sld``) từ revision ``sizing`` + revision ``panels`` mà nó tham chiếu
(``SizingPayload.panels_ref``), đường dẫn ``{project}/sizing/{plan}-v{version}/sld/{page}.svg``.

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
from typing import Any, Literal

from contracts.common import ArtifactRef, ErrorCode, Issue, Stage, ToolResult
from contracts.panels import PanelPlanPayload
from contracts.sizing import SizingPayload
from contracts.sld import RenderSldInput, RenderSldOutput, SldPage
from database.artifact_store import ArtifactStore
from database.project_store import create_file_record, set_file_status
from database.revision_overlay import active_overlay
from database.revision_store import RevisionStore
from sld.renderer import render_final_sld, render_preliminary_sld

log = logging.getLogger(__name__)

ARTIFACT_BUCKET = "artifacts"
SLD_KIND = "sld_preliminary"
SLD_FINAL_KIND = "sld_final"
SLD_KINDS = {"panels": SLD_KIND, "sizing": SLD_FINAL_KIND}
FILE_NAMESPACE = uuid.UUID("6f1e2d3c-4b5a-4978-8a6b-5c4d3e2f1a0b")
SldStage = Literal["panels", "sizing"]


def sld_object_path(
    project_id: str, plan_id: str, version: int, page_id: str, stage: SldStage = "panels"
) -> str:
    return f"{project_id}/{stage}/{plan_id}-v{version}/sld/{page_id}.svg"


def sld_file_id(
    project_id: str, plan_id: str, version: int, page_id: str, stage: SldStage = "panels"
) -> str:
    scope = "sld" if stage == "panels" else f"sld:{stage}"
    return str(uuid.uuid5(FILE_NAMESPACE, f"{project_id}:{scope}:{plan_id}:v{version}:{page_id}"))


def _unverified(validation: Any) -> bool:
    issues = validation.get("issues", []) if isinstance(validation, Mapping) else []
    return any(
        isinstance(i, Mapping) and i.get("code") == ErrorCode.PLAYBOOK_UNVERIFIED for i in issues
    )


class PanelSldRenderer:
    """Renderer tiêm vào ``PanelDraftService(render_sld=...)`` (stage panels) hoặc
    ``SizingDraftService(render_sld=...)`` (stage sizing): gọi ``(plan_id, version)``."""

    def __init__(
        self,
        client: Any,
        project_id: str,
        revisions: RevisionStore | None = None,
        stage: SldStage = "panels",
    ):
        self.client = client
        self.project_id = project_id
        self.revisions = revisions or RevisionStore(client)
        self.artifacts = ArtifactStore(client)
        self.stage: SldStage = stage
        self.kind = SLD_KINDS[stage]

    def __call__(self, plan_id: str, version: int) -> list[ArtifactRef]:
        return self.render(plan_id, version)

    # --- tool system ---------------------------------------------------------------------

    def panel_render_sld(self, data: RenderSldInput) -> ToolResult[RenderSldOutput]:
        if data.stage != self.stage:
            return ToolResult[RenderSldOutput](
                status="error",
                issues=[
                    Issue(
                        code=ErrorCode.INVALID_TOOL_CALL,
                        severity="error",
                        message=f"Renderer này chỉ sinh SLD của stage {self.stage}",
                        data={"stage": data.stage},
                    )
                ],
            )
        refs = self.render(data.plan_id, data.version)
        status = "ok" if all(r.status == "ready" for r in refs) else "error"
        return ToolResult[RenderSldOutput](status=status, data=RenderSldOutput(artifacts=refs))

    # --- nội bộ --------------------------------------------------------------------------

    def render(self, plan_id: str, version: int) -> list[ArtifactRef]:
        if active_overlay(self.project_id) is not None:
            return []  # version chưa có trong DB: vẽ sau khi cả đợt được lưu (M37)
        try:
            pages = self._pages(plan_id, version)
        except Exception as error:  # noqa: BLE001 — artifact lỗi không làm mất revision
            log.exception(
                "panel_render_sld failed", extra={"stage": self.stage, "version": version}
            )
            saved = self.artifacts.set(
                self.project_id,
                {
                    "stage": self.stage,
                    "plan_id": plan_id,
                    "version": version,
                    "kind": self.kind,
                    "status": "failed",
                    "error": {"type": type(error).__name__, "message": str(error)[:500]},
                },
            )["row"]
            return [ArtifactRef(artifact_id=str(saved["id"]), kind=self.kind, status="failed")]
        existing = {
            str(r["file_id"]): r
            for r in self.artifacts.list(self.project_id, stage=self.stage, kind=self.kind)
            if str(r.get("plan_id")) == plan_id
            and int(r.get("version") or 0) == version
            and r.get("status") == "ready"
            and r.get("file_id")
        }
        refs = [self._store_page(plan_id, version, page, existing) for page in pages]
        log.info(
            "panel sld rendered",
            extra={
                "project_id": self.project_id,
                "stage": self.stage,
                "version": version,
                "pages": len(pages),
            },
        )
        return refs

    def _pages(self, plan_id: str, version: int) -> list[SldPage]:
        stage = Stage.PANELS if self.stage == "panels" else Stage.SIZING
        row = self.revisions.get(self.project_id, stage, version)
        if row is None or str(row["plan_id"]) != plan_id:
            raise LookupError(f"Không có revision {self.stage} {plan_id} v{version}")
        unverified = _unverified(row.get("validation"))
        if self.stage == "panels":
            payload = PanelPlanPayload.model_validate(row["payload"])
            return render_preliminary_sld(payload, unverified=unverified)
        sizing = SizingPayload.model_validate(row["payload"])
        ref = sizing.panels_ref
        panels_row = self.revisions.get(self.project_id, Stage.PANELS, ref.version)
        if panels_row is None or str(panels_row["plan_id"]) != ref.plan_id:
            raise LookupError(f"Không có revision panels {ref.plan_id} v{ref.version}")
        panels = PanelPlanPayload.model_validate(panels_row["payload"])
        return render_final_sld(panels, sizing, unverified=unverified)

    def _store_page(
        self, plan_id: str, version: int, page: SldPage, existing: Mapping[str, Any]
    ) -> ArtifactRef:
        data = page.svg.encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        file_id = sld_file_id(self.project_id, plan_id, version, page.page_id, self.stage)
        path = sld_object_path(self.project_id, plan_id, version, page.page_id, self.stage)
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
                    "stage": self.stage,
                    "plan_id": plan_id,
                    "version": version,
                    "kind": self.kind,
                    "file_id": file_id,
                    "status": "ready",
                    "content_hash": digest,
                },
            )["row"]
        artifact_id = str(artifact["id"])
        return ArtifactRef(
            artifact_id=artifact_id,
            kind=self.kind,
            status="ready",
            file_id=file_id,
            download_url=f"/projects/{self.project_id}/artifacts/{artifact_id}/download",
        )
