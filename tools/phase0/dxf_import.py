"""Tạo IFC kiến trúc từ mặt bằng DXF (docs/dxf-import-plan.md §4): nhận dạng, dựng, lưu nguồn.

Chỉ API Workbench gọi; host AI không có tool nào cho bước này.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from contracts.building_draft import BuildingDraft, DxfAnalysis, DxfConfirmation
from database.artifact_store import ArtifactStore
from database.project_store import create_file_record, set_file_status
from dxf_engine.heights import apply_confirmation, value_table
from dxf_engine.reading import DxfError
from dxf_engine.recognize import recognize
from ifc_engine.building_writer import write_building
from tools.phase0.ifc_upload import IFC_BUCKET

DXF_NAMESPACE = uuid.UUID("3a0d6f0e-6b5b-5b0a-8a53-0f8b8f2f7c11")
DxfFiles = Sequence[tuple[str, bytes]]


def project_id_of(request_id: str) -> str:
    """Bấm tạo lại với cùng mã yêu cầu → cùng project, không tạo trùng."""
    return str(uuid.uuid5(DXF_NAMESPACE, f"request:{request_id}"))


def dxf_analyze(files: DxfFiles, confirmation: DxfConfirmation) -> DxfAnalysis:
    """Nhận dạng, không ghi gì. ``background`` là nét gốc để vẽ đè."""
    draft, reading = recognize(files, confirmation.layer_roles)
    background = {
        plan.key: [
            (i.layer, [(round(x, 3), round(y, 3)) for x, y in (*i.points, *i.points[: i.closed])])
            for i in (*plan.lines, *(line for b in plan.blocks for line in b.lines))
        ]
        for plan in reading.plans
    }
    return DxfAnalysis(draft=draft, values=value_table(draft), background=background)


def dxf_build(
    files: DxfFiles, confirmation: DxfConfirmation, path: Path, name: str
) -> BuildingDraft:
    """Nhận dạng lại từ file gốc, áp phần đã xác nhận, ghi IFC4 ra ``path``."""
    draft, _ = recognize(files, confirmation.layer_roles)
    if errors := [i.message for i in draft.issues if i.severity == "error"]:
        raise DxfError("DRAFT_BLOCKED", " ".join(errors))
    draft = apply_confirmation(draft, confirmation)
    if not any(r.name for s in draft.storeys for r in s.rooms):
        raise DxfError("ROOMS_MISSING", "Bản vẽ chưa có phòng nào có tên.")
    write_building(draft, path, name)
    return draft


def store_dxf_sources(
    client: Any, project_id: str, files: DxfFiles, confirmation: DxfConfirmation
) -> list[str]:
    """Lưu DXF gốc và phần đã xác nhận cạnh IFC; gọi lại với cùng nội dung không tạo bản ghi mới."""
    items = [("source_dxf", name, "dxf", "image/vnd.dxf", data) for name, data in files]
    answer = confirmation.model_dump_json().encode("utf-8")
    items.append(("dxf_confirmation", "dxf_confirmation.json", "json", "application/json", answer))
    artifacts, ids = ArtifactStore(client), []
    for kind, name, suffix, content_type, data in items:
        digest = hashlib.sha256(data).hexdigest()
        file_id = str(uuid.uuid5(DXF_NAMESPACE, f"{project_id}:{kind}:{name}:{digest}"))
        object_path = f"{project_id}/architecture/{file_id}.{suffix}"
        known = (
            client.table("project_files")
            .select("id,status")
            .eq("id", file_id)
            .limit(1)
            .execute()
            .data
        )
        if not known:
            create_file_record(
                client,
                {
                    "id": file_id,
                    "project_id": project_id,
                    "file_kind": kind,
                    "original_name": Path(name).name or f"mat_bang.{suffix}",
                    "bucket": IFC_BUCKET,
                    "object_path": object_path,
                    "size_bytes": len(data),
                    "sha256": digest,
                    "content_type": content_type,
                    "status": "pending",
                },
            )
        if not known or known[0]["status"] != "ready":
            artifacts.upload(IFC_BUCKET, object_path, data)
            set_file_status(client, file_id, "ready")
        ids.append(file_id)
    return ids
