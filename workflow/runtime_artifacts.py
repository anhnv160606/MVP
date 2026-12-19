"""Render lại SLD lỗi (§16.1 ``POST /projects/{id}/artifacts/{artifact_id}/retry``).

Chỉ artifact SLD (``sld_preliminary`` của panels, ``sld_final`` của sizing) ở trạng thái ``failed``
được render lại từ revision đã lưu; revision không đổi. Hàng lỗi cũ được đánh dấu ``replaced_by``.
"""

from __future__ import annotations

from typing import Any

from database.artifact_store import ArtifactStore
from database.revision_store import RevisionStore
from tools.phase2.panel_sld import SLD_KINDS, PanelSldRenderer
from workflow.pipeline import TransitionError

_STAGE_OF_KIND = {kind: stage for stage, kind in SLD_KINDS.items()}


class ArtifactRetrier:
    def __init__(self, client: Any, revisions: RevisionStore | None = None):
        self.client = client
        self.revisions = revisions or RevisionStore(client)
        self.artifacts = ArtifactStore(client)

    def retry(self, project_id: str, artifact_id: str) -> dict[str, Any]:
        row = self.artifacts.get(project_id, artifact_id)
        stage = _STAGE_OF_KIND.get(str(row["kind"]))
        if stage is None:
            raise TransitionError(
                "Chỉ render lại được artifact SLD", reason="not_sld", kind=row["kind"]
            )
        if row["status"] != "failed":
            raise TransitionError(
                "Chỉ render lại artifact đang lỗi",
                reason="artifact_not_failed",
                status=row["status"],
            )
        renderer = PanelSldRenderer(self.client, project_id, self.revisions, stage)  # type: ignore[arg-type]
        refs = renderer.render(str(row["plan_id"]), int(row["version"]))
        ready = [ref.artifact_id for ref in refs if ref.status == "ready"]
        if ready:
            self.artifacts.set(
                project_id,
                {"id": artifact_id, "error": {**(row.get("error") or {}), "replaced_by": ready}},
            )
        return {
            "status": "ok" if ready and len(ready) == len(refs) else "failed",
            "artifacts": [ref.model_dump(mode="json") for ref in refs],
        }
