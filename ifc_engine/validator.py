"""Kiểm tra model IFC (docs/architecture.md §6.3): ``ifcopenshell.validate`` + quy tắc dự án.

Lỗi ở thực thể do hệ thống sinh (STEP id ≥ ``first_system_step_id``) → ``system_errors`` (fail);
lỗi có sẵn của file kiến trúc gốc → ``base_warnings`` (chỉ cảnh báo, liệt kê trong evidence).
Quy tắc dự án cho phần tử hệ thống: đúng một ``IfcBuildingStorey``, có ``Body``.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.validate

from contracts.artifacts import IfcValidationReport
from contracts.common import ErrorCode, Issue, Severity


def _issue(message: str, severity: Severity, entity_id: str | None = None) -> Issue:
    return Issue(
        code=ErrorCode.IFC_VALIDATION_FAILED,
        severity=severity,
        message=message[:500],
        entity_type="ifc",
        entity_id=entity_id,
    )


def _step_id(instance: Any) -> int | None:
    try:
        return int(instance.id())
    except (AttributeError, TypeError, ValueError):
        return None


def validate_model(
    path: Path, *, first_system_step_id: int, system_global_ids: Iterable[str]
) -> IfcValidationReport:
    model = ifcopenshell.open(str(path))
    logger = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(model, logger)
    system_errors: list[Issue] = []
    base_warnings: list[Issue] = []
    for statement in logger.statements:
        step = _step_id(statement.get("instance"))
        text = f"{statement.get('attribute') or ''}: {statement.get('message', '')}".strip()
        if step is not None and step >= first_system_step_id:
            system_errors.append(_issue(text, Severity.ERROR))
        else:
            base_warnings.append(_issue(text, Severity.WARNING))

    for global_id in sorted(set(system_global_ids)):
        element = model.by_guid(global_id)
        if not element.is_a("IfcElement"):
            continue
        storeys = [
            rel.RelatingStructure
            for rel in element.ContainedInStructure
            if rel.RelatingStructure.is_a("IfcBuildingStorey")
        ]
        if len(storeys) != 1:
            system_errors.append(
                _issue(
                    f"{global_id} nằm trong {len(storeys)} tầng (cần đúng 1)",
                    Severity.ERROR,
                    global_id,
                )
            )
        representations = element.Representation.Representations if element.Representation else ()
        if not any(r.RepresentationIdentifier == "Body" for r in representations):
            system_errors.append(
                _issue(f"{global_id} thiếu biểu diễn Body", Severity.ERROR, global_id)
            )
    return IfcValidationReport(
        valid=not system_errors,
        system_errors=system_errors,
        base_warnings=base_warnings,
        checked=["ifcopenshell.validate", "storey_containment", "body_representation"],
    )
