"""Exporter cho stage ``export`` (docs/architecture.md §12.6 ``export_build``, §3.4 ``export()``).

Nguồn: bộ bốn revision của lượt duyệt cuối gần nhất đã ghi IFC xong (``design_approvals``), không phải bản
nháp hiện tại; layer IFC do các bước apply sinh (``layer_devices``, ``layer_panels``/``layer_routing`` cuối
của revision sizing), playbook đã ghim. Lưu ``ExportManifest`` làm payload của revision stage ``export``
(``created_by="system"``, ``request_id = "export:{export_id}"``): xuất lại cùng nguồn trả đúng revision cũ.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from contracts.common import (
    ArtifactRef,
    RevisionDiff,
    RevisionRef,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from contracts.exports import ExportManifest
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.routing import RoutingPayload
from contracts.sizing import SizingPayload
from database.approval_store import ApprovalStore
from database.artifact_store import ArtifactStore
from database.project_store import get_file_record
from database.revision_rows import revision_to_row
from tools.phase1.placement_apply import _file_id
from tools.phase2.panel_sld import SLD_FINAL_KIND, PanelSldRenderer
from tools.phase3.export_build import ExportInputs, export_build, export_id_for, export_plan_id
from workflow.pipeline import TransitionError
from workflow.runtime_sizing import SizingBackend, _ref

log = logging.getLogger(__name__)


class ProjectExporter:
    """``Exporter`` của Orchestrator: ``(project_id) -> manifest`` (dict JSON)."""

    def __init__(self, sizing: SizingBackend):
        self.sizing = sizing

    def _sld(self, project_id: str, sizing_row: dict[str, Any]) -> list[ArtifactRef]:
        plan_id, version = str(sizing_row["plan_id"]), int(sizing_row["version"])
        ready = [
            r
            for r in ArtifactStore(self.sizing.base.client).list(
                project_id, stage="sizing", kind=SLD_FINAL_KIND
            )
            if str(r.get("plan_id")) == plan_id
            and int(r.get("version") or 0) == version
            and r.get("status") == "ready"
        ]
        if not ready:  # SLD hoàn chỉnh chưa có (ví dụ render lỗi lúc lưu draft) → render lại
            base = self.sizing.base
            return PanelSldRenderer(base.client, project_id, base.revisions, stage="sizing")(
                plan_id, version
            )
        return [
            ArtifactRef(
                artifact_id=str(r["id"]),
                kind=SLD_FINAL_KIND,
                status="ready",
                file_id=str(r["file_id"]),
                download_url=f"/projects/{project_id}/artifacts/{r['id']}/download",
            )
            for r in sorted(ready, key=lambda r: str(r["file_id"]))
        ]

    def __call__(self, project_id: str) -> dict[str, Any]:
        base = self.sizing.base
        revisions = base.revisions
        approval = ApprovalStore(base.client).latest(project_id, "applied")
        if approval is None:
            raise TransitionError("Duyệt cuối trước khi xuất hồ sơ", reason="not_finalized")
        rows: dict[Stage, dict[str, Any]] = {}
        for stage, item in approval.bundle.items():
            row = revisions.get(project_id, stage, item.version)
            if row is None:
                raise ValueError(f"Không tìm thấy {stage} v{item.version} của bộ đã duyệt")
            rows[stage] = row
        devices_row, sizing_row = rows[Stage.DEVICES], rows[Stage.SIZING]
        state = base.state_for_revision(project_id, sizing_row)
        if base.playbook is None:
            raise ValueError("Chưa cấu hình playbook cho export")
        snapshot = base.playbook.load(state["playbook_revision"])
        sizing_plan, sizing_version = str(sizing_row["plan_id"]), int(sizing_row["version"])
        layer_ids = {
            "layer_devices": _file_id(
                project_id,
                "layer_devices",
                str(devices_row["plan_id"]),
                int(devices_row["version"]),
            ),
            "layer_panels": _file_id(project_id, "layer_panels", sizing_plan, sizing_version),
            "layer_routing": _file_id(project_id, "layer_routing", sizing_plan, sizing_version),
        }
        layers: dict[str, Path] = {}
        for kind, file_id in layer_ids.items():
            found = (
                base.client.table("project_files")
                .select("id,status")
                .eq("project_id", project_id)
                .eq("id", file_id)
                .limit(1)
                .execute()
                .data
            )
            if not found or found[0]["status"] != "ready":
                raise TransitionError(
                    f"Thiếu {kind} của bản đã duyệt (chưa apply xong)", reason=f"no_{kind}"
                )
            record = get_file_record(base.client, project_id, file_id)
            layers[kind] = base._cached_file(project_id, record)
        sources: list[RevisionRef] = [
            _ref(Stage.DEVICES, devices_row),
            _ref(Stage.PANELS, rows[Stage.PANELS]),
            _ref(Stage.ROUTING, rows[Stage.ROUTING]),
            _ref(Stage.SIZING, sizing_row),
        ]
        export_id = export_id_for(project_id, sources, state["playbook_revision"])
        request_id = f"export:{export_id}"
        latest = revisions.latest(project_id, Stage.EXPORT)
        if latest is not None and latest["request_id"] == request_id:
            plan_id, version = str(latest["plan_id"]), int(latest["version"])
            created_at = str(latest["payload"]["created_at"])  # xuất lại: cùng manifest
        else:
            plan_id = str(latest["plan_id"]) if latest is not None else export_plan_id(project_id)
            version = int(latest["version"]) + 1 if latest is not None else 1
            created_at = datetime.now(UTC).isoformat()
        reader = base.architecture.reader(state, snapshot)
        manifest, issues = export_build(
            ExportInputs(
                project_id=project_id,
                plan_id=plan_id,
                version=version,
                sources=sources,
                playbook_revision=state["playbook_revision"],
                base_path=Path(state["architecture_path"]),
                layers=layers,
                placement=PlacementPayload.model_validate(devices_row["payload"]),
                panels=PanelPlanPayload.model_validate(rows[Stage.PANELS]["payload"]),
                routing=RoutingPayload.model_validate(rows[Stage.ROUTING]["payload"]),
                sizing=SizingPayload.model_validate(sizing_row["payload"]),
                snapshot=snapshot,
                storeys=reader.storeys(),
                sld=self._sld(project_id, sizing_row),
                created_at=created_at,
            ),
            client=base.client,
            workdir=Path(base.settings.workspace_dir).resolve() / project_id / "exports",
        )
        payload = manifest.model_dump(mode="json")
        row = revision_to_row(
            request_id=request_id,
            payload=payload,
            schema_version=1,
            source_refs=SourceRefs(
                project_id=project_id,
                architecture_file_id=state["architecture_file_id"],
                model_revision=state["model_revision"],
                questionnaire_revision=state.get("questionnaire_revision"),
                playbook_revision=state["playbook_revision"],
                upstream=sources,
            ),
            validation=ValidationReport(
                valid=not any(i.severity == "error" for i in issues),
                validated_payload_hash=canonical_hash(payload),
                issues=issues,
                checked_rules=["export.ifc_validate", "export.csv"],
            ),
            diff=RevisionDiff(base_version=None if latest is None else int(latest["version"])),
            created_by="system",
            plan_id=plan_id,
        )
        saved = revisions.save(
            project_id,
            Stage.EXPORT,
            row,
            expected_version=None if latest is None else int(latest["version"]),
        )
        log.info(
            "export saved",
            extra={"project_id": project_id, "export_id": export_id, "status": saved["status"]},
        )
        return {
            **ExportManifest.model_validate(saved["row"]["payload"]).model_dump(mode="json"),
            "plan_id": str(saved["row"]["plan_id"]),
            "version": int(saved["row"]["version"]),
            "issues": [i.model_dump(mode="json") for i in issues],
        }
