"""Nét vẽ nội thất trên mặt bằng 2D (M17, docs/architecture.md §16.2): chỉ để hiển thị.

Hai nguồn nét, cùng đầu ra là các đường gấp khúc XY (mét):
- ``projection``: nhìn lưới IFC từ trên xuống, giữ cạnh biên, cạnh gấp, cạnh bao dáng; bỏ cạnh bị che
  (z-buffer). Không dựng mặt, nên nhanh hơn kernel hình học với lưới hàng chục nghìn mặt.
- ``symbol``: ký hiệu vẽ sẵn cho giường, sofa, ghế khi xác định chắc hướng đầu giường/lưng ghế.

Không đụng tới dấu chân (``floor_plan.fast_footprint``) mà engine đặt ổ cắm đang dùng. Các số ở đầu file
là tham số hiển thị, không phải giá trị kỹ thuật điện.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element as E
import ifcopenshell.util.placement as P
import ifcopenshell.util.shape as S
import numpy as np
import shapely

CELL_M = 0.006  # ô lưới z-buffer
MAX_CELLS = 900  # số ô tối đa theo cạnh dài; phần tử lớn dùng ô to hơn
CREASE_DEG = 30.0  # hai mặt gấp quá góc này thì cạnh chung được vẽ
HIDE_TOLERANCE_M = 0.012  # cạnh thấp hơn bề mặt quá mức này thì bị che
FLAT_NZ = 0.02  # |nz| nhỏ hơn: coi là mặt đứng
WELD_M = 1e-4  # gộp đỉnh trùng
SNAP_M = 0.001
SIMPLIFY_M = 0.002
MIN_LINE_M = 0.03  # nét rời ngắn hơn thì bỏ
MAX_POINTS = 4000  # nhiều điểm hơn (cây, bàn thờ…) thì bỏ bớt nét ngắn để JSON và SVG nhẹ
MAX_CELL_BATCH = 4_000_000

# Ký hiệu
HIGH_M = 0.15  # cao hơn mặt nệm/mặt ngồi từng này: tấm đầu giường, lưng ghế
PILLOW_M = (0.03, 0.15)
EDGE_BAND = 0.2  # bề sâu dải sát cạnh, theo tỉ lệ kích thước
ARMS_FROM_M = 0.65  # ghế rộng từ mức này coi là có tay vịn
POOR_DETAIL = 0.5  # nét trong vùng mặt ngồi / bề rộng nhỏ hơn mức này: mẫu 3D quá đơn giản

Faces = list[list[np.ndarray]]  # mỗi mặt: vòng ngoài, rồi các vòng lỗ (chỉ số đỉnh)
Line = list[list[float]]


# --- Nhận diện loại đồ để hiển thị ----------------------------------------------------------

_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


# Xét theo thứ tự; từ khóa trùng loại với bảng playbook ``nhan_dien_noi_that`` được kiểm bằng unit test.
_KINDS: tuple[tuple[str, str], ...] = (
    ("bedside", r"(tab|tad|tu|ban|ke) dau giuong|nightstand|bedside"),
    ("bed", r"giuong|bed"),
    ("basin", r"lavabo|chau rua mat|basin|washbasin"),
    ("toilet", r"bon cau|xi bet|toilet|water closet|wc pan|urinal|tieu nam"),
    ("sink", r"chau rua( bat| chen)?|kitchen sink|sink"),
    ("shower", r"sen tam|voi sen|shower"),
    ("bath", r"bon tam|bathtub|bath"),
    ("cooktop", r"bep (ga|tu|dien|hong ngoai)|cooktop|hob|stove"),
    ("kitchen", r"tu bep|hut mui|kitchen|range hood"),
    (
        "plant",
        r"cay (canh|xanh|canh trang tri)|chau (cay|hoa|canh)|lo hoa|tranh treo|trang tri"
        r"|plant|planter|tree|flower|vase|decor",
    ),
    ("set", r"(ban|table|desk)\b.*\b(ghe|chairs?|seats?|sofa)|bo ban"),
    ("table", r"ban|table|desk"),
    ("sofa", r"sofa|couch"),
    ("chair", r"ghe|chair|armchair"),
)
_KIND_RE = tuple((kind, re.compile(rf"\b(?:{pattern})\b")) for kind, pattern in _KINDS)
KIND_LAYER = {
    "basin": "sanitary",
    "toilet": "sanitary",
    "shower": "sanitary",
    "bath": "sanitary",
    "sink": "kitchen",
    "cooktop": "kitchen",
    "kitchen": "kitchen",
    "plant": "plant",
}
SYMBOL_KINDS = ("bed", "sofa", "chair")


def kind_of_texts(*texts: str | None) -> str | None:
    """Loại đồ theo tên (bỏ dấu, nguyên từ, tách CamelCase); ``None`` = không nhận ra."""
    raw = [t for t in texts if t]
    words = _plain(" | ".join(raw)) + " " + _plain(" | ".join(_CAMEL.sub(" ", t) for t in raw))
    return next((kind for kind, pattern in _KIND_RE if pattern.search(words)), None)


def display_kind(element: Any) -> str | None:
    try:
        element_type = E.get_type(element)
    except Exception:  # noqa: BLE001 - không có kiểu
        element_type = None
    return kind_of_texts(
        getattr(element, "Name", None),
        getattr(element, "ObjectType", None),
        getattr(element_type, "Name", None),
    )


# --- Đọc lưới ---------------------------------------------------------------------------------


@dataclass
class Mesh:
    """Một khối lưới: ``verts`` (n, 3); mặt lưu phẳng: vòng kín nối tiếp nhau."""

    verts: np.ndarray
    start: np.ndarray  # đỉnh đầu của từng cạnh có hướng
    end: np.ndarray
    face: np.ndarray  # chỉ số mặt của từng cạnh


def _mesh(verts: np.ndarray, rings: list[Any], ring_face: list[int]) -> Mesh | None:
    """Lưới từ các vòng (chỉ số 0-based); đỉnh trùng được gộp để hai mặt kề dùng chung cạnh."""
    if not rings or not len(verts):
        return None
    sizes = np.fromiter((len(r) for r in rings), dtype=np.int64, count=len(rings))
    flat = np.concatenate([np.asarray(r, dtype=np.int64) for r in rings])
    last = np.cumsum(sizes) - 1
    first = last - sizes + 1
    nxt = np.arange(len(flat)) + 1
    nxt[last] = first
    _, index, inverse = np.unique(
        np.round(verts / WELD_M).astype(np.int64), axis=0, return_index=True, return_inverse=True
    )
    flat = inverse.ravel()[flat]
    return Mesh(verts[index], flat, flat[nxt], np.repeat(np.asarray(ring_face), sizes))


def _apply(points: Any, matrix: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=float)[:, :3]
    return (np.c_[pts, np.ones(len(pts))] @ matrix.T)[:, :3]


def _face_set(item: Any, matrix: np.ndarray, scale: float) -> Mesh | None:
    verts = _apply(item.Coordinates.CoordList, matrix) * scale
    remap = getattr(item, "PnIndex", None)
    table = np.asarray(remap, dtype=np.int64) if remap else None
    rings: list[Any] = []
    owner: list[int] = []
    if item.is_a("IfcTriangulatedFaceSet"):
        tri = np.asarray(item.CoordIndex, dtype=np.int64)
        rings, owner = list(tri), list(range(len(tri)))
    else:
        for number, face in enumerate(item.Faces):
            rings.append(face.CoordIndex)
            owner.append(number)
            for hole in getattr(face, "InnerCoordIndices", None) or ():
                rings.append(hole)
                owner.append(number)
    rings = [np.asarray(r, dtype=np.int64) - 1 for r in rings]
    if table is not None:
        rings = [table[r] - 1 for r in rings]
    return _mesh(verts, rings, owner)


def _brep(item: Any, matrix: np.ndarray, scale: float) -> Mesh | None:
    index: dict[int, int] = {}
    points: list[Any] = []
    rings: list[list[int]] = []
    owner: list[int] = []
    for number, face in enumerate(item.Outer.CfsFaces):
        for bound in face.Bounds:
            ring = []
            for point in bound.Bound.Polygon:
                if point.id() not in index:
                    index[point.id()] = len(points)
                    points.append(point.Coordinates)
                ring.append(index[point.id()])
            rings.append(ring)
            owner.append(number)
    return _mesh(_apply(points, matrix) * scale, rings, owner) if points else None


class _NotSimple(Exception):
    """Có hình không phải lưới/B-rep phẳng: để kernel hình học dựng."""


def _items(items: Any, matrix: np.ndarray, scale: float, out: list[Mesh]) -> None:
    for item in items:
        if item.is_a("IfcMappedItem"):
            sub = matrix @ P.get_mappeditem_transformation(item)
            _items(item.MappingSource.MappedRepresentation.Items, sub, scale, out)
            continue
        if item.is_a("IfcPolygonalFaceSet") or item.is_a("IfcTriangulatedFaceSet"):
            mesh = _face_set(item, matrix, scale)
        elif item.is_a() == "IfcFacetedBrep":
            mesh = _brep(item, matrix, scale)
        else:
            raise _NotSimple(item.is_a())
        if mesh is not None:
            out.append(mesh)


def _body(element: Any) -> list[Any]:
    rep = getattr(element, "Representation", None)
    if rep is None:
        return []
    return [r for r in rep.Representations if r.RepresentationIdentifier in ("Body", None)]


def read_meshes(element: Any, scale: float) -> list[Mesh]:
    """Lưới (mét, hệ tọa độ riêng của phần tử). Hình khác lưới/B-rep phẳng thì qua kernel IFC."""
    meshes: list[Mesh] = []
    try:
        for rep in _body(element):
            _items(rep.Items, np.eye(4), scale, meshes)
        return meshes
    except _NotSimple:
        pass
    shape = ifcopenshell.geom.create_shape(ifcopenshell.geom.settings(), element)
    verts = np.asarray(S.get_vertices(shape.geometry), dtype=float)
    faces = np.asarray(S.get_faces(shape.geometry), dtype=np.int64)
    mesh = _mesh(verts, list(faces), list(range(len(faces))))
    return [mesh] if mesh is not None else []


# --- Nét chiếu --------------------------------------------------------------------------------


def _normals(mesh: Mesh) -> np.ndarray:
    """Pháp tuyến đơn vị của từng mặt (Newell); mặt suy biến → 0."""
    cross = np.cross(mesh.verts[mesh.start], mesh.verts[mesh.end])
    count = int(mesh.face.max()) + 1
    total = np.stack([np.bincount(mesh.face, cross[:, k], count) for k in range(3)], axis=1)
    length = np.linalg.norm(total, axis=1)
    good = length > 1e-12
    total[good] /= length[good, None]
    total[~good] = 0.0
    return total


def feature_edges(mesh: Mesh, normals: np.ndarray) -> np.ndarray:
    """Cạnh đáng vẽ (m, 2): cạnh biên, cạnh gấp, cạnh ngăn mặt hướng lên với mặt khác."""
    used = (mesh.start != mesh.end) & (np.abs(normals[mesh.face]).sum(axis=1) > 0)
    a = np.minimum(mesh.start, mesh.end)[used]
    b = np.maximum(mesh.start, mesh.end)[used]
    normal = normals[mesh.face[used]]
    if not len(a):
        return np.zeros((0, 2), dtype=np.int64)
    order = np.lexsort((b, a))
    a, b, normal = a[order], b[order], normal[order]
    first = np.flatnonzero(np.r_[True, (a[1:] != a[:-1]) | (b[1:] != b[:-1])])
    count = np.diff(np.r_[first, len(a)])
    dots = np.einsum("ij,ij->i", normal, np.repeat(normal[first], count, axis=0))
    crease = np.minimum.reduceat(dots, first) < np.cos(np.radians(CREASE_DEG))
    low = np.minimum.reduceat(normal[:, 2], first)
    high = np.maximum.reduceat(normal[:, 2], first)
    # Xét cả hai chiều vì có file IFC quay pháp tuyến vào trong.
    outline = ((high > FLAT_NZ) & (low <= FLAT_NZ)) | ((low < -FLAT_NZ) & (high >= -FLAT_NZ))
    keep = (count == 1) | crease | outline
    return np.stack([a[first][keep], b[first][keep]], axis=1)


@dataclass
class HeightMap:
    """Cao độ mặt trên cùng theo ô lưới; ``-inf`` = không có vật thể."""

    origin: np.ndarray
    cell: float
    z: np.ndarray

    def add(self, mesh: Mesh, normals: np.ndarray) -> None:
        """Tô mọi mặt theo dòng quét (chẵn-lẻ): đúng cả với mặt lõm và mặt có lỗ."""
        use = np.abs(normals[mesh.face, 2]) > 1e-3
        p, q, face = mesh.verts[mesh.start[use]], mesh.verts[mesh.end[use]], mesh.face[use]
        ax, ay = ((p[:, :2] - self.origin) / self.cell).T
        bx, by = ((q[:, :2] - self.origin) / self.cell).T
        low = np.floor(np.minimum(ay, by)).astype(np.int64) + 1
        rows = np.floor(np.maximum(ay, by)).astype(np.int64) - low + 1
        edge = np.repeat(np.arange(len(p)), rows)
        if not len(edge):
            return
        row = low[edge] + np.arange(len(edge)) - np.repeat(np.cumsum(rows) - rows, rows)
        t = (row - ay[edge]) / (by[edge] - ay[edge])
        x = ax[edge] + t * (bx[edge] - ax[edge])
        z = p[edge, 2] + t * (q[edge, 2] - p[edge, 2])
        order = np.lexsort((x, row, face[edge]))
        row, x, z = row[order][::2], x[order].reshape(-1, 2), z[order].reshape(-1, 2)
        left = np.ceil(x[:, 0]).astype(np.int64)
        width = np.maximum(np.floor(x[:, 1]).astype(np.int64) - left + 1, 0)
        ends = np.cumsum(width)
        begin = 0
        while begin < len(width):  # chia lô để không tốn bộ nhớ khi nhiều lớp mặt chồng nhau
            done = ends[begin - 1] if begin else 0
            stop = max(begin + 1, int(np.searchsorted(ends, done + MAX_CELL_BATCH, "right")))
            w = width[begin:stop]
            span = np.repeat(np.arange(begin, stop), w)
            col = left[span] + np.arange(len(span)) - np.repeat(np.cumsum(w) - w, w)
            gap = np.maximum(x[span, 1] - x[span, 0], 1e-9)
            height = z[span, 0] + (z[span, 1] - z[span, 0]) * (col - x[span, 0]) / gap
            np.maximum.at(self.z, (row[span], col), height)
            begin = stop

    def lowest_near(self) -> np.ndarray:
        """Giá trị nhỏ nhất trong 3×3 ô: cạnh nằm ở mép một bề mặt vẫn được coi là thấy."""
        padded = np.pad(self.z, 1, mode="edge")
        rows = np.minimum(np.minimum(padded[:-2], padded[1:-1]), padded[2:])
        return np.minimum(np.minimum(rows[:, :-2], rows[:, 1:-1]), rows[:, 2:])


def height_map(meshes: list[Mesh]) -> HeightMap:
    points = np.vstack([m.verts for m in meshes])[:, :2]
    low, high = points.min(axis=0), points.max(axis=0)
    cell = max(CELL_M, float((high - low).max()) / MAX_CELLS)
    shape = np.ceil((high - low) / cell).astype(int) + 7
    return HeightMap(low - 3 * cell, cell, np.full((shape[1], shape[0]), -np.inf))


def visible_segments(meshes: list[Mesh]) -> tuple[np.ndarray, HeightMap]:
    """Các đoạn XY nhìn thấy từ trên xuống, dạng (n, 2, 2), kèm bản đồ cao độ."""
    heights = height_map(meshes)
    edges = []
    for mesh in meshes:
        normals = _normals(mesh)
        heights.add(mesh, normals)
        pairs = feature_edges(mesh, normals)
        edges.append(np.stack([mesh.verts[pairs[:, 0]], mesh.verts[pairs[:, 1]]], axis=1))
    edge = np.concatenate(edges)
    length = np.linalg.norm(edge[:, 1, :2] - edge[:, 0, :2], axis=1)
    edge, length = edge[length > 1e-4], length[length > 1e-4]
    if not len(edge):
        return np.zeros((0, 2, 2)), heights
    count = np.maximum(np.ceil(length / heights.cell).astype(np.int64) + 1, 2)
    owner = np.repeat(np.arange(len(edge)), count)
    step = np.arange(len(owner)) - np.repeat(np.cumsum(count) - count, count)
    t = step / (count[owner] - 1)
    point = edge[owner, 0] + (edge[owner, 1] - edge[owner, 0]) * t[:, None]
    col, row = np.round((point[:, :2] - heights.origin) / heights.cell).astype(np.int64).T
    seen = heights.lowest_near()[row, col] <= point[:, 2] + HIDE_TOLERANCE_M
    same = owner[1:] == owner[:-1]
    # Hở đúng một mẫu là sai số làm tròn, không phải bị che.
    gap = np.zeros_like(seen)
    gap[1:-1] = ~seen[1:-1] & seen[:-2] & seen[2:] & same[:-1] & same[1:]
    seen |= gap
    joined = np.r_[False, seen[1:] & seen[:-1] & same]
    begin = np.flatnonzero(seen & ~joined)
    stop = np.flatnonzero(seen & ~np.r_[joined[1:], False])
    long = stop > begin
    return np.stack([point[begin[long], :2], point[stop[long], :2]], axis=1), heights


def join_lines(segments: np.ndarray) -> list[Line]:
    """Bỏ đoạn trùng, nối các đoạn liền nhau, làm thưa đỉnh và bỏ nét vụn."""
    snapped = np.round(segments / SNAP_M) * SNAP_M
    snapped = snapped[np.abs(snapped[:, 0] - snapped[:, 1]).sum(axis=1) > SNAP_M / 2]
    if not len(snapped):
        return []
    merged = shapely.union_all(shapely.linestrings(snapped), grid_size=SNAP_M * 2)
    parts = shapely.get_parts(shapely.line_merge(merged))
    for coarse in (1, 2, 3):  # món quá nhiều nét (cây, bàn thờ): bỏ dần nét ngắn, giữ nét dài
        parts = _drop_loose(parts, MIN_LINE_M * coarse)
        thin = shapely.simplify(parts, SIMPLIFY_M * coarse)
        if shapely.get_num_coordinates(thin).sum() <= MAX_POINTS:
            break
    thin = thin[np.argsort(-shapely.length(thin), kind="stable")]
    thin = thin[np.cumsum(shapely.get_num_coordinates(thin)) <= MAX_POINTS]
    return [[[float(x), float(y)] for x, y in shapely.get_coordinates(line)] for line in thin]


def _drop_loose(parts: np.ndarray, min_length: float) -> np.ndarray:
    """Bỏ nét ngắn có đầu tự do hoặc khép kín, rồi nối lại; nét ngắn nối hai nét khác được giữ."""
    for _ in range(3):
        if not len(parts):
            break
        tips = [shapely.get_coordinates(shapely.get_point(parts, i)) for i in (0, -1)]
        ends = np.round(np.concatenate(tips) / SNAP_M).astype(np.int64)
        _, inverse, degree = np.unique(ends, axis=0, return_inverse=True, return_counts=True)
        loose = (degree[inverse.ravel()] == 1).reshape(2, -1).any(axis=0)
        loose |= shapely.is_closed(parts)
        keep = ~(loose & (shapely.length(parts) < min_length))
        if keep.all():
            break
        parts = shapely.get_parts(shapely.line_merge(shapely.multilinestrings(list(parts[keep]))))
    return parts


# --- Ký hiệu vẽ sẵn ---------------------------------------------------------------------------


@dataclass
class Frame:
    """Khung ký hiệu: ``origin`` = góc đầu giường/lưng ghế, ``u`` dọc cạnh đó, ``v`` hướng ra trước."""

    origin: np.ndarray
    u: np.ndarray
    v: np.ndarray
    width: float
    depth: float

    def place(self, line: list[tuple[float, float]]) -> Line:
        pts = self.origin + np.asarray(line) @ np.stack([self.u, self.v])
        return [[float(x), float(y)] for x, y in pts]


def _frames(heights: HeightMap) -> tuple[list[Frame], np.ndarray, np.ndarray] | None:
    """Bốn khung theo bốn cạnh hình chữ nhật bao; ``None`` khi phần tử không gọn trong một hình."""
    rows, cols = np.nonzero(np.isfinite(heights.z))
    if len(rows) < 50:
        return None
    points = np.stack([cols, rows], axis=1) * heights.cell + heights.origin
    rect = shapely.minimum_rotated_rectangle(
        shapely.multipoints(points[:: max(1, len(points) // 60000)])
    )
    if rect.geom_type != "Polygon" or len(points) * heights.cell**2 < 0.7 * rect.area:
        return None  # nhiều món rời nhau (bộ bàn ghế)
    ring = shapely.get_coordinates(rect)[:4]
    if shapely.is_ccw(shapely.linearrings(ring)):
        ring = ring[::-1]
    frames = []
    for i in range(4):
        a, b, before = ring[i], ring[(i + 1) % 4], ring[i - 1]
        width, depth = float(np.linalg.norm(b - a)), float(np.linalg.norm(before - a))
        frames.append(Frame(a, (b - a) / width, (before - a) / depth, width, depth))
    return frames, points, heights.z[rows, cols]


def _cover(frame: Frame, points: np.ndarray, inset: float = 0.0) -> float:
    """Phần cạnh (0–1) có điểm nằm trong dải sát cạnh đó; ``inset`` bỏ hai đầu cạnh (tay vịn)."""
    if not len(points):
        return 0.0
    local = points - frame.origin
    near = local @ frame.v <= frame.depth * EDGE_BAND
    along = (local[near] @ frame.u) / frame.width
    bins = np.floor((along - inset) / (1 - 2 * inset) * 20)
    return len(np.unique(bins[(bins >= 0) & (bins < 20)])) / 20


def _high_edge(frames: list[Frame], points: np.ndarray) -> int | None:
    """Cạnh duy nhất có dải cao chạy suốt, trong khi cạnh đối diện để trống."""
    cover = [_cover(f, points) for f in frames]
    middle = [_cover(f, points, 0.25) for f in frames]
    found = [i for i in range(4) if cover[i] >= 0.6 and middle[(i + 2) % 4] <= 0.2]
    return found[0] if len(found) == 1 else None


def _pillow_edge(frames: list[Frame], points: np.ndarray, total: int) -> int | None:
    """Cạnh ngắn có các vùng nhô nhẹ (gối) dồn về phía đó."""
    if len(points) < 0.03 * total or len(points) > 0.4 * total:
        return None
    found = []
    for i, frame in enumerate(frames):
        if frame.width > frame.depth * 1.02:
            continue
        near = (points - frame.origin) @ frame.v <= frame.depth * 0.4
        if near.mean() >= 0.85:
            found.append(i)
    return found[0] if len(found) == 1 else None


def facing_frame(kind: str, heights: HeightMap) -> Frame | None:
    """Khung ký hiệu khi chắc hướng; ``None`` = không chắc, giữ nét chiếu."""
    found = _frames(heights)
    if found is None:
        return None
    frames, points, z = found
    base = float(np.median(z))
    high = _high_edge(frames, points[z > base + HIGH_M])
    if kind != "bed":
        return frames[high] if high is not None else None
    if high is not None and frames[high].width > frames[high].depth * 1.1:
        return None  # tấm cao dọc cạnh dài: không phải đầu giường
    raised = (z > base + PILLOW_M[0]) & (z <= base + PILLOW_M[1])
    pillow = _pillow_edge(frames, points[raised], len(points))
    if high is not None and pillow is not None and high != pillow:
        return None
    edge = high if high is not None else pillow
    return frames[edge] if edge is not None else None


def _round_rect(x: float, y: float, w: float, d: float, r: float) -> list[tuple[float, float]]:
    r = min(r, w / 2, d / 2)
    pts: list[tuple[float, float]] = []
    for cx, cy, a0 in (
        (x + w - r, y + r, -90),
        (x + w - r, y + d - r, 0),
        (x + r, y + d - r, 90),
        (x + r, y + r, 180),
    ):
        for k in range(4):
            a = np.radians(a0 + 30 * k)
            pts.append((cx + r * float(np.cos(a)), cy + r * float(np.sin(a))))
    return [*pts, pts[0]]


def _bed(w: float, d: float) -> list[list[tuple[float, float]]]:
    head = 0.03 * d
    lines = [_round_rect(0, 0, w, d, 0.03), [(0.0, head), (w, head)]]
    count = 2 if w >= 1.3 else 1
    side = 0.05 * w
    pillow_w = (w - side * (count + 1)) / count
    pillow_d = min(0.2 * d, 0.45)
    top = head + 0.03 * d
    for i in range(count):
        x = side + i * (pillow_w + side)
        lines.append(_round_rect(x, top, pillow_w, pillow_d, 0.07))
        inset = 0.05
        for cx, cy, sx, sy in (
            (x, top, 1, 1),
            (x + pillow_w, top, -1, 1),
            (x, top + pillow_d, 1, -1),
            (x + pillow_w, top + pillow_d, -1, -1),
        ):
            lines.append(
                [
                    (cx + sx * 0.03, cy + sy * 0.03),
                    (cx + sx * (0.03 + inset), cy + sy * (0.03 + inset * 0.6)),
                ]
            )
    # Chăn: mép trên gập xuống, một góc lật lên.
    blanket = top + pillow_d + 0.05 * d
    fold = 0.35 * w
    corner = blanket + 0.2 * d
    lines.append([(0.0, blanket), (w - fold, blanket), (w, corner)])
    curve = [
        (1 - t) ** 2 * np.array([w - fold, blanket])
        + 2 * t * (1 - t) * np.array([w - fold * 0.9, corner])
        + t**2 * np.array([w, corner])
        for t in np.linspace(0, 1, 9)
    ]
    lines.append([(float(x), float(y)) for x, y in curve])
    hem = blanket + 0.05 * d
    lines.append(
        [(0.0, hem), (float(np.interp(hem, [p[1] for p in curve], [p[0] for p in curve])), hem)]
    )
    return lines


def _seat(w: float, d: float, seats: int, arms: bool) -> list[list[tuple[float, float]]]:
    back = 0.24 * d if arms else 0.16 * d
    arm = min(0.16, 0.14 * w) if arms else 0.0
    lines = [_round_rect(0, 0, w, d, 0.08 if arms else 0.04)]
    if arms:
        lines.append([(arm, d), (arm, back), (w - arm, back), (w - arm, d)])
    else:
        lines.append([(0.0, back), (w, back)])
    inner = (w - 2 * arm) / seats
    for i in range(seats):
        lines.append(
            _round_rect(arm + i * inner + 0.015, back + 0.015, inner - 0.03, d - back - 0.045, 0.05)
        )
    return lines


def symbol_lines(kind: str, frame: Frame) -> list[Line] | None:
    """Ký hiệu co giãn theo kích thước thật; ``None`` khi kích thước không giống loại đồ đó."""
    w, d = frame.width, frame.depth
    if kind == "bed":
        raw = _bed(w, d) if 0.7 <= w <= 2.6 and 1.5 <= d <= 2.6 else None
    elif kind == "sofa":
        raw = (
            _seat(w, d, max(1, round((w - 0.3) / 0.65)), True)
            if 0.6 <= w <= 4 and 0.5 <= d <= 1.3
            else None
        )
    else:
        arms = w >= ARMS_FROM_M
        raw = _seat(w, d, 1, arms) if 0.3 <= w <= 1.3 and 0.3 <= d <= 1.3 else None
    return [frame.place(line) for line in raw] if raw else None


def is_poor(lines: list[Line], frame: Frame) -> bool:
    """Mẫu 3D quá đơn giản: vùng mặt ngồi (trừ lưng và mép) gần như không có nét."""
    margin, back = 0.04, 0.3
    side = 0.2 / frame.width if frame.width >= ARMS_FROM_M else margin  # bỏ phần tay vịn
    corners = [
        (frame.width * x, frame.depth * y)
        for x, y in (
            (side, back),
            (1 - side, back),
            (1 - side, 1 - margin),
            (side, 1 - margin),
        )
    ]
    seat = shapely.polygons(frame.place(corners))
    inside = shapely.intersection(
        shapely.multilinestrings([shapely.linestrings(line) for line in lines]), seat
    )
    return float(shapely.length(inside)) < POOR_DETAIL * frame.width


# --- Gom lại, dùng chung hình học -------------------------------------------------------------


@dataclass
class LineWork:
    source: str  # "projection" | "symbol"
    lines: list[Line]
    level: float  # cao độ bề mặt điển hình (trung vị) so với gốc phần tử, để xếp thứ tự vẽ


def draw(meshes: list[Mesh], kind: str | None) -> LineWork | None:
    if not meshes:
        return None
    segments, heights = visible_segments(meshes)
    lines = join_lines(segments)
    covered = heights.z[np.isfinite(heights.z)]
    if not len(covered):
        return None
    level = float(np.median(covered))  # không lấy đỉnh: lưng ghế cao hơn mặt bàn vẫn nằm dưới bàn
    frame = facing_frame(kind, heights) if kind in SYMBOL_KINDS else None
    if kind and frame and (kind == "bed" or is_poor(lines, frame)):
        symbol = symbol_lines(kind, frame)
        if symbol:
            return LineWork("symbol", symbol, level)
    return LineWork("projection", lines, level) if lines else None


def _rotate(mesh: Mesh, rotation: np.ndarray) -> Mesh:
    return Mesh(mesh.verts @ rotation.T, mesh.start, mesh.end, mesh.face)


class PlanLines:
    """Nét của từng phần tử; phần tử cùng hình học (kể cả bản sao do Revit xuất) chỉ tính một lần."""

    def __init__(self, unit_scale: float) -> None:
        self.scale = unit_scale
        self.computed = 0
        self._by_source: dict[Any, LineWork | None] = {}
        self._by_content: dict[str, LineWork | None] = {}

    def _source_key(self, element: Any) -> Any:
        """Khóa khi mọi item là ``IfcMappedItem``: không cần đọc lại lưới."""
        key: list[Any] = []
        for rep in _body(element):
            for item in rep.Items:
                if not item.is_a("IfcMappedItem"):
                    return None
                matrix = np.round(P.get_mappeditem_transformation(item), 9) + 0.0
                key.append((item.MappingSource.id(), matrix.tobytes()))
        return tuple(key) or None

    def _work(self, element: Any, kind: str | None, rotation: np.ndarray | None) -> LineWork | None:
        symbol = kind if kind in SYMBOL_KINDS else None
        tilt = b"" if rotation is None else np.round(rotation, 9).tobytes()
        source = self._source_key(element)
        if source is not None and (source, symbol, tilt) in self._by_source:
            return self._by_source[(source, symbol, tilt)]
        meshes = read_meshes(element, self.scale)
        if rotation is not None:
            meshes = [_rotate(m, rotation) for m in meshes]
        digest = hashlib.sha1(repr(symbol).encode())
        for mesh in meshes:
            digest.update(np.round(mesh.verts / WELD_M).astype(np.int64).tobytes())
            for part in (mesh.start, mesh.end, mesh.face):
                digest.update(part.astype(np.int64).tobytes())
        content = digest.hexdigest()
        if content not in self._by_content:
            self.computed += 1
            self._by_content[content] = draw(meshes, symbol)
        work = self._by_content[content]
        if source is not None:
            self._by_source[(source, symbol, tilt)] = work
        return work

    def of(self, element: Any) -> dict[str, Any]:
        """Trường thêm vào bản ghi mặt bằng: ``lines``, ``lines_source``, ``z_level``. Lỗi hình học hoặc
        không có nét → ``{}``: frontend vẽ đường bao như cũ."""
        try:
            matrix = np.asarray(P.get_local_placement(element.ObjectPlacement), dtype=float)
            upright = abs(matrix[2, 2] - 1) < 1e-6
            work = self._work(element, display_kind(element), None if upright else matrix[:3, :3])
            if work is None:
                return {}
            rotation = matrix[:2, :2] if upright else np.eye(2)
            origin = matrix[:3, 3] * self.scale
            return {
                "lines": [
                    np.round(np.asarray(line) @ rotation.T + origin[:2], 3).tolist()
                    for line in work.lines
                ],
                "lines_source": work.source,
                "z_level": round(float(work.level + origin[2]), 3),
            }
        except Exception:  # noqa: BLE001 - phần tử lỗi không được làm hỏng cả mặt bằng
            return {}
