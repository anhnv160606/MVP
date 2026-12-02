"""Đóng dấu ``Pset_MVP_Design`` của layer trước khi gộp IFC xuất (docs/architecture.md §15.1).

Thêm (không ghi đè thuộc tính đã có) ``ProjectId``, ``ExportId``, ``Stage``, ``EntityId`` và dữ liệu tuyến
(``CircuitId``, ``PanelName``, ``CircuitName``, ``Ib_A``, ``In_A``, ``Iz_A``, ``CableDesignation``, ``Length_m``,
``VoltageDrop_pct``, ``VerificationStatus``) tra theo ``OwnerId`` → ``DeviceId`` → ``PanelId`` của pset.
GlobalId giữ nguyên; cùng đầu vào → cùng byte.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import ifcopenshell

from ifc_engine.writers.common import EXTERNAL_REF

PSET = "Pset_MVP_Design"
# Khóa định danh thực thể trong pset của writer, theo thứ tự ưu tiên.
ENTITY_KEYS = (
    "DeviceId",
    "ProtectiveDeviceId",
    "SegmentId",
    "ContainmentId",
    "PanelId",
    "SizingId",
    "OwnerId",
)
LOOKUP_KEYS = ("OwnerId", "DeviceId", "PanelId")


def _nominal(model: Any, value: Any) -> Any:
    if isinstance(value, bool):
        return model.create_entity("IfcBoolean", value)
    if isinstance(value, int | float):
        return model.create_entity("IfcReal", float(value))
    return model.create_entity("IfcLabel", str(value))


def _existing(pset: Any) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for prop in pset.HasProperties or ():
        if prop.is_a("IfcPropertySingleValue"):
            nominal = prop.NominalValue
            values[prop.Name] = None if nominal is None else nominal.wrappedValue
    return values


def export_properties(
    existing: Mapping[str, Any],
    common: Mapping[str, Any],
    owners: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Thuộc tính §15.1 cần thêm cho một pset (bỏ khóa đã có và giá trị None)."""
    extra: dict[str, Any] = dict(common)
    entity = next((existing[k] for k in ENTITY_KEYS if existing.get(k) not in (None, "")), None)
    if entity is not None:
        extra["EntityId"] = entity
    for key in LOOKUP_KEYS:
        owner = owners.get(str(existing.get(key)))
        if owner:
            extra.update(owner)
            break
    return {k: v for k, v in extra.items() if v is not None and k not in existing}


def stamp_layer(
    source: Path,
    target: Path,
    *,
    common: Mapping[str, Any],
    owners: Mapping[str, Mapping[str, Any]],
) -> int:
    """Ghi bản sao layer có ``Pset_MVP_Design`` đủ trường §15.1; trả số pset được bổ sung."""
    model = ifcopenshell.open(str(source))
    stamped = 0
    for relation in sorted(model.by_type("IfcRelDefinesByProperties"), key=lambda r: r.GlobalId):
        pset = relation.RelatingPropertyDefinition
        if not pset.is_a("IfcPropertySet") or pset.Name != PSET:
            continue
        if all(getattr(o, "Description", None) == EXTERNAL_REF for o in relation.RelatedObjects):
            continue
        additions = export_properties(_existing(pset), common, owners)
        if not additions:
            continue
        new = [
            model.create_entity(
                "IfcPropertySingleValue", Name=name, NominalValue=_nominal(model, v)
            )
            for name, v in additions.items()
        ]
        pset.HasProperties = [*pset.HasProperties, *new]
        stamped += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    model.write(str(target))
    return stamped
