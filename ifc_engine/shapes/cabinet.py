"""Tủ điện và thiết bị bảo vệ xếp trong tủ (docs/architecture.md §6.5).

Gốc của tủ: tâm mặt sau, cùng hệ tọa độ với ``mesh.py``. Bước mô đun suy từ kích thước tủ và số mô đun, không
có kích thước mm nào ở đây; các tỉ lệ chỉ để tạo hình.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from contracts.common import Dimensions
from contracts.sizing import ProtectionSpec
from ifc_engine.shapes.catalog import (
    BLUE,
    BUILDERS,
    DARK,
    GLASS,
    GREY,
    KEY,
    RED,
    WHITE,
    ShapeSpec,
    build_shape,
)
from ifc_engine.shapes.mesh import MeshBuilder, Shape, Vertex

WINDOW_W, WINDOW_H = 0.84, 0.80  # phần lòng tủ nhìn thấy qua ô kính
RAIL_Y, DEVICE_Y, DOOR_Y = (
    0.22,
    0.80,
    0.86,
)  # lớp theo chiều sâu: mặt ray, đầu cần gạt, mặt sau cánh
HEIGHT_PER_MODULE = 4.8  # cao / rộng của một mô đun
ROW_GAP = 1.25
RCD_KINDS = ("rccb", "rcbo")
TOL = 1e-9
RECESSED_PROUD_M = (
    0.01  # cánh tủ âm tường nhô khỏi mặt tường, chỉ để vẽ (người dùng chốt 2026-12-17)
)


def front_shift_m(mounting: str) -> float:
    """Độ dời hình tủ theo pháp tuyến. Vị trí tủ âm tường có mặt cánh trùng mặt tường nên tường che mất."""
    return RECESSED_PROUD_M if mounting == "recessed" else 0.0


@dataclass(frozen=True)
class Slot:
    shape: Shape
    at_m: Vertex  # gốc của hình thiết bị (tâm mặt sau) trong hệ tọa độ của tủ


def _rows(widths: Sequence[float], capacity: float) -> list[list[int]]:
    """Xếp theo thứ tự vào các hàng có sức chứa ``capacity`` mô đun."""
    rows: list[list[int]] = []
    used = math.inf
    for i, width in enumerate(widths):
        if used + width > capacity + TOL:
            rows.append([])
            used = 0.0
        rows[-1].append(i)
        used += width
    return rows


def _capacity(widths: Sequence[float], rows: int) -> float:
    """Sức chứa nhỏ nhất của mỗi hàng để xếp hết vào ``rows`` hàng."""
    sums = {
        round(sum(widths[i:j]), 6)
        for i in range(len(widths))
        for j in range(i + 1, len(widths) + 1)
    }
    return min(s for s in sums if s >= max(widths) - TOL and len(_rows(widths, s)) <= rows)


def _empty_rows(size: Dimensions) -> int:
    return max(1, round(1.2 * size.height_m * WINDOW_H / (size.width_m * WINDOW_W)))


def build_cabinet(
    size: Dimensions, devices: Sequence[ProtectionSpec] = (), modules_available: float = 0.0
) -> tuple[Shape, list[Slot]]:
    """Vỏ tủ và chỗ của từng thiết bị theo thứ tự đưa vào: trái → phải, trên → dưới khi nhìn từ trước.

    Chọn số hàng cho bước mô đun lớn nhất mà mọi thiết bị vẫn nằm trong ô kính. ``modules_available``: sức
    chứa của tủ, để chỗ trống dự phòng hiện đúng tỉ lệ."""
    if not devices:
        return build_shape(ShapeSpec("panel", "tu", _empty_rows(size)), size), []
    widths = [d.modules if d.modules > 0 else 1.0 for d in devices]
    inner_w, inner_h = size.width_m * WINDOW_W, size.height_m * WINDOW_H
    best = (0.0, 0, 0.0)  # (bước mô đun, số hàng, sức chứa một hàng)
    for rows in range(1, len(devices) + 1):
        capacity = max(_capacity(widths, rows), modules_available / rows)
        pitch = min(inner_w / capacity, inner_h / rows / (HEIGHT_PER_MODULE * ROW_GAP))
        if pitch > best[0] + TOL:
            best = (pitch, rows, capacity)
    pitch, count, capacity = best
    depth = size.depth_m * (DEVICE_Y - RAIL_Y)
    slots: list[Slot] = []
    for r, row in enumerate(_rows(widths, capacity)):
        z = inner_h * (0.5 - (r + 0.5) / count)
        x = capacity * pitch / 2  # nhìn từ trước, +X nằm bên trái
        for i in row:
            width = widths[i] * pitch
            device = devices[i]
            shape = build_shape(
                ShapeSpec("breaker", device.kind, min(max(device.poles, 1), 4)),
                Dimensions(
                    width_m=round(width, 5),
                    height_m=round(pitch * HEIGHT_PER_MODULE, 5),
                    depth_m=round(depth, 5),
                ),
            )
            slots.append(
                Slot(shape, (round(x - width / 2, 6), round(size.depth_m * RAIL_Y, 6), round(z, 6)))
            )
            x -= width
    return build_shape(ShapeSpec("panel", "tu", count), size), slots


def _panel(spec: ShapeSpec, size: Dimensions) -> Shape:
    """Vỏ hộp rỗng, mỗi hàng một thanh ray, cánh đóng có ô kính mờ."""
    m = MeshBuilder()
    w, h, d = size.width_m / 2, size.height_m / 2, size.depth_m
    in_w, in_h = w * WINDOW_W, h * WINDOW_H
    wall, back, door = min(w, h) * 0.04, d * 0.06, d * DOOR_Y
    m.box(WHITE, (-w, w), (0.0, back), (-h, h))
    for side in (-1, 1):
        edge = sorted((side * w, side * (w - wall)))
        m.box(WHITE, (edge[0], edge[1]), (back, door), (-h, h))
        edge = sorted((side * h, side * (h - wall)))
        m.box(WHITE, (-w + wall, w - wall), (back, door), (edge[0], edge[1]))
    for r in range(spec.count):
        z, half = in_h * (1 - (2 * r + 1) / spec.count), in_h / spec.count * 0.14
        m.box(GREY, (-in_w, in_w), (back, d * RAIL_Y), (z - half, z + half))
    front = d * 0.95
    for side in (-1, 1):
        edge = sorted((side * w, side * in_w))
        m.box(KEY, (edge[0], edge[1]), (door, front), (-h, h))
        edge = sorted((side * h, side * in_h))
        m.box(KEY, (-in_w, in_w), (door, front), (edge[0], edge[1]))
    m.box(GLASS, (-in_w, in_w), (d * 0.88, d * 0.92), (-in_h, in_h))
    m.box(DARK, (-w * 0.95, -w * 0.89), (front, d), (-h * 0.12, h * 0.12))  # tay nắm bên phải
    return m.build(spec.key, size)


def _breaker(spec: ShapeSpec, size: Dimensions) -> Shape:
    m = MeshBuilder()
    w, h, d = size.width_m, size.height_m, size.depth_m
    body = GREY if spec.variant == "mccb" else KEY
    m.box(body, (-w * 0.47, w * 0.47), (0.0, d * 0.7), (-h * 0.5, h * 0.5))
    m.box(body, (-w * 0.47, w * 0.47), (d * 0.7, d * 0.88), (-h * 0.26, h * 0.26))
    if spec.variant in RCD_KINDS:  # cần gạt lệch trái, nút thử bên phải
        m.box(DARK, (w * 0.02, w * 0.36), (d * 0.88, d), (-h * 0.05, h * 0.12))
        m.box(BLUE, (-w * 0.34, -w * 0.14), (d * 0.88, d * 0.93), (-h * 0.04, h * 0.06))
        return m.build(spec.key, size)
    lever = RED if spec.variant == "isolator" else DARK
    m.box(lever, (-w * 0.3, w * 0.3), (d * 0.88, d), (-h * 0.05, h * 0.12))
    poles = min(spec.count, 3)
    for i in range(1, poles):  # khe giữa các cực
        x = w * 0.94 * (i / poles - 0.5)
        m.box(DARK, (x - w * 0.008, x + w * 0.008), (d * 0.69, d * 0.705), (h * 0.27, h * 0.49))
    return m.build(spec.key, size)


BUILDERS["panel"] = _panel
BUILDERS["breaker"] = _breaker
