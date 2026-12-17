"""Thư viện hình thiết bị dùng chung cho IFC và Workbench (M18, docs/architecture.md §6.5)."""

from ifc_engine.shapes.cabinet import Slot, build_cabinet, front_shift_m
from ifc_engine.shapes.catalog import ShapeSpec, build_shape, select_shape
from ifc_engine.shapes.mesh import Color, Part, Shape
from ifc_engine.shapes.pose import (
    FaceDistance,
    MountPose,
    device_pose,
    is_outside,
    on_ceiling,
    wall_pose,
)

__all__ = [
    "Color",
    "FaceDistance",
    "MountPose",
    "Part",
    "Shape",
    "ShapeSpec",
    "Slot",
    "build_cabinet",
    "build_shape",
    "device_pose",
    "front_shift_m",
    "is_outside",
    "on_ceiling",
    "select_shape",
    "wall_pose",
]
