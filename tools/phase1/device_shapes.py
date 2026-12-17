"""Kích thước, hướng và hình của thiết bị trong một bản nháp (M18, docs/architecture.md §6.5).

Nơi duy nhất nối playbook và hình học phòng với thư viện ``ifc_engine/shapes``: ``placement_apply`` (IFC) và
``GET /projects/{id}/device-shapes`` (Workbench) dùng cùng các hàm này, nên hai bên khớp nhau.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Protocol

from contracts.common import Dimensions
from contracts.placement import PlacedDevice
from contracts.playbook import Luminaire, PlaybookSnapshot
from contracts.project import SpaceGeometry
from engines.validation.placements import select_mounting_rule
from ifc_engine.shapes import MountPose, Shape, ShapeSpec, build_shape, device_pose, select_shape

GeometryOf = Callable[[str], SpaceGeometry]


def luminaire_of(device: PlacedDevice, snapshot: PlaybookSnapshot) -> Luminaire | None:
    """Đèn catalog ghi trong ``properties.luminaire.id``."""
    info = device.properties.get("luminaire")
    key = info.get("id") if device.device_type == "light" and isinstance(info, dict) else None
    return next((x for x in snapshot.luminaires if x.luminaire_id == key), None) if key else None


def device_specs(
    devices: Iterable[PlacedDevice], snapshot: PlaybookSnapshot, poses: Mapping[str, MountPose]
) -> dict[str, ShapeSpec]:
    """Hình của từng thiết bị; loại chưa có hình thì vắng mặt."""
    specs = {}
    for device in devices:
        pose = poses.get(device.device_id)
        spec = select_shape(
            device, luminaire_of(device, snapshot), ceiling=pose is not None and pose.ceiling
        )
        if spec is not None:
            specs[device.device_id] = spec
    return specs


def device_size(
    device: PlacedDevice, snapshot: PlaybookSnapshot, space_types: Mapping[str, str | None]
) -> Dimensions | None:
    """Kích thước bao: của đèn catalog, nếu không có thì theo ``quy_tac_cao_do_lap_dat``; ``None`` khi playbook
    thiếu quy tắc."""
    lamp = luminaire_of(device, snapshot)
    if lamp is not None and lamp.diameter_m and lamp.depth_m:
        return Dimensions(width_m=lamp.diameter_m, height_m=lamp.diameter_m, depth_m=lamp.depth_m)
    rule = select_mounting_rule(
        snapshot.mounting_rules,
        device.device_type,
        device.terminal_class_id,
        space_types.get(device.space_id),
    )
    return rule.size_m if rule is not None else None


class WallSource(Protocol):
    """Phần của ``BuildingReader`` cần để đặt hình lên tường."""

    def space_geometry(self, space_id: str) -> SpaceGeometry: ...

    def wall_face_distance(
        self, wall_id: str, x: float, y: float, direction: tuple[float, float]
    ) -> float | None: ...


def device_poses(
    devices: Iterable[PlacedDevice],
    source: WallSource | None,
    geometry_of: GeometryOf | None = None,
) -> dict[str, MountPose]:
    """Hướng mặt trước của thiết bị có hình. ``geometry_of``: bản có cache của ``space_geometry``.
    Phòng không có hình học → vuông góc với ``yaw_deg``."""
    if source is None:
        return {}
    geometry_of = geometry_of or source.space_geometry
    rooms: dict[str, SpaceGeometry | None] = {}

    def face_distance(device: PlacedDevice, front: tuple[float, float]) -> float | None:
        at = device.position_m
        return source.wall_face_distance(device.host_id, at.x, at.y, front)

    poses = {}
    for device in devices:
        if select_shape(device) is None:
            continue
        if device.space_id not in rooms:
            try:
                rooms[device.space_id] = geometry_of(device.space_id)
            except ValueError:
                rooms[device.space_id] = None
        poses[device.device_id] = device_pose(device, rooms[device.space_id], face_distance)
    return poses


def mesh_json(shape: Shape) -> dict[str, Any]:
    return {
        "size_m": [shape.size.width_m, shape.size.height_m, shape.size.depth_m],
        "parts": [
            {
                "color": list(p.color.rgb),
                "opacity": p.color.opacity,
                "positions": [c for v in p.vertices for c in v],
                "indices": [i for t in p.triangles for i in t],
            }
            for p in shape.parts
        ],
    }


def device_shapes(
    devices: Iterable[PlacedDevice],
    snapshot: PlaybookSnapshot,
    space_types: Mapping[str, str | None],
    source: WallSource,
    geometry_of: GeometryOf | None = None,
) -> dict[str, Any]:
    """``shapes``: lưới dùng chung theo khóa; ``items``: ``device_id`` → khóa hình, góc quay, độ dời. Tọa độ IFC, mét.

    Thiết bị không có trong ``items`` (chưa có hình, playbook thiếu kích thước) được vẽ bằng ký hiệu."""
    devices = list(devices)
    poses = device_poses(devices, source, geometry_of)
    specs = device_specs(devices, snapshot, poses)
    shapes: dict[str, Any] = {}
    items: dict[str, Any] = {}
    for device in devices:
        spec, size = specs.get(device.device_id), device_size(device, snapshot, space_types)
        if spec is None or size is None:
            continue
        shape, pose = build_shape(spec, size), poses[device.device_id]
        if shape.key not in shapes:
            shapes[shape.key] = mesh_json(shape)
        items[device.device_id] = {
            "shape": shape.key,
            "rotation_deg": pose.rotation_deg,
            "shift_m": list(pose.shift_xy),
            "ceiling": pose.ceiling,
        }
    return {"shapes": shapes, "items": items}
