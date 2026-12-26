"""``placement_apply`` — system (docs/architecture.md §10.3, §6). Không có trong toolset Agent.

Gọi từ ``Orchestrator.finalize`` (stage ``APPLYING``): sinh ``layer_devices`` từ approved revision,
upload (đường dẫn + ``file_id`` tất định, ``upsert=false`` + so SHA-256), gộp base + layer thành
working model, ``ifcopenshell.validate``. Chạy lại sau crash cho cùng kết quả (idempotent).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from contracts.common import Dimensions, ErrorCode, Stage, ToolResult
from contracts.placement import ApplyOutput, PlacementPayload
from contracts.playbook import PlaybookSnapshot
from database.artifact_store import ArtifactStore
from database.errors import StoreConflict
from database.project_store import create_file_record, set_file_status
from ifc_engine.layers import build_layer
from ifc_engine.merger import merge_layers
from ifc_engine.validator import validate_model
from tools.phase1.device_shapes import WallSource, device_poses, device_size, device_specs

log = logging.getLogger(__name__)

IFC_BUCKET = "ifc-files"
FILE_NAMESPACE = uuid.UUID("2d0c7f5e-8b1a-4f3e-9c6d-5a4b3e2f1d0c")


def _file_id(project_id: str, kind: str, plan_id: str, version: int) -> str:
    return str(uuid.uuid5(FILE_NAMESPACE, f"{project_id}:{kind}:{plan_id}:v{version}"))


def _store_file(
    client: Any, project_id: str, file_id: str, kind: str, object_path: str, data: bytes, name: str
) -> str:
    """``project_files`` + Storage, idempotent: dòng/object đã có với cùng SHA-256 → giữ nguyên."""
    rows = (
        client.table("project_files").select("id,status").eq("id", file_id).limit(1).execute().data
    )
    if not rows:
        create_file_record(
            client,
            {
                "id": file_id,
                "project_id": project_id,
                "file_kind": kind,
                "original_name": name,
                "bucket": IFC_BUCKET,
                "object_path": object_path,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "ifc_schema": "IFC4",
                "status": "pending",
            },
        )
    ArtifactStore(client).upload(IFC_BUCKET, object_path, data)
    if not rows or rows[0]["status"] != "ready":
        set_file_status(client, file_id, "ready")
    return file_id


def representation_sizes(
    payload: PlacementPayload, snapshot: PlaybookSnapshot, space_types: Mapping[str, str | None]
) -> dict[str, Dimensions]:
    sizes: dict[str, Dimensions] = {}
    for device in payload.devices:
        size = device_size(device, snapshot, space_types)
        if size is None:
            raise StoreConflict(
                ErrorCode.PLAYBOOK_MISSING_DATA,
                f"Playbook thiếu quy tắc lắp đặt cho {device.device_type}",
                {"device_id": device.device_id},
            )
        sizes[device.device_id] = size
    return sizes


def placement_apply(
    project_id: str,
    revision: Mapping[str, Any],
    *,
    client: Any,
    base_path: Path,
    snapshot: PlaybookSnapshot,
    space_types: Mapping[str, str | None],
    workdir: Path,
    walls: WallSource | None = None,
) -> tuple[ToolResult[ApplyOutput], list[dict[str, Any]]]:
    """Trả (kết quả, danh sách file cho RPC ``design_finalize_done``)."""
    plan_id, version = str(revision["plan_id"]), int(revision["version"])
    payload = PlacementPayload.model_validate(revision["payload"])
    sizes = representation_sizes(payload, snapshot, space_types)
    folder = workdir / f"devices-{plan_id}-v{version}"
    poses = device_poses(payload.devices, walls)
    layer_path = build_layer(
        Stage.DEVICES,
        payload,
        sizes,
        base_path,
        folder / "layer_devices.ifc",
        project_id,
        poses,
        device_specs(payload.devices, snapshot, poses),
    )
    report = merge_layers(base_path, [layer_path], folder / "working_model.ifc")
    validation = validate_model(
        folder / "working_model.ifc",
        first_system_step_id=report.first_system_step_id,
        system_global_ids=report.system_global_ids,
    )
    if not validation.valid:
        raise StoreConflict(
            ErrorCode.IFC_VALIDATION_FAILED,
            "Model gộp có lỗi ở phần tử hệ thống sinh",
            {"errors": [i.message for i in validation.system_errors[:20]]},
        )
    layer_bytes = layer_path.read_bytes()
    layer_id = _store_file(
        client,
        project_id,
        _file_id(project_id, "layer_devices", plan_id, version),
        "layer_devices",
        f"{project_id}/layers/devices/{plan_id}-v{version}.ifc",
        layer_bytes,
        "layer_devices.ifc",
    )
    working_id = _store_file(
        client,
        project_id,
        _file_id(project_id, "working_model", plan_id, version),
        "working_model",
        f"{project_id}/working/devices-{plan_id}-v{version}.ifc",
        (folder / "working_model.ifc").read_bytes(),
        "working_model.ifc",
    )
    changes = revision.get("diff", {}).get("changes", [])
    count = lambda kind: sum(1 for c in changes if c.get("change") == kind)  # noqa: E731
    issues = validation.base_warnings
    log.info(
        "placement applied",
        extra={
            "project_id": project_id,
            "stage": "devices",
            "devices": len(payload.devices),
            "base_warnings": len(issues),
            "elements": sum(report.element_counts.values()),
        },
    )
    output = ApplyOutput(
        stage=Stage.DEVICES,
        plan_id=plan_id,
        version=version,
        layer_file_id=layer_id,
        working_model_file_id=working_id,
        created=count("added"),
        updated=count("modified"),
        removed=count("removed"),
        issues=issues,
    )
    files = [
        {
            "kind": "ifc_layer",
            "file_id": layer_id,
            "content_hash": hashlib.sha256(layer_bytes).hexdigest(),
        }
    ]
    return ToolResult[ApplyOutput](status="ok", data=output, issues=issues), files
