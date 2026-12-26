"""``panel_apply`` — system (docs/architecture.md §11.1 bước 2.12, §11.4). Không có trong toolset Agent.

Gọi từ ``Orchestrator.finalize`` (stage ``APPLYING``): sinh ``layer_panels`` (mỗi tủ một
``IfcElectricDistributionBoard`` hình hộp theo ``envelope_m``, ``Pset_MVP_Design.Status =
"preliminary"``), gộp base + layer đã duyệt của stage trước (``layer_devices``) + ``layer_panels``
thành working model, ``ifcopenshell.validate``. Đường dẫn và ``file_id`` tất định, upload
``upsert=false`` + so SHA-256 → chạy lại sau crash cho cùng kết quả (idempotent).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from contracts.common import ErrorCode, Stage, ToolResult
from contracts.panels import PanelPlanPayload
from contracts.placement import ApplyOutput
from database.errors import StoreConflict
from ifc_engine.layers import build_layer
from ifc_engine.merger import merge_layers
from ifc_engine.validator import validate_model
from tools.phase1.placement_apply import _file_id, _store_file

log = logging.getLogger(__name__)


def panel_apply(
    project_id: str,
    revision: Mapping[str, Any],
    *,
    client: Any,
    base_path: Path,
    upstream_layers: Sequence[Path],
    workdir: Path,
) -> tuple[ToolResult[ApplyOutput], list[dict[str, Any]]]:
    """Trả (kết quả, danh sách file cho RPC ``design_finalize_done``).

    ``upstream_layers``: layer đã duyệt của stage trước theo thứ tự gộp (``devices``)."""
    plan_id, version = str(revision["plan_id"]), int(revision["version"])
    payload = PanelPlanPayload.model_validate(revision["payload"])
    unlocated = sorted(p.name for p in payload.panels if p.location is None)
    if unlocated:
        raise StoreConflict(
            ErrorCode.PANEL_LOCATION_INVALID,
            "Tủ chưa có vị trí, không sinh được layer_panels",
            {"panels": unlocated},
        )
    folder = workdir / f"panels-{plan_id}-v{version}"
    layer_path = build_layer(
        Stage.PANELS, payload, {}, base_path, folder / "layer_panels.ifc", project_id
    )
    report = merge_layers(base_path, [*upstream_layers, layer_path], folder / "working_model.ifc")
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
        _file_id(project_id, "layer_panels", plan_id, version),
        "layer_panels",
        f"{project_id}/layers/panels/{plan_id}-v{version}.ifc",
        layer_bytes,
        "layer_panels.ifc",
    )
    working_id = _store_file(
        client,
        project_id,
        _file_id(project_id, "working_model", plan_id, version),
        "working_model",
        f"{project_id}/working/panels-{plan_id}-v{version}.ifc",
        (folder / "working_model.ifc").read_bytes(),
        "working_model.ifc",
    )
    changes = [
        c for c in revision.get("diff", {}).get("changes", []) if c.get("entity_type") == "panel"
    ]
    count = lambda kind: sum(1 for c in changes if c.get("change") == kind)  # noqa: E731
    issues = validation.base_warnings
    log.info(
        "panels applied",
        extra={
            "project_id": project_id,
            "stage": "panels",
            "panels": len(payload.panels),
            "base_warnings": len(issues),
            "elements": sum(report.element_counts.values()),
        },
    )
    output = ApplyOutput(
        stage=Stage.PANELS,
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
