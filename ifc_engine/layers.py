"""Sinh layer IFC tất định từ approved revision (docs/architecture.md §6.1)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import ifcopenshell

from contracts.common import Dimensions, Stage
from contracts.panels import PanelPlanPayload
from contracts.placement import PlacementPayload
from contracts.routing import RoutingPayload
from contracts.sizing import SizingPayload
from ifc_engine.ids import deterministic_global_id
from ifc_engine.shapes import MountPose, ShapeSpec
from ifc_engine.writers.common import new_layer
from ifc_engine.writers.devices import write_devices
from ifc_engine.writers.panels import PanelDevice, write_panels
from ifc_engine.writers.routing import (
    CarrierSection,
    DeviceRef,
    RoutingLayerResult,
    write_routing,
)


def build_layer(
    stage: Stage,
    payload: PlacementPayload | PanelPlanPayload,
    sizes: Mapping[str, Dimensions],
    base_path: Path,
    output_path: Path,
    key: str,
    poses: Mapping[str, MountPose] | None = None,
    specs: Mapping[str, ShapeSpec] | None = None,
) -> Path:
    """Ghi layer của ``stage`` ra ``output_path``. ``key`` (project_id) là tiền tố GlobalId tất định.

    ``sizes`` chỉ dùng cho ``devices`` (kích thước từ quy tắc lắp đặt), ``poses`` và ``specs`` cũng vậy
    (hướng mặt trước, hình đã chọn); tủ dùng ``envelope_m``. Cùng (base, payload, sizes, key, poses, specs) → cùng nội dung file (byte-by-byte).
    """
    if stage == Stage.DEVICES and isinstance(payload, PlacementPayload):
        base = ifcopenshell.open(str(base_path))
        layer = new_layer(base, f"{key}:{stage}", f"layer_{stage}.ifc")
        write_devices(layer, payload.devices, sizes, poses, specs)
    elif stage == Stage.PANELS and isinstance(payload, PanelPlanPayload):
        base = ifcopenshell.open(str(base_path))
        layer = new_layer(base, f"{key}:{stage}", f"layer_{stage}.ifc")
        write_panels(layer, payload.panels)
    else:
        raise ValueError(f"Chưa hỗ trợ layer cho stage {stage}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    layer.file.write(str(output_path))
    return output_path


def panel_devices(panels: PanelPlanPayload, sizing: SizingPayload) -> list[PanelDevice]:
    """Thiết bị bảo vệ của mỗi tủ theo kết quả sizing (§12.6 bước 1).

    CB tổng (``PanelSelection.main_protection``), CB mạch nhánh (tủ của mạch), CB đầu feeder (tủ phía
    trên; feeder từ điểm đấu nối nguồn → đặt ở tủ phía dưới), RCCB của nhóm ``shared_rccb``."""
    circuits = {c.circuit_id: c for c in panels.circuits}
    feeders = {f.feeder_id: f for f in panels.feeders}
    groups = {g.rcd_group_id: g for g in panels.rcd_groups}
    names = {p.panel_id: p.name for p in panels.panels}
    devices = [
        PanelDevice(s.panel_id, "main", s.panel_id, f"CB tổng {names.get(s.panel_id, '')}".strip(),
                    s.main_protection)
        for s in sizing.panel_selections
    ]  # fmt: skip
    for line in sizing.lines:
        if line.owner_type == "circuit" and line.owner_id in circuits:
            c = circuits[line.owner_id]
            devices.append(
                PanelDevice(c.panel_id, "circuit", c.circuit_id, c.name, line.protection, c.number)
            )
        elif line.owner_type == "feeder" and line.owner_id in feeders:
            f = feeders[line.owner_id]
            panel_id = f.upstream_panel_id or f.downstream_panel_id
            devices.append(PanelDevice(panel_id, "feeder", f.feeder_id, f.name, line.protection))
    for selection in sizing.rcd_selections:
        group = groups.get(selection.rcd_group_id)
        if selection.protection is not None and group is not None:
            devices.append(
                PanelDevice(
                    group.panel_id, "rcd", group.rcd_group_id, group.name, selection.protection
                )
            )
    return devices


def device_refs(project_key: str, placement: PlacementPayload) -> dict[str, DeviceRef]:
    """GlobalId thiết bị/port ở layer ``devices`` (cùng quy tắc với ``write_devices``)."""
    return {
        d.device_id: DeviceRef(
            global_id=d.ifc_global_id,
            ifc_class=d.ifc_class,
            port_global_id=deterministic_global_id(f"{project_key}:devices", d.device_id, "port"),
        )
        for d in placement.devices
    }


def build_design_layers(
    *,
    base_path: Path,
    folder: Path,
    key: str,
    panels: PanelPlanPayload,
    routing: RoutingPayload,
    sizing: SizingPayload,
    placement: PlacementPayload,
    carriers: Mapping[str, CarrierSection],
) -> tuple[Path, Path, RoutingLayerResult]:
    """Layer cuối khi duyệt ``sizing`` (§12.6 ``design_apply``): ``layer_panels`` sinh lại với tủ thật và
    thiết bị bảo vệ, ``layer_routing`` với cáp, ống/máng, mạch, port. Cùng đầu vào → cùng byte."""
    base = ifcopenshell.open(str(base_path))
    panels_layer = new_layer(base, f"{key}:{Stage.PANELS}", "layer_panels.ifc")
    selections = {s.panel_id: s for s in sizing.panel_selections}
    write_panels(panels_layer, panels.panels, selections, panel_devices(panels, sizing))
    routing_layer = new_layer(base, f"{key}:{Stage.ROUTING}", "layer_routing.ifc")
    result = write_routing(
        routing_layer,
        project_key=key,
        panels=panels,
        routing=routing,
        sizing=sizing,
        devices=device_refs(key, placement),
        carriers=carriers,
    )
    folder.mkdir(parents=True, exist_ok=True)
    panels_path, routing_path = folder / "layer_panels.ifc", folder / "layer_routing.ifc"
    panels_layer.file.write(str(panels_path))
    routing_layer.file.write(str(routing_path))
    return panels_path, routing_path, result
