"""Lưới của thư viện hình thiết bị (docs/architecture.md §6.5): khối cơ bản gom theo màu.

Hệ tọa độ của hình: gốc = điểm neo trên mặt gắn, **X** = bề ngang, **Y** = hướng mặt trước (ra khỏi
tường), **Z** = lên. Đơn vị mét. Không phụ thuộc ifcopenshell hay trình duyệt: IFC và web đọc cùng lưới.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from contracts.common import Dimensions

Vertex = tuple[float, float, float]
Triangle = tuple[int, int, int]
ROUND_M = 7


@dataclass(frozen=True)
class Color:
    name: str
    rgb: tuple[float, float, float]
    opacity: float = 1.0


@dataclass(frozen=True)
class Part:
    """Các khối cùng màu của một hình; tam giác hướng ra ngoài."""

    color: Color
    vertices: tuple[Vertex, ...]
    triangles: tuple[Triangle, ...]


@dataclass(frozen=True)
class Shape:
    key: str
    size: Dimensions
    parts: tuple[Part, ...]

    @property
    def triangle_count(self) -> int:
        return sum(len(p.triangles) for p in self.parts)

    @property
    def bounds(self) -> tuple[Vertex, Vertex]:
        points = [v for p in self.parts for v in p.vertices]
        low, high = (
            tuple(pick(v[i] for v in points) for i in range(3))
            for pick in (min, max)  # type: ignore[arg-type]
        )
        return low, high  # type: ignore[return-value]


@dataclass
class MeshBuilder:
    """Gom khối theo màu, giữ thứ tự màu xuất hiện đầu tiên (tất định)."""

    _parts: dict[Color, tuple[list[Vertex], list[Triangle]]] = field(default_factory=dict)

    def box(
        self, color: Color, x: tuple[float, float], y: tuple[float, float], z: tuple[float, float]
    ) -> None:
        self.prism(color, [(x[0], z[0]), (x[1], z[0]), (x[1], z[1]), (x[0], z[1])], y)

    def prism(
        self, color: Color, outline: Sequence[tuple[float, float]], y: tuple[float, float]
    ) -> None:
        """Lăng trụ theo trục Y trên đa giác lồi ``(x, z)``."""
        area = sum(
            a[0] * b[1] - b[0] * a[1]
            for a, b in zip(outline, [*outline[1:], outline[0]], strict=True)
        )
        ring = list(outline) if area > 0 else list(reversed(outline))
        n, (back, front) = len(ring), sorted(y)
        vertices, triangles = self._parts.setdefault(color, ([], []))
        o = len(vertices)
        vertices += [(round(x, ROUND_M), round(back, ROUND_M), round(z, ROUND_M)) for x, z in ring]
        vertices += [(round(x, ROUND_M), round(front, ROUND_M), round(z, ROUND_M)) for x, z in ring]
        for i in range(1, n - 1):
            triangles.append((o, o + i, o + i + 1))  # mặt sau
            triangles.append((o + n, o + n + i + 1, o + n + i))  # mặt trước
        for i in range(n):
            j = (i + 1) % n
            triangles.append((o + i, o + n + i, o + n + j))
            triangles.append((o + i, o + n + j, o + j))

    def build(self, key: str, size: Dimensions, *, ceiling: bool = False) -> Shape:
        """``ceiling``: quay để mặt trước (Y) hướng xuống đất, gốc nằm trên mặt trần."""

        def turn(v: Vertex) -> Vertex:
            return (v[0], v[2], -v[1]) if ceiling else v

        return Shape(
            key,
            size,
            tuple(
                Part(c, tuple(turn(p) for p in v), tuple(t)) for c, (v, t) in self._parts.items()
            ),
        )
