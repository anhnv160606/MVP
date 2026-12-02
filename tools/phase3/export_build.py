"""``export_build`` — system (docs/architecture.md §12.6, §15). Không có trong toolset Agent.

Gọi từ ``Orchestrator.export`` (stage ``export`` → RUNNING) sau khi ``sizing`` đã duyệt:

1. Đóng dấu ``Pset_MVP_Design`` (§15.1: ``ProjectId``, ``ExportId``, ``Stage``, ``EntityId``, số liệu tuyến)
   trên bản sao ``layer_devices``, ``layer_panels`` cuối, ``layer_routing`` (``ifc_engine/export_model.py``).
2. ``merge_layers(base, [devices, panels, routing])`` → ``model.ifc``, ``ifcopenshell.validate``; lỗi ở phần
   tử hệ thống → ``IFC_VALIDATION_FAILED`` (export ``FAILED``, không upload).
3. ``cable_schedule.csv`` (§15.3) và ``boq.csv`` (§15.4), UTF-8 có BOM (``exports/``).
4. Upload theo đường dẫn tất định ``{project}/exports/{export_id}/…`` (``upsert=false`` + so SHA-256),
   ``project_files`` + ``artifacts`` (stage ``export``), trả ``ExportManifest``.

``export_id`` = UUIDv5 của (project, revision nguồn, playbook) → xuất lại cùng nguồn cho cùng
``export_id``, cùng file, cùng byte (idempotent).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from contracts.common import (
    ArtifactRef,
    ErrorCode,
    Issue,
    RevisionRef,
    ValidationReport,
    canonical_json,
)
from contracts.exports import ExportManifest
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.playbook import PlaybookSnapshot
from contracts.project import Storey
from contracts.routing import RoutingPayload
from contracts.sizing import SizingPayload
from database.artifact_store import ArtifactStore
from database.errors import StoreConflict
from database.project_store import create_file_record, set_file_status
from exports.boq import build_boq
from exports.cable_schedule import build_cable_schedule, line_verification
from exports.csv_format import ExportDataError
from ifc_engine.export_model import stamp_layer
from ifc_engine.merger import merge_layers
from ifc_engine.validator import validate_model
from tools.phase1.placement_apply import _store_file

log = logging.getLogger(__name__)

EXPORT_NAMESPACE = uuid.UUID("0b7c4e52-5d0f-4c11-9a3e-2f6d8e1a4c93")
ARTIFACT_BUCKET = "artifacts"
STAGE = "export"
# layer → giá trị ``Stage`` trong Pset_MVP_Design (stage sinh ra layer đó)
LAYER_STAGES: tuple[tuple[str, str], ...] = (
    ("layer_devices", "devices"),
    ("layer_panels", "sizing"),
    ("layer_routing", "sizing"),
)


def export_id_for(project_id: str, sources: Sequence[RevisionRef], playbook_revision: str) -> str:
    key = canonical_json(
        {
            "project_id": project_id,
            "playbook_revision": playbook_revision,
            "sources": [s.model_dump(mode="json") for s in sources],
        }
    )
    return str(uuid.uuid5(EXPORT_NAMESPACE, key))


def export_plan_id(project_id: str) -> str:
    """plan_id của revision ``export`` đầu tiên (MVP: một plan mỗi stage)."""
    return str(uuid.uuid5(EXPORT_NAMESPACE, f"{project_id}:plan"))


def export_file_id(project_id: str, export_id: str, name: str) -> str:
    return str(uuid.uuid5(EXPORT_NAMESPACE, f"{project_id}:{export_id}:{name}"))


def export_object_path(project_id: str, export_id: str, name: str) -> str:
    return f"{project_id}/exports/{export_id}/{name}"


@dataclass(frozen=True)
class ExportInputs:
    project_id: str
    plan_id: str  # revision export sẽ lưu (artifact gắn plan/version này)
    version: int
    sources: list[RevisionRef]  # devices, panels, routing, sizing đã duyệt
    playbook_revision: str
    base_path: Path
    layers: Mapping[str, Path]  # layer_devices, layer_panels, layer_routing
    placement: PlacementPayload
    panels: PanelPlanPayload
    routing: RoutingPayload
    sizing: SizingPayload
    snapshot: PlaybookSnapshot
    storeys: list[Storey]
    sld: list[ArtifactRef]
    created_at: str


def owner_properties(
    panels: PanelPlanPayload, sizing: SizingPayload, snapshot: PlaybookSnapshot
) -> dict[str, dict[str, Any]]:
    """Số liệu §15.1 theo id tuyến (circuit/feeder), thiết bị (mạch chứa nó) và tủ."""
    status: dict[tuple[str, str], str] = {
        (i.category, i.catalog_id): i.verification_status for i in snapshot.catalog
    }
    names = {p.panel_id: p.name for p in panels.panels}
    circuits = {c.circuit_id: c for c in panels.circuits}
    feeders = {f.feeder_id: f for f in panels.feeders}
    owners: dict[str, dict[str, Any]] = {}
    for selection in sizing.panel_selections:
        owners[selection.panel_id] = {
            "PanelName": names.get(selection.panel_id),
            "VerificationStatus": status.get(("cabinet", selection.cabinet_catalog_id)),
        }
    for circuit in panels.circuits:
        for device_id in circuit.device_ids:
            owners[device_id] = {
                "CircuitId": circuit.circuit_id,
                "PanelName": names.get(circuit.panel_id),
                "CircuitName": circuit.name,
            }
    for line in sizing.lines:
        circuit = circuits.get(line.owner_id)
        feeder = feeders.get(line.owner_id)
        panel_id = circuit.panel_id if circuit else (feeder.upstream_panel_id if feeder else None)
        owners[line.owner_id] = {
            "CircuitId": line.owner_id if line.owner_type == "circuit" else None,
            "PanelName": names.get(panel_id or ""),
            "CircuitName": circuit.name if circuit else (feeder.name if feeder else None),
            "Ib_A": line.ib_a,
            "In_A": line.protection.in_a,
            "Iz_A": line.overload.iz_a,
            "CableDesignation": line.cable.designation,
            "Length_m": line.length_m,
            "VoltageDrop_pct": line.voltage_drop.du_total_pct,
            "VerificationStatus": line_verification(line, status),
        }
    return owners


def _store_csv(
    client: Any, inputs: ExportInputs, export_id: str, name: str, kind: str, data: bytes
) -> str:
    """``project_files`` + Storage bucket ``artifacts`` (idempotent theo SHA-256)."""
    project_id = inputs.project_id
    file_id = export_file_id(project_id, export_id, name)
    rows = (
        client.table("project_files").select("id,status").eq("id", file_id).limit(1).execute().data
    )
    path = export_object_path(project_id, export_id, name)
    if not rows:
        create_file_record(
            client,
            {
                "id": file_id,
                "project_id": project_id,
                "file_kind": kind,
                "original_name": name,
                "bucket": ARTIFACT_BUCKET,
                "object_path": path,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "status": "pending",
            },
        )
    ArtifactStore(client).upload(ARTIFACT_BUCKET, path, data, "text/csv; charset=utf-8")
    if not rows or rows[0]["status"] != "ready":
        set_file_status(client, file_id, "ready")
    return file_id


def _artifact(
    store: ArtifactStore, inputs: ExportInputs, kind: str, file_id: str, data: bytes
) -> ArtifactRef:
    existing = next(
        (
            r
            for r in store.list(inputs.project_id, stage=STAGE, kind=kind)
            if str(r.get("plan_id")) == inputs.plan_id
            and int(r.get("version") or 0) == inputs.version
            and str(r.get("file_id")) == file_id
            and r.get("status") == "ready"
        ),
        None,
    )
    if existing is None:
        existing = store.set(
            inputs.project_id,
            {
                "stage": STAGE,
                "plan_id": inputs.plan_id,
                "version": inputs.version,
                "kind": kind,
                "file_id": file_id,
                "status": "ready",
                "content_hash": hashlib.sha256(data).hexdigest(),
            },
        )["row"]
    artifact_id = str(existing["id"])
    return ArtifactRef(
        artifact_id=artifact_id,
        kind=kind,  # type: ignore[arg-type]
        status="ready",
        file_id=file_id,
        download_url=f"/projects/{inputs.project_id}/artifacts/{artifact_id}/download",
    )


def export_build(
    inputs: ExportInputs, *, client: Any, workdir: Path
) -> tuple[ExportManifest, list[Issue]]:
    """Trả (manifest, issue cảnh báo). Lỗi dữ liệu → ``StoreConflict`` với mã §8.5."""
    project_id = inputs.project_id
    export_id = export_id_for(project_id, inputs.sources, inputs.playbook_revision)
    folder = workdir / export_id
    owners = owner_properties(inputs.panels, inputs.sizing, inputs.snapshot)
    stamped: list[Path] = []
    for kind, stage in LAYER_STAGES:
        target = folder / f"{kind}.ifc"
        stamp_layer(
            inputs.layers[kind],
            target,
            common={"ProjectId": project_id, "ExportId": export_id, "Stage": stage},
            owners=owners,
        )
        stamped.append(target)
    model_path = folder / "model.ifc"
    try:
        report = merge_layers(inputs.base_path, stamped, model_path)
    except ValueError as error:
        raise StoreConflict(ErrorCode.IFC_VALIDATION_FAILED, str(error), {}) from error
    validation = validate_model(
        model_path,
        first_system_step_id=report.first_system_step_id,
        system_global_ids=report.system_global_ids,
    )
    if not validation.valid:
        raise StoreConflict(
            ErrorCode.IFC_VALIDATION_FAILED,
            "Model xuất có lỗi ở phần tử hệ thống sinh",
            {"errors": [i.message for i in validation.system_errors[:20]]},
        )
    try:
        schedule = build_cable_schedule(
            inputs.panels, inputs.routing, inputs.sizing, inputs.placement, inputs.snapshot
        )
        boq = build_boq(
            inputs.panels,
            inputs.routing,
            inputs.sizing,
            inputs.placement,
            inputs.snapshot,
            inputs.storeys,
        )
    except ExportDataError as error:
        raise StoreConflict(error.code, str(error), error.details) from error
    model = model_path.read_bytes()
    ifc_file = _store_file(
        client,
        project_id,
        export_file_id(project_id, export_id, "model.ifc"),
        "export_ifc",
        export_object_path(project_id, export_id, "model.ifc"),
        model,
        "model.ifc",
    )
    schedule_file = _store_csv(
        client, inputs, export_id, "cable_schedule.csv", "cable_schedule_csv", schedule
    )
    boq_file = _store_csv(client, inputs, export_id, "boq.csv", "boq_csv", boq.content)
    store = ArtifactStore(client)
    manifest = ExportManifest(
        export_id=export_id,
        sources=inputs.sources,
        ifc=_artifact(store, inputs, "ifc_export", ifc_file, model),
        sld=inputs.sld,
        cable_schedule=_artifact(store, inputs, "cable_schedule", schedule_file, schedule),
        boq=_artifact(store, inputs, "boq", boq_file, boq.content),
        ifc_validation=ValidationReport(
            valid=validation.valid,
            validated_payload_hash=hashlib.sha256(model).hexdigest(),
            issues=[*validation.system_errors, *validation.base_warnings],
            checked_rules=validation.checked,
        ),
        created_at=inputs.created_at,
    )
    log.info(
        "export built",
        extra={
            "project_id": project_id,
            "export_id": export_id,
            "elements": sum(report.element_counts.values()),
            "cable_rows": len(inputs.sizing.lines),
            "boq_rows": len(boq.rows),
        },
    )
    return manifest, [*boq.issues, *validation.base_warnings]
