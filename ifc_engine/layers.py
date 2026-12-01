"""Sinh layer IFC tất định từ approved revision (docs/architecture.md §6.1)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import ifcopenshell

from contracts.common import Dimensions, Stage
from contracts.placement import PlacementPayload
from ifc_engine.writers.common import new_layer
from ifc_engine.writers.devices import write_devices


def build_layer(
    stage: Stage,
    payload: PlacementPayload,
    sizes: Mapping[str, Dimensions],
    base_path: Path,
    output_path: Path,
    key: str,
) -> Path:
    """Ghi layer của ``stage`` ra ``output_path``. ``key`` (project_id) là tiền tố GlobalId tất định.

    Cùng (base, payload, sizes, key) → cùng nội dung file (byte-by-byte).
    """
    if stage != Stage.DEVICES:
        raise ValueError(f"Chưa hỗ trợ layer cho stage {stage}")
    base = ifcopenshell.open(str(base_path))
    layer = new_layer(base, f"{key}:{stage}", f"layer_{stage}.ifc")
    write_devices(layer, payload.devices, sizes)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.file.write(str(output_path))
    return output_path
