"""Chọn và dựng hình thiết bị theo ``device_type`` và ``properties`` (docs/architecture.md §6.5).

``select_shape()`` không đoán theo tên. Thiếu thuộc tính (bản nháp cũ, thiết bị kỹ sư tự thêm) → biến thể
cơ bản của loại đó. Loại chưa có hình → ``None`` và nơi gọi giữ cách vẽ cũ. Kích thước bao lấy từ playbook;
các tỉ lệ trong file này chỉ là tỉ lệ tạo hình, không phải giá trị kỹ thuật.

Thêm một loại mới: thêm nhánh trong ``select_shape()`` và một hàm dựng trong ``BUILDERS``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from contracts.common import Dimensions
from contracts.placement import PlacedDevice
from contracts.playbook import Luminaire
from ifc_engine.shapes.mesh import Color, MeshBuilder, Shape

WHITE = Color("MVP Nhựa trắng", (0.93, 0.93, 0.91))
KEY = Color("MVP Phím trắng", (0.99, 0.99, 0.98))
GREY = Color("MVP Nhựa xám", (0.62, 0.65, 0.69))
DARK = Color("MVP Đen", (0.10, 0.11, 0.13))
RED = Color("MVP Đèn báo đỏ", (0.90, 0.12, 0.10))
LID = Color("MVP Nắp trong", (0.55, 0.70, 0.82), 0.45)
GLASS = Color("MVP Kính mờ", (0.60, 0.70, 0.78), 0.35)
LAMP = Color("MVP Mặt đèn", (1.00, 0.94, 0.74))
YELLOW = Color("MVP Vàng", (0.95, 0.78, 0.15))
BLUE = Color("MVP Nút thử", (0.16, 0.42, 0.78))

# Phần chiều sâu nằm trong tường: mặt nạ nổi, đế âm. Ổ chống nước nổi nhiều hơn vì có nắp.
FLUSH_RECESS = 0.75
COVERED_RECESS = 0.4
MAX_GANGS = {"thuong": 4, "dao_chieu": 3, "binh_nong_lanh": 1}


@dataclass(frozen=True)
class ShapeSpec:
    kind: str  # khóa của BUILDERS
    variant: str
    count: int = 1

    @property
    def key(self) -> str:
        return f"{self.kind}-{self.variant}-{self.count}"


def _info(device: PlacedDevice, key: str) -> Mapping[str, Any]:
    value = device.properties.get(key)
    return value if isinstance(value, dict) else {}


def select_shape(
    device: PlacedDevice, luminaire: Luminaire | None = None, *, ceiling: bool = False
) -> ShapeSpec | None:
    """Biến thể hình của thiết bị; ``None`` khi loại thiết bị chưa có hình trong thư viện.

    ``luminaire``: đèn catalog của thiết bị (kiểu lắp nằm ở playbook). ``ceiling``: hộp nối gắn trần."""
    if device.device_type == "outlet":
        info = _info(device, "outlet")
        variant = "chong_nuoc" if info.get("waterproof") is True else "thuong"
        return ShapeSpec("outlet", variant, 2 if info.get("socket") == "doi" else 1)
    if device.device_type == "switch":
        info = _info(device, "switch")
        kind = info.get("kind")
        kind = kind if isinstance(kind, str) and kind in MAX_GANGS else "thuong"
        gangs = info.get("gangs")
        count = len(gangs) if isinstance(gangs, list) else 1
        return ShapeSpec("switch", kind, min(max(count, 1), MAX_GANGS[kind]))
    if device.device_type == "light":
        mounting = luminaire.mounting if luminaire is not None else None
        return ShapeSpec("light", mounting or "op_tran")
    if device.device_type == "junction_box":
        waiting = _info(device, "terminal_point") or _info(device, "supply")
        variant = "diem_cho" if waiting else "hop_noi"
        return ShapeSpec("junction_box", f"{variant}_tran" if ceiling else variant)
    if device.device_type == "isolator":
        return ShapeSpec("isolator", "xoay")
    return None


def _plate(size: Dimensions, inset: float = 0.0) -> list[tuple[float, float]]:
    """Mặt nạ chữ nhật vát góc."""
    w, h = size.width_m / 2 - inset, size.height_m / 2 - inset
    c = min(size.width_m, size.height_m) * 0.07
    return [(-w + c, -h), (w - c, -h), (w, -h + c), (w, h - c),
            (w - c, h), (-w + c, h), (-w, h - c), (-w, -h + c)]  # fmt: skip


def _disc(cx: float, cz: float, radius: float, sides: int = 12) -> list[tuple[float, float]]:
    return [
        (
            cx + radius * math.cos(2 * math.pi * i / sides),
            cz + radius * math.sin(2 * math.pi * i / sides),
        )
        for i in range(sides)
    ]


def _back_box(m: MeshBuilder, size: Dimensions, recess: float) -> None:
    w, h = size.width_m * 0.4, size.height_m * 0.4
    m.box(GREY, (-w, w), (-recess, 0.0), (-h, h))


def _sockets(m: MeshBuilder, size: Dimensions, count: int, y0: float, y1: float) -> None:
    """Mặt ổ ba chấu: hai khe và lỗ nối đất, mỗi ổ một vòng xám."""
    w, h = size.width_m, size.height_m
    radius = min(w / count, h) * (0.36 if count == 1 else 0.42)
    step = (y1 - y0) / 3
    for i in range(count):
        cx = (i - (count - 1) / 2) * w * 0.46
        m.prism(GREY, _disc(cx, 0.0, radius, 16), (y0, y0 + step))
        m.prism(KEY, _disc(cx, 0.0, radius * 0.9, 16), (y0, y0 + 2 * step))
        slot_w, slot_h = radius * 0.16, radius * 0.5
        for side in (-1, 1):
            x = cx + side * radius * 0.42
            m.box(DARK, (x - slot_w / 2, x + slot_w / 2), (y0, y1), (-slot_h, slot_h * 0.2))
        m.prism(DARK, _disc(cx, radius * 0.5, radius * 0.16, 8), (y0, y1))


def _outlet(spec: ShapeSpec, size: Dimensions) -> Shape:
    m = MeshBuilder()
    covered = spec.variant == "chong_nuoc"
    recess = size.depth_m * (COVERED_RECESS if covered else FLUSH_RECESS)
    proud = size.depth_m - recess
    _back_box(m, size, recess)
    if not covered:
        m.prism(WHITE, _plate(size), (0.0, proud * 0.7))
        _sockets(m, size, spec.count, proud * 0.7, proud)
        return m.build(spec.key, size)
    w, h = size.width_m / 2, size.height_m / 2
    m.prism(WHITE, _plate(size), (0.0, proud * 0.35))
    _sockets(m, size, spec.count, proud * 0.35, proud * 0.5)
    m.box(LID, (-w * 0.9, w * 0.9), (proud * 0.55, proud), (-h * 0.92, h * 0.72))  # nắp trong
    m.box(GREY, (-w * 0.9, w * 0.9), (proud * 0.35, proud * 0.9), (h * 0.74, h * 0.9))  # bản lề
    m.box(GREY, (-w * 0.2, w * 0.2), (proud * 0.35, proud * 0.95), (-h, -h * 0.92))  # tai mở nắp
    return m.build(spec.key, size)


def _switch(spec: ShapeSpec, size: Dimensions) -> Shape:
    m = MeshBuilder()
    recess = size.depth_m * FLUSH_RECESS
    proud = size.depth_m - recess
    w, h = size.width_m, size.height_m
    _back_box(m, size, recess)
    m.prism(WHITE, _plate(size), (0.0, proud * 0.5))
    half_w, half_h = w * 0.36, h * 0.36
    m.box(DARK, (-half_w, half_w), (proud * 0.5, proud * 0.58), (-half_h, half_h))  # khe quanh phím
    gap = w * 0.015
    pitch = 2 * half_w / spec.count
    for i in range(spec.count):
        x0, x1 = -half_w + i * pitch + gap, -half_w + (i + 1) * pitch - gap
        m.box(KEY, (x0, x1), (proud * 0.5, proud * 0.85), (-half_h + gap, half_h - gap))
        cx, face = (x0 + x1) / 2, (proud * 0.85, proud)
        if spec.variant == "dao_chieu":  # hai mũi tên ngược chiều
            a = min(pitch * 0.18, h * 0.07)
            for sign in (1, -1):
                base, tip = sign * h * 0.04, sign * (h * 0.04 + a * 1.6)
                m.prism(DARK, [(cx - a, base), (cx + a, base), (cx, tip)], face)
        elif spec.variant == "binh_nong_lanh":
            m.box(RED, (cx - w * 0.11, cx + w * 0.11), face, (h * 0.2, h * 0.27))
            m.box(DARK, (cx - w * 0.012, cx + w * 0.012), face, (-h * 0.24, -h * 0.12))
        else:
            mark = min(pitch * 0.22, w * 0.06)
            m.box(GREY, (cx - mark, cx + mark), face, (h * 0.25, h * 0.27))
    return m.build(spec.key, size)


def _light(spec: ShapeSpec, size: Dimensions) -> Shape:
    """Đèn tròn gắn trần: ``width_m`` là đường kính, ``depth_m`` là chiều cao đèn."""
    m = MeshBuilder()
    r, d = min(size.width_m, size.height_m) / 2, size.depth_m
    if spec.variant == "am_tran":  # vành và mặt đèn lộ dưới trần, thân nằm trên trần
        proud = d * (1 - FLUSH_RECESS)
        m.prism(GREY, _disc(0, 0, r * 0.8), (-d * FLUSH_RECESS, 0.0))
        m.prism(WHITE, _disc(0, 0, r, 24), (0.0, proud * 0.7))
        m.prism(LAMP, _disc(0, 0, r * 0.78, 24), (proud * 0.7, proud))
    else:
        m.prism(WHITE, _disc(0, 0, r, 24), (0.0, d * 0.4))
        m.prism(LAMP, _disc(0, 0, r * 0.92, 24), (d * 0.4, d * 0.8))
        m.prism(LAMP, _disc(0, 0, r * 0.75, 16), (d * 0.8, d))
    return m.build(spec.key, size, ceiling=True)


def _junction_box(spec: ShapeSpec, size: Dimensions) -> Shape:
    m = MeshBuilder()
    recess = size.depth_m * FLUSH_RECESS
    proud = size.depth_m - recess
    w, h = size.width_m, size.height_m
    _back_box(m, size, recess)
    if spec.variant.startswith("diem_cho"):  # mặt có lỗ ra dây
        m.prism(WHITE, _plate(size), (0.0, proud * 0.5))
        m.prism(GREY, _disc(0, 0, min(w, h) * 0.2), (proud * 0.5, proud * 0.8))
        m.prism(DARK, _disc(0, 0, min(w, h) * 0.11, 8), (proud * 0.8, proud))
    else:  # nắp kín, hai vít
        m.prism(WHITE, _plate(size), (0.0, proud * 0.85))
        for side in (-1, 1):
            m.prism(GREY, _disc(side * w * 0.34, 0, min(w, h) * 0.05, 8), (proud * 0.85, proud))
    return m.build(spec.key, size, ceiling=spec.variant.endswith("_tran"))


def _isolator(spec: ShapeSpec, size: Dimensions) -> Shape:
    """Hộp nổi có núm xoay đỏ trên nền vàng; lưng áp tường."""
    m = MeshBuilder()
    w, h, d = size.width_m, size.height_m, size.depth_m
    m.box(GREY, (-w * 0.5, w * 0.5), (0.0, d * 0.45), (-h * 0.5, h * 0.5))
    m.prism(WHITE, _plate(size, min(w, h) * 0.03), (d * 0.45, d * 0.65))
    m.prism(YELLOW, _disc(0, 0, min(w, h) * 0.3, 20), (d * 0.65, d * 0.72))
    m.prism(RED, _disc(0, 0, min(w, h) * 0.19, 12), (d * 0.72, d * 0.85))
    m.box(RED, (-w * 0.05, w * 0.05), (d * 0.85, d), (-h * 0.22, h * 0.22))
    return m.build(spec.key, size)


BUILDERS: dict[str, Callable[[ShapeSpec, Dimensions], Shape]] = {
    "outlet": _outlet,
    "switch": _switch,
    "light": _light,
    "junction_box": _junction_box,
    "isolator": _isolator,
}


@lru_cache(maxsize=256)
def _cached(spec: ShapeSpec, width_m: float, height_m: float, depth_m: float) -> Shape:
    size = Dimensions(width_m=width_m, height_m=height_m, depth_m=depth_m)
    shape = BUILDERS[spec.kind](spec, size)
    key = f"{spec.key}-{width_m * 1000:g}x{height_m * 1000:g}x{depth_m * 1000:g}"
    return Shape(key, size, shape.parts)


def build_shape(spec: ShapeSpec, size: Dimensions) -> Shape:
    """Hình dùng chung: cùng biến thể và kích thước → cùng một đối tượng."""
    return _cached(spec, size.width_m, size.height_m, size.depth_m)
