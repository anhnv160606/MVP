"""Sinh layer IFC tất định từ approved revision (docs/architecture.md §6.1)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import ifcopenshell

from contracts.common import Dimensions, Stage
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from ifc_engine.writers.common import new_layer
from ifc_engine.writers.devices import write_devices
from ifc_engine.writers.panels import write_panels


def build_layer(
    stage: Stage,
    payload: PlacementPayload | PanelPlanPayload,
    sizes: Mapping[str, Dimensions],
    base_path: Path,
    output_path: Path,
    key: str,
) -> Path:
    """Ghi layer của ``stage`` ra ``output_path``. ``key`` (project_id) là tiền tố GlobalId tất định.

    ``sizes`` chỉ dùng cho ``devices`` (kích thước khối từ quy tắc lắp đặt); tủ dùng ``envelope_m``.
    Cùng (base, payload, sizes, key) → cùng nội dung file (byte-by-byte).
    """
    if stage == Stage.DEVICES and isinstance(payload, PlacementPayload):
        base = ifcopenshell.open(str(base_path))
        layer = new_layer(base, f"{key}:{stage}", f"layer_{stage}.ifc")
        write_devices(layer, payload.devices, sizes)
    elif stage == Stage.PANELS and isinstance(payload, PanelPlanPayload):
        base = ifcopenshell.open(str(base_path))
        layer = new_layer(base, f"{key}:{stage}", f"layer_{stage}.ifc")
        write_panels(layer, payload.panels)
    else:
        raise ValueError(f"Chưa hỗ trợ layer cho stage {stage}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.file.write(str(output_path))
    return output_path
