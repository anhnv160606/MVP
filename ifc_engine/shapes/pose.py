"""Hướng mặt trước và điểm neo của thiết bị gắn tường (docs/architecture.md §6.5).

``orientation.yaw_deg`` của thiết bị gắn tường là hướng **dọc** tường, không cho biết phía nào là phòng.
Hàm ở đây tìm phía đó từ hình học phòng và tường chủ. Chỉ dùng để vẽ: không đổi ``position_m``,
``yaw_deg`` hay kết quả engine.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from contracts.placement import PlacedDevice
from contracts.project import SpaceGeometry
from ifc_engine.geometry import point_in_polygon

PROBE_M = 0.03  # dò hai bên điểm đặt để biết phía nào là phòng
ON_AXIS_M = 0.005
CEILING_TOL_M = 0.1
MIN_SHIFT_M = 0.0005  # sai lệch làm tròn tọa độ, không phải chìm trong tường
ROUND_M = 6
OUTSIDE_KEYS = ("appliance", "terminal_point", "supply")


# (thiết bị, vector mặt trước) → khoảng (m) từ điểm đặt tới mặt tường chủ phía đó; None = không đo được
FaceDistance = Callable[[PlacedDevice, tuple[float, float]], float | None]


@dataclass(frozen=True)
class MountPose:
    front_deg: float  # hướng mặt trước trong mặt bằng, hệ tọa độ thế giới
    shift_m: float = 0.0  # dời hình theo mặt trước khi điểm đặt nằm trong lòng tường
    ceiling: bool = False  # gắn trần: mặt trước hướng xuống, chỉ quay theo yaw_deg

    @property
    def rotation_deg(self) -> float:
        """Góc quay quanh Z đưa trục Y của hình về mặt trước."""
        return (self.front_deg - 90.0) % 360.0

    @property
    def shift_xy(self) -> tuple[float, float]:
        a = math.radians(self.front_deg)
        return round(self.shift_m * math.cos(a), ROUND_M), round(
            self.shift_m * math.sin(a), ROUND_M
        )


def is_outside(device: PlacedDevice) -> bool:
    """Thiết bị ở mặt ngoài nhà (M13): mặt trước quay ra ngoài."""
    return any(
        isinstance(info, dict) and bool(info.get("outside"))
        for info in (device.properties.get(key) for key in OUTSIDE_KEYS)
    )


def on_ceiling(device: PlacedDevice, geometry: SpaceGeometry | None) -> bool:
    """Đèn luôn gắn trần; hộp nối, điểm chờ gắn trần khi không thuộc tường nào và nằm ở cao độ trần."""
    if device.device_type == "light":
        return True
    if device.device_type != "junction_box" or geometry is None:
        return False
    if any(w.wall_id == device.host_id for w in geometry.walls):
        return False
    top = geometry.ceiling_z_at(device.position_m.x, device.position_m.y)
    return top is not None and device.position_m.z >= top - CEILING_TOL_M


def device_pose(
    device: PlacedDevice,
    geometry: SpaceGeometry | None,
    face_distance: FaceDistance | None = None,
) -> MountPose:
    if on_ceiling(device, geometry):
        return MountPose((device.orientation.yaw_deg + 90.0) % 360.0, ceiling=True)
    return wall_pose(device, geometry, face_distance)


def wall_pose(
    device: PlacedDevice,
    geometry: SpaceGeometry | None,
    face_distance: FaceDistance | None = None,
) -> MountPose:
    """Mặt trước vuông góc với tường chủ, quay về phía phòng (hoặc ra ngoài nhà).

    Góc kỹ sư nhập lệch khỏi tường không làm hình quay theo. Không có hình học tường → vuông góc với
    ``yaw_deg``. ``face_distance``: khoảng từ điểm đặt tới mặt tường chủ; biên phòng trong IFC có khi nằm
    trong lòng tường, khi đó hình được dời ra mặt tường."""
    x, y = device.position_m.x, device.position_m.y
    along = math.radians(device.orientation.yaw_deg)
    wall = None
    if geometry is not None:
        wall = next((w for w in geometry.walls if w.wall_id == device.host_id), None)
    if wall is not None and math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y) > 0:
        along = math.atan2(wall.end.y - wall.start.y, wall.end.x - wall.start.x)
    nx, ny = -math.sin(along), math.cos(along)
    outside = is_outside(device)
    side = 0
    polygon = [(p.x, p.y) for p in geometry.footprint] if geometry is not None else []

    def room_side(reach: float) -> int:
        left = point_in_polygon((x + nx * reach, y + ny * reach), polygon)
        right = point_in_polygon((x - nx * reach, y - ny * reach), polygon)
        return int(left) - int(right)

    if polygon:
        side = room_side(PROBE_M) * (-1 if outside else 1)
    if not side and wall is not None:
        offset = (x - wall.start.x) * nx + (y - wall.start.y) * ny
        if abs(offset) > ON_AXIS_M:
            side = 1 if offset > 0 else -1
        elif polygon:  # điểm đặt nằm ở trục tường
            side = room_side(wall.thickness_m / 2 + PROBE_M) * (-1 if outside else 1)
    side = side or 1
    front = round(math.degrees(math.atan2(ny * side, nx * side)) % 360, 6)
    shift = 0.0
    if wall is not None and face_distance is not None:
        found = face_distance(device, (nx * side, ny * side))
        if found is not None and MIN_SHIFT_M < found <= wall.thickness_m + ON_AXIS_M:
            shift = round(found, ROUND_M)
    return MountPose(front % 360, shift)
