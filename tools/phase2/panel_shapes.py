"""Hình tủ điện và thiết bị bảo vệ của bản nháp cho tab 3D (M18, docs/architecture.md §6.5).

Dùng cùng ``arrange()`` với ``write_panels()`` nên khớp với file IFC.
"""

from __future__ import annotations

import math
from typing import Any

from contracts.panels import PanelPlanPayload
from contracts.sizing import SizingPayload
from ifc_engine.layers import panel_devices
from ifc_engine.shapes import front_shift_m
from ifc_engine.writers.panels import arrange
from tools.phase1.device_shapes import mesh_json


def panel_shapes(panels: PanelPlanPayload, sizing: SizingPayload | None) -> dict[str, Any]:
    """``shapes`` và ``items`` như ``device_shapes()``, khóa ``items`` là ``panel_id``. ``inner``: thiết bị trong tủ, vị trí
    theo hệ tọa độ của tủ. Chưa có ``sizing`` (hoặc tủ chưa chọn vỏ) → kích thước dự kiến, tủ rỗng."""
    selections = {s.panel_id: s for s in sizing.panel_selections} if sizing else {}
    devices = panel_devices(panels, sizing) if sizing else []
    shapes: dict[str, Any] = {}
    items: dict[str, Any] = {}
    for panel in panels.panels:
        if panel.location is None:
            continue
        chosen = selections.get(panel.panel_id)
        shape, placed = arrange(
            chosen.cabinet_dimensions_m if chosen else panel.envelope_m,
            [d for d in devices if chosen and d.panel_id == panel.panel_id],
            chosen.modules_available if chosen else 0.0,
        )
        for used in (shape, *(slot.shape for _, slot in placed)):
            if used.key not in shapes:
                shapes[used.key] = mesh_json(used)
        yaw = math.radians(panel.location.orientation.yaw_deg)
        shift = front_shift_m(panel.location.mounting)
        items[panel.panel_id] = {
            "shape": shape.key,
            "rotation_deg": (panel.location.orientation.yaw_deg - 90.0) % 360.0,
            "shift_m": [round(shift * math.cos(yaw), 6), round(shift * math.sin(yaw), 6)],
            "ceiling": False,
            "inner": [{"shape": s.shape.key, "at_m": list(s.at_m)} for _, s in placed],
        }
    return {"shapes": shapes, "items": items}
