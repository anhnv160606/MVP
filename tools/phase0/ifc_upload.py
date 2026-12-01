"""Tool hệ thống ``ifc_upload_architecture`` (docs/architecture.md §9.2).

Thứ tự: kiểm tra schema IFC4 trước mọi tác dụng phụ → kiểm tra có tầng/phòng → upload Storage
(đường dẫn tất định, ``upsert=false``) → ``project_files`` → ``project_state``. Upload lại cùng file
cho cùng project trả cùng ``file_id``/``model_revision`` (idempotent).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import ifcopenshell

from contracts.common import ErrorCode, Issue, Severity, ToolResult
from contracts.playbook import ObjectRule
from contracts.project import IfcUploadInput, IfcUploadOutput
from database.artifact_store import ArtifactStore
from database.errors import VersionConflict
from database.project_store import ProjectStore, create_file_record, set_file_status
from ifc_engine.reader import BuildingReader
from tools.phase0.ifc_inspect import summary_issues

log = logging.getLogger(__name__)

IFC_BUCKET = "ifc-files"
SUPPORTED_SCHEMA = "IFC4"
FILE_ID_NAMESPACE = uuid.UUID("6f1d8a52-6c55-4c0f-9a43-0d6b5e1f2a10")


def _error(code: ErrorCode, message: str, **data: Any) -> ToolResult[IfcUploadOutput]:
    return ToolResult[IfcUploadOutput](
        status="error",
        issues=[Issue(code=code, severity=Severity.ERROR, message=message, data=data)],
    )


def check_ifc_file(path: str | Path) -> ToolResult[IfcUploadOutput] | None:
    """Kiểm tra trước mọi tác dụng phụ. ``None`` = hợp lệ; ngược lại ``ToolResult`` lỗi."""
    path = Path(path)
    with path.open("rb") as stream:
        if b"ISO-10303-21;" not in stream.read(256).upper():
            return _error(
                ErrorCode.IFC_VALIDATION_FAILED, "File không phải IFC (thiếu header STEP)."
            )
    try:
        model = ifcopenshell.open(str(path))
    except (RuntimeError, OSError) as error:
        return _error(ErrorCode.IFC_VALIDATION_FAILED, f"Không đọc được file IFC: {error}")
    if model.schema != SUPPORTED_SCHEMA:
        return _error(
            ErrorCode.IFC_SCHEMA_UNSUPPORTED,
            f"Chỉ hỗ trợ IFC4; file là {model.schema}. Hãy xuất lại model ở IFC4.",
            schema=model.schema,
        )
    if not model.by_type("IfcBuildingStorey"):
        return _error(ErrorCode.IFC_VALIDATION_FAILED, "Model không có tầng (IfcBuildingStorey).")
    if not model.by_type("IfcSpace"):
        return _error(ErrorCode.IFC_VALIDATION_FAILED, "Model không có phòng (IfcSpace).")
    return None


def architecture_file_id(project_id: str, sha256: str) -> str:
    """``file_id`` tất định theo (project, nội dung) → đường dẫn Storage tất định."""
    return str(uuid.uuid5(FILE_ID_NAMESPACE, f"{project_id}:architecture:{sha256}"))


def ifc_upload_architecture(
    data: IfcUploadInput,
    *,
    client: Any,
    projects: ProjectStore | None = None,
    artifacts: ArtifactStore | None = None,
    object_rules: Iterable[ObjectRule] = (),
) -> ToolResult[IfcUploadOutput]:
    """Upload IFC kiến trúc (chỉ IFC4), tạo ``project_state`` (system tool, gọi từ API)."""
    projects = projects or ProjectStore(client)
    artifacts = artifacts or ArtifactStore(client)
    path = Path(data.local_path)
    rejected = check_ifc_file(path)
    if rejected is not None:
        log.warning(
            "ifc upload rejected",
            extra={"project_id": data.project_id, "error_code": rejected.issues[0].code},
        )
        return rejected

    content = path.read_bytes()
    sha256 = hashlib.sha256(content).hexdigest()
    reader = BuildingReader(path, sha256, object_rules)
    summary = reader.summary()
    file_id = architecture_file_id(data.project_id, sha256)
    object_path = f"{data.project_id}/architecture/{file_id}.ifc"

    try:
        state = projects.get_state(data.project_id)
    except KeyError:
        state = None
    if state is not None and state.architecture_file_id != file_id:
        raise VersionConflict(
            "Project đã có IFC kiến trúc khác; tạo project mới cho model khác.",
            {"architecture_file_id": state.architecture_file_id},
        )

    existing = (
        client.table("project_files").select("*").eq("id", file_id).limit(1).execute().data or []
    )
    if not existing:
        create_file_record(
            client,
            {
                "id": file_id,
                "project_id": data.project_id,
                "file_kind": "architecture",
                "original_name": Path(data.original_name).name or "architecture.ifc",
                "bucket": IFC_BUCKET,
                "object_path": object_path,
                "size_bytes": len(content),
                "sha256": sha256,
                "ifc_schema": SUPPORTED_SCHEMA,
                "status": "pending",
            },
        )
    upload = artifacts.upload(IFC_BUCKET, object_path, content)
    if not existing or existing[0]["status"] != "ready":
        set_file_status(client, file_id, "ready")
    if state is None:
        projects.create_state(data.project_id, architecture_file_id=file_id, model_revision=sha256)

    issues = summary_issues(summary)
    log.info(
        "ifc upload",
        extra={
            "project_id": data.project_id,
            "status": upload.status,
            "size": len(content),
            "storeys": len(summary.storeys),
            "spaces": sum(summary.space_count_by_type.values()),
        },
    )
    return ToolResult[IfcUploadOutput](
        status="ok",
        data=IfcUploadOutput(
            file_id=file_id,
            ifc_schema="IFC4",
            sha256=sha256,
            size_bytes=len(content),
            model_revision=sha256,
            storey_count=len(summary.storeys),
            space_count=sum(summary.space_count_by_type.values()),
            issues=issues,
        ),
        issues=issues,
    )
