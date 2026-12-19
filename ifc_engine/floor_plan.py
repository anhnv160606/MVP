"""Mặt bằng 2D theo tầng để hiển thị trên frontend (chỉ đọc) — port logic ``extract_storeys.py``.

Mỗi tầng: cắt mesh IFC bằng mặt phẳng ngang ở cao độ tầng + ``cut_offset_m``; phòng, cầu thang và
mọi thiết bị điện (thường nằm dưới/ trên mặt cắt) vẽ bằng dấu chân (footprint) chiếu xuống XY.
Thiết bị điện luôn có ``point`` (gốc placement) để frontend vẽ ký hiệu kể cả khi không có hình học.

Mọi ``IfcElement`` thuộc tầng đều được trích (nội thất, thiết bị, sàn/mái, kết cấu, proxy…), mỗi phần tử
gắn một ``layer`` (xem ``layer_of()``) để frontend bật/tắt theo lớp. Lớp ``grounding``/``lightning``
chỉ là lớp **xem** dữ liệu có sẵn trong IFC (nhận diện theo tên), không thiết kế nối đất/chống sét.
Mỗi tầng có ``role``: ``"ground"`` (tầng 1, hiện lớp nối đất), ``"roof"`` (tầng mái, hiện lớp chống sét).

Đầu ra (mét, tọa độ thế giới):
- ``plan``: ``{"source", "unit", "storeys": [{guid, name, elevation, cut_z, role, bounds, elements}], "summary"}``
- ``properties``: property set đầy đủ theo GlobalId (frontend chỉ tải khi bấm).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element as E
import ifcopenshell.util.placement as P
import ifcopenshell.util.shape as S
import ifcopenshell.util.unit as U
import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

from ifc_engine.plan_lines import KIND_LAYER, PlanLines, display_kind

# Phần tử kiến trúc được vẽ; is_a() nên lớp con (IfcWallStandardCase…) cũng khớp.
ARCH_TYPES: tuple[str, ...] = (
    "IfcSpace",
    "IfcWall",
    "IfcCurtainWall",
    "IfcDoor",
    "IfcWindow",
    "IfcColumn",
    "IfcStair",
    "IfcStairFlight",
    "IfcRailing",
)
# Thiết bị/ phần tử hệ điện có trong file IFC (IFC4). Thứ tự: lớp cụ thể trước.
ELECTRICAL_TYPES: tuple[str, ...] = (
    "IfcOutlet",
    "IfcLightFixture",
    "IfcLamp",
    "IfcSwitchingDevice",
    "IfcElectricDistributionBoard",
    "IfcJunctionBox",
    "IfcProtectiveDevice",
    "IfcProtectiveDeviceTrippingUnit",
    "IfcElectricAppliance",
    "IfcElectricMotor",
    "IfcElectricGenerator",
    "IfcElectricFlowStorageDevice",
    "IfcElectricTimeControl",
    "IfcTransformer",
    "IfcMotorConnection",
    "IfcSolarDevice",
    "IfcCableSegment",
    "IfcCableFitting",
    "IfcCableCarrierSegment",
    "IfcCableCarrierFitting",
)
# Thường không cắt trúng ở độ cao cắt nên vẽ dấu chân.
FOOTPRINT_ONLY: tuple[str, ...] = ("IfcSpace", "IfcStair", *ELECTRICAL_TYPES)

# Lớp hiển thị của phần tử không thuộc ARCH_TYPES/ELECTRICAL_TYPES (thứ tự: lớp cụ thể trước).
# Trong IFC4, IfcLightFixture/IfcOutlet… là lớp con của IfcFlowTerminal → đã khớp ELECTRICAL_TYPES trước.
EXTRA_LAYER_TYPES: tuple[tuple[str, str], ...] = (
    ("IfcSlab", "slab"),
    ("IfcRoof", "slab"),
    ("IfcCovering", "covering"),
    ("IfcBeam", "structure"),
    ("IfcMember", "structure"),
    ("IfcPlate", "structure"),
    ("IfcFooting", "structure"),
    ("IfcPile", "structure"),
    ("IfcRamp", "stair"),
    ("IfcRampFlight", "stair"),
    ("IfcFurniture", "furniture"),
    ("IfcSystemFurnitureElement", "furniture"),
    ("IfcFurnishingElement", "furniture"),
    ("IfcFlowTerminal", "equipment"),  # thiết bị vệ sinh, máy giặt… (IfcSanitaryTerminal…)
    ("IfcBuildingElementProxy", "other"),
)
ARCH_LAYER: dict[str, str] = {
    "IfcSpace": "space",
    "IfcWall": "wall",
    "IfcCurtainWall": "wall",
    "IfcColumn": "wall",
    "IfcDoor": "door",
    "IfcWindow": "window",
    "IfcStair": "stair",
    "IfcStairFlight": "stair",
    "IfcRailing": "rail",
}
LIGHTING_TYPES: tuple[str, ...] = ("IfcLightFixture", "IfcLamp")
# Lớp vẽ bằng mặt cắt ngang trước (dự phòng dấu chân); các lớp khác vẽ dấu chân.
SECTION_LAYERS = frozenset({"wall", "window", "door", "rail", "structure"})
# Lớp vẽ thêm ký hiệu tại một điểm (thiết bị điện, phần tử nối đất/chống sét thường rất nhỏ).
POINT_LAYERS = frozenset({"grounding", "lightning"})
# Lớp có thể được đổi theo tên (proxy/phụ kiện không có lớp IFC riêng cho nối đất, chống sét, TV…).
RENAMEABLE_LAYERS = frozenset({"other", "structure", "equipment", "ifcelec"})

# Nhận diện theo tên (đã bỏ dấu, chữ thường). Chỉ để phân lớp hiển thị, không phải giá trị kỹ thuật.
GROUNDING_RE = re.compile(
    r"tiep dia|noi dat|coc dat|coc tiep|\bearth(ing)?\b|grounding|ground rod|earth rod|earth electrode"
)
LIGHTNING_RE = re.compile(
    r"thu set|chong set|kim thu|thoat set|lightning|air terminal|down ?conductor"
)
EQUIPMENT_RE = re.compile(
    r"tu lanh|tulanh|tivi|\btv\b|may giat|dieu hoa|nong lanh|lo vi song|may loc|may say|"
    r"fridge|refrigerator|television|washing|washer|dryer|air ?condition|microwave|water heater"
)

# Lớp có nét chi tiết (``plan_lines``, M17).
LINE_LAYERS = frozenset({"furniture", "sanitary", "kitchen", "plant", "equipment"})

DEFAULT_CUT_OFFSET_M = (
    1.2  # độ cao mặt cắt hiển thị so với cao độ tầng (không phải giá trị kỹ thuật điện)
)
ROUND = 4  # 0,1 mm
MIN_AREA = 1e-6  # m²


# --- Hình học: mặt cắt và dấu chân ----------------------------------------------------------


def _even_odd(polys: list[Any]) -> Any:
    """Ghép đa giác theo quy tắc chẵn-lẻ để có lỗ (ví dụ vòng trong tường)."""
    polys = sorted(polys, key=lambda p: p.area, reverse=True)
    result = polys[0]
    for p in polys[1:]:
        result = result.symmetric_difference(p)
    return result


def section_polygons(verts: Any, faces: Any, z: float) -> list[Any]:
    """Cắt mesh bằng mặt phẳng ngang z → list Polygon 2D."""
    tri = verts[faces]
    d = tri[:, :, 2] - z
    eps = 1e-9
    d = np.where(np.abs(d) < eps, eps, d)  # tránh đỉnh nằm đúng trên mặt phẳng
    crossings = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        da, db = d[:, i], d[:, j]
        mask = (da * db) < 0
        denom = np.where(mask, da - db, 1.0)
        t = da / denom
        p = tri[:, i, :2] + (tri[:, j, :2] - tri[:, i, :2]) * t[:, None]
        crossings.append((mask, np.round(p, 6)))
    any_mask = crossings[0][0] | crossings[1][0] | crossings[2][0]
    lines = []
    for k in np.where(any_mask)[0]:
        pts = [p[k] for m, p in crossings if m[k]]
        if len(pts) == 2 and not np.array_equal(pts[0], pts[1]):
            lines.append(LineString([pts[0], pts[1]]))
    if not lines:
        return []
    rings = [r for r in polygonize(unary_union(lines)) if r.area > MIN_AREA]
    if not rings:
        return []
    merged = _even_odd(rings).simplify(1e-5, preserve_topology=True)
    geoms = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
    return [g for g in geoms if g.geom_type == "Polygon" and g.area > MIN_AREA]


def footprint_polygons(verts: Any, faces: Any) -> list[Any]:
    """Chiếu mesh xuống XY và hợp các tam giác → list Polygon."""
    tris = verts[faces][:, :, :2]
    if not len(tris):
        return []
    rings = np.concatenate([tris, tris[:, :1, :]], axis=1)  # đóng vòng
    polys = shapely.polygons(rings)
    polys = polys[shapely.area(polys) > 1e-9]
    if not len(polys):
        return []
    merged = shapely.union_all(polys).simplify(1e-4)
    geoms = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
    return [g for g in geoms if g.geom_type == "Polygon" and g.area > MIN_AREA]


def _poly_json(poly: Any) -> dict[str, Any]:
    ext = [[round(x, ROUND), round(y, ROUND)] for x, y in poly.exterior.coords]
    holes = [[[round(x, ROUND), round(y, ROUND)] for x, y in r.coords] for r in poly.interiors]
    return {"exterior": ext, "holes": holes}


# --- IFC: tầng, phần tử thuộc tầng, chẩn đoán representation --------------------------------


def storey_elevation(storey: Any, unit_scale: float) -> float:
    """Cao độ tầng (m): ưu tiên ma trận placement, dự phòng thuộc tính Elevation."""
    try:
        if storey.ObjectPlacement is not None:
            return float(P.get_local_placement(storey.ObjectPlacement)[2][3]) * unit_scale
    except Exception:  # noqa: BLE001 - placement hỏng thì dùng Elevation
        pass
    if getattr(storey, "Elevation", None) is not None:
        return float(storey.Elevation) * unit_scale
    return 0.0


def elements_in_storey(storey: Any) -> list[Any]:
    """Mọi phần tử thuộc tầng: chứa trực tiếp (Contains) và phân rã (IsDecomposedBy)."""
    seen: set[int] = set()
    out: list[Any] = []
    stack = [storey]
    while stack:
        node = stack.pop()
        children: list[Any] = []
        for rel in getattr(node, "ContainsElements", []) or []:
            children.extend(rel.RelatedElements)
        for rel in getattr(node, "IsDecomposedBy", []) or []:
            children.extend(rel.RelatedObjects)
        for c in children:
            if c.is_a("IfcBuildingStorey") or c.id() in seen:
                continue
            seen.add(c.id())
            out.append(c)
            stack.append(c)
    return out


def _is_a(element: Any, ifc_class: str) -> bool:
    try:
        return bool(element.is_a(ifc_class))
    except Exception:  # noqa: BLE001 - lớp không có trong schema của file
        return False


def category_of(element: Any) -> str | None:
    """Lớp IFC đại diện để vẽ; ``None`` = không vẽ (lỗ mở, phần tử ảo, IfcGrid/IfcAnnotation…)."""
    for t in ARCH_TYPES + ELECTRICAL_TYPES:
        if _is_a(element, t):
            return t
    for t, _ in EXTRA_LAYER_TYPES:
        if _is_a(element, t):
            return t
    if not _is_a(element, "IfcElement"):
        return None
    if _is_a(element, "IfcFeatureElement") or _is_a(element, "IfcVirtualElement"):
        return None
    if _is_a(element, "IfcElementAssembly") and getattr(element, "IsDecomposedBy", None):
        return None  # vẽ các phần tử con, không vẽ trùng cả cụm
    return element.is_a()


def _plain(text: str) -> str:
    """Chữ thường, bỏ dấu tiếng Việt (đ → d) để so khớp từ khóa."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def _search_text(element: Any) -> str:
    parts = [getattr(element, "Name", None), getattr(element, "ObjectType", None)]
    try:
        etype = E.get_type(element)
    except Exception:  # noqa: BLE001 - không có kiểu
        etype = None
    if etype is not None:
        parts.append(getattr(etype, "Name", None))
    return _plain(" ".join(str(p) for p in parts if p))


def layer_of(element: Any, category: str) -> str:
    """Lớp hiển thị trên mặt bằng của một phần tử đã có ``category`` (xem ``category_of()``)."""
    if category in ARCH_LAYER:
        return ARCH_LAYER[category]
    if category in LIGHTING_TYPES:
        return "lighting"
    if category == "IfcElectricAppliance":
        base = "equipment"  # TV, tủ lạnh… khai báo đúng lớp IFC
    elif category in ELECTRICAL_TYPES:
        base = "ifcelec"
    else:
        base = dict(EXTRA_LAYER_TYPES).get(category, "other")
    if base == "furniture":
        return _fixture_layer(element) or base
    if base not in RENAMEABLE_LAYERS:
        return base
    text = _search_text(element)
    if GROUNDING_RE.search(text):
        return "grounding"
    if LIGHTNING_RE.search(text):
        return "lightning"
    if EQUIPMENT_RE.search(text) and base in ("other", "equipment"):
        return "equipment"
    if base == "other" or category == "IfcFlowTerminal":
        return _fixture_layer(element) or base
    return base


def _fixture_layer(element: Any) -> str | None:
    """Thiết bị vệ sinh, bếp, cây/trang trí (M17): theo tên, rồi theo lớp ``IfcSanitaryTerminal``."""
    layer = KIND_LAYER.get(display_kind(element) or "")
    return layer or ("sanitary" if _is_a(element, "IfcSanitaryTerminal") else None)


ROOF_NAME_RE = re.compile(r"\bmai\b|roof|tum")
GROUND_NAME_RE = re.compile(r"\btang 1\b|\btret\b|ground|level 1\b|\b1st\b")


def storey_roles(storeys: list[dict[str, Any]]) -> dict[str, str]:
    """GlobalId → ``"ground"`` (tầng 1) / ``"roof"`` (tầng mái); ``storeys`` đã sắp theo cao độ.

    Tầng 1: tên khớp (tầng 1, trệt, ground…), nếu không có thì tầng thấp nhất có cao độ ≥ 0
    (bỏ qua tầng sân/móng âm). Tầng mái: tên khớp (mái, roof, tum) cao nhất, nếu không có thì
    tầng cao nhất. Model một tầng: tầng đó là tầng 1 (không gán mái).
    """
    if not storeys:
        return {}
    names = [_plain(s.get("name") or "") for s in storeys]
    ground = next(
        (s for s, n in zip(storeys, names, strict=True) if GROUND_NAME_RE.search(n)), None
    )
    if ground is None:
        ground = next((s for s in storeys if s["elevation"] >= -1e-6), storeys[0])
    roofs = [s for s, n in zip(storeys, names, strict=True) if ROOF_NAME_RE.search(n)]
    roof = roofs[-1] if roofs else storeys[-1]
    roles = {ground["guid"]: "ground"}
    if roof["guid"] != ground["guid"]:
        roles[roof["guid"]] = "roof"
    return roles


def representation_inventory(element: Any) -> list[dict[str, Any]]:
    inv: list[dict[str, Any]] = []
    rep = getattr(element, "Representation", None)
    if rep is None:
        return inv
    for r in rep.Representations:
        ctx = r.ContextOfItems
        inv.append(
            {
                "context_type": getattr(ctx, "ContextType", None),
                "identifier": r.RepresentationIdentifier,
                "rep_type": r.RepresentationType,
            }
        )
    return inv


def _build_shape(settings: Any, element: Any) -> tuple[Any, Any, str | None]:
    try:
        shape = ifcopenshell.geom.create_shape(settings, element)
        verts = np.array(S.get_vertices(shape.geometry), dtype=float)
        faces = np.array(S.get_faces(shape.geometry), dtype=int)
        if len(verts) == 0 or len(faces) == 0:
            return None, None, "empty_mesh"
        return verts, faces, None
    except Exception as exc:  # noqa: BLE001 - kernel không dựng được hình
        return None, None, f"{type(exc).__name__}: {exc}"


def _placement_info(element: Any, unit_scale: float) -> dict[str, Any]:
    """Gốc + hướng trục X local (vẽ cung cửa, ký hiệu thiết bị)."""
    info: dict[str, Any] = {}
    try:
        m = P.get_local_placement(element.ObjectPlacement)
        info["origin"] = [
            round(float(m[0][3]) * unit_scale, ROUND),
            round(float(m[1][3]) * unit_scale, ROUND),
        ]
        info["origin_z"] = round(float(m[2][3]) * unit_scale, ROUND)
        info["x_axis"] = [round(float(m[0][0]), 6), round(float(m[1][0]), 6)]
    except Exception:  # noqa: BLE001 - không có placement
        pass
    return info


MESH_ITEMS = ("IfcTriangulatedFaceSet", "IfcPolygonalFaceSet")


def _mesh_parts(item: Any, matrix: Any, out: list[Any]) -> bool:
    """Điểm (model units, đã biến đổi) của từng face set; False nếu gặp item không phải lưới."""
    if item.is_a("IfcMappedItem"):
        sub = matrix @ P.get_mappeditem_transformation(item)
        return all(_mesh_parts(i, sub, out) for i in item.MappingSource.MappedRepresentation.Items)
    if not any(item.is_a(t) for t in MESH_ITEMS):
        return False
    pts = np.asarray(item.Coordinates.CoordList, dtype=float)
    if len(pts):
        homo = np.c_[pts[:, :3], np.ones(len(pts))]
        out.append((homo @ matrix.T)[:, :3])
    return True


def fast_z_range(element: Any, unit_scale: float) -> tuple[float, float] | None:
    """(cao độ thấp nhất, cao nhất) tính thẳng từ lưới, cùng điều kiện với ``fast_footprint``."""
    parts = _body_points(element)
    if not parts:
        return None
    low = min(float(p[:, 2].min()) for p in parts)
    high = max(float(p[:, 2].max()) for p in parts)
    return low * unit_scale, high * unit_scale


def _body_points(element: Any) -> list[Any] | None:
    """Điểm của từng face set (đơn vị model); ``None`` khi phần tử không chỉ gồm lưới."""
    rep = getattr(element, "Representation", None)
    if rep is None or getattr(element, "ObjectPlacement", None) is None:
        return None
    body = [r for r in rep.Representations if r.RepresentationIdentifier in ("Body", None)]
    if not body:
        return None
    parts: list[Any] = []
    try:
        base = np.asarray(P.get_local_placement(element.ObjectPlacement), dtype=float)
        for r in body:
            for item in r.Items:
                if not _mesh_parts(item, base, parts):
                    return None
    except Exception:  # noqa: BLE001 - dữ liệu lưới/placement hỏng → dùng kernel
        return None
    return parts


def fast_footprint(element: Any, unit_scale: float) -> list[Any] | None:
    """Dấu chân nhanh cho phần tử chỉ gồm lưới (IfcTriangulated/PolygonalFaceSet, kể cả mapped):
    hợp bao lồi XY của từng face set, không qua kernel hình học (nội thất/thiết bị xuất từ Revit có
    mặt đa giác hàng chục nghìn đỉnh làm ``create_shape`` chạy hàng phút). ``None`` = không áp dụng.
    """
    parts = _body_points(element)
    if parts is None:
        return None
    hulls = [shapely.MultiPoint(p[:, :2] * unit_scale).convex_hull for p in parts if len(p) >= 3]
    hulls = [hl for hl in hulls if hl.geom_type == "Polygon" and hl.area > MIN_AREA]
    if not hulls:
        return None
    merged = shapely.union_all(hulls).simplify(1e-4)
    geoms = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
    return [g for g in geoms if g.geom_type == "Polygon" and g.area > MIN_AREA]


def extract_element(
    element: Any,
    cat: str,
    cut_z: float,
    settings: Any,
    unit_scale: float,
    shape_of: Callable[[Any], tuple[Any, Any, str | None]] | None = None,
    plan_lines: PlanLines | None = None,
) -> dict[str, Any]:
    """Bản ghi 2D của một phần tử ở mặt cắt ``cut_z``; ``shape_of`` cho phép dùng lại lưới đã dựng.

    ``plan_lines`` thêm ``lines``/``lines_source``/``z_level`` cho nội thất, thiết bị (M17); không có nét
    thì bản ghi giữ như cũ và frontend vẽ đường bao."""
    electrical = cat in ELECTRICAL_TYPES
    layer = layer_of(element, cat)
    pointed = electrical or layer in POINT_LAYERS  # có ký hiệu tại một điểm
    rec: dict[str, Any] = {
        "guid": element.GlobalId,
        "type": element.is_a(),
        "category": cat,
        "layer": layer,
        "electrical": electrical,
        "name": element.Name,
        "geometry": [],
        "geometry_mode": None,
        "status": "ok",
        "representations": representation_inventory(element),
    }
    if cat == "IfcSpace":
        rec["long_name"] = getattr(element, "LongName", None)
    if cat in ("IfcDoor", "IfcWindow"):
        for attr in ("OverallWidth", "OverallHeight"):
            v = getattr(element, attr, None)
            if v is not None:
                rec[attr] = round(float(v) * unit_scale, ROUND)
    if cat in ("IfcDoor", "IfcWindow") or pointed:
        rec.update(_placement_info(element, unit_scale))
    if pointed:
        rec["predefined_type"] = getattr(element, "PredefinedType", None)

    fast = None
    if layer not in SECTION_LAYERS and cat != "IfcSpace":
        fast = fast_footprint(element, unit_scale)
    if getattr(element, "Representation", None) is None:
        rec["status"] = "no_representation"
    elif fast:
        rec["geometry_mode"] = "footprint"
        rec["geometry"] = [_poly_json(p) for p in fast]
        if pointed:
            c = unary_union(fast).centroid
            rec["point"] = [round(c.x, ROUND), round(c.y, ROUND)]
    else:
        verts, faces, err = shape_of(element) if shape_of else _build_shape(settings, element)
        if err:
            rec["status"] = "geometry_failed"
            rec["error"] = err
        else:
            polys: list[Any] = []
            if cat not in FOOTPRINT_ONLY and layer in SECTION_LAYERS:
                polys = section_polygons(verts, faces, cut_z)
                rec["geometry_mode"] = "section"
            if not polys:
                polys = footprint_polygons(verts, faces)
                rec["geometry_mode"] = "footprint"
            if not polys:
                rec["status"] = "no_2d_result"
                rec["geometry_mode"] = None
            else:
                rec["geometry"] = [_poly_json(p) for p in polys]
                union = unary_union(polys)
                if cat == "IfcSpace":
                    pt = union.representative_point()
                    rec["label_point"] = [round(pt.x, ROUND), round(pt.y, ROUND)]
                    rec["area_m2"] = round(union.area, 3)
                if pointed:  # ký hiệu đặt ở tâm dấu chân (gốc placement có thể lệch)
                    c = union.centroid
                    rec["point"] = [round(c.x, ROUND), round(c.y, ROUND)]
    if pointed and "point" not in rec and "origin" in rec:
        rec["point"] = rec["origin"]
    if plan_lines is not None and layer in LINE_LAYERS and rec["geometry"]:
        rec.update(plan_lines.of(element))
    return rec


def _add_crossing_elements(
    plan_storeys: list[dict[str, Any]],
    storeys: list[Any],
    candidates: list[tuple[Any, str, Any]],
    shape_of: Callable[[Any], tuple[Any, Any, str | None]],
    settings: Any,
    unit_scale: float,
) -> None:
    """Tường/cột… gán ở tầng thấp hơn nhưng đi qua mặt cắt của tầng này (ví dụ cột gán tầng sân,
    cao tới mái) → vẽ thêm ở tầng này, ghi ``host_storey`` = tầng được gán trong IFC.
    Chỉ thêm khi mặt cắt có kết quả; không tính vào ``summary`` (đã tính ở tầng gán).
    """
    for el, cat, host in candidates:
        verts, _faces, err = shape_of(el)
        if err or verts is None:
            continue
        z0, z1 = z_range(verts)
        host_index = next(i for i, s in enumerate(storeys) if s.id() == host.id())
        # Chỉ tầng cao hơn tầng gán: phần tử vươn lên (cột/tường gán tầng dưới). Không mượn ngược
        # xuống, vì mặt cắt của tầng thấp (sân −0,45 m + 1,2 m) có thể nằm trên sàn tầng kế tiếp.
        for storey, ps in list(zip(storeys, plan_storeys, strict=True))[host_index + 1 :]:
            if not (z0 < ps["cut_z"] < z1):
                continue
            rec = extract_element(el, cat, ps["cut_z"], settings, unit_scale, shape_of)
            if rec["geometry_mode"] != "section":
                continue
            rec["host_storey"] = {"guid": host.GlobalId, "name": host.Name}
            ps["elements"].append(rec)


def _bounds(elements: list[dict[str, Any]]) -> list[float] | None:
    xs: list[float] = []
    ys: list[float] = []
    for el in elements:
        for poly in el["geometry"]:
            for x, y in poly["exterior"]:
                xs.append(x)
                ys.append(y)
        if el.get("point"):
            xs.append(el["point"][0])
            ys.append(el["point"][1])
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def is_cut_candidate(cat: str, layer: str) -> bool:
    """Phần tử vẽ bằng mặt cắt (tường, cột, cửa, lan can, kết cấu) — được vẽ ở mọi tầng mà nó
    thực sự đi qua mặt cắt, không chỉ tầng được gán trong IFC."""
    return cat not in FOOTPRINT_ONLY and layer in SECTION_LAYERS


def z_range(verts: Any) -> tuple[float, float]:
    return float(verts[:, 2].min()), float(verts[:, 2].max())


def extract_floor_plan(
    path: str | Path, *, cut_offset_m: float = DEFAULT_CUT_OFFSET_M
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Đọc IFC → (plan, properties). Không có ``IfcBuildingStorey`` → ``ValueError``."""
    model = ifcopenshell.open(str(path))
    unit_scale = U.calculate_unit_scale(model)
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)

    storeys = sorted(
        model.by_type("IfcBuildingStorey"), key=lambda s: storey_elevation(s, unit_scale)
    )
    if not storeys:
        raise ValueError("Model không có IfcBuildingStorey")

    plan: dict[str, Any] = {
        "source": Path(path).name,
        "unit": "m",
        "cut_offset_m": cut_offset_m,
        "storeys": [],
        "summary": {},
    }
    properties: dict[str, Any] = {}
    status_count: dict[str, Counter[str]] = defaultdict(Counter)
    shapes: dict[int, tuple[Any, Any, str | None]] = {}
    plan_lines = PlanLines(unit_scale)

    def shape_of(element: Any) -> tuple[Any, Any, str | None]:
        """Dựng lưới một lần cho mỗi phần tử (dùng lại khi cắt ở tầng khác)."""
        if element.id() not in shapes:
            shapes[element.id()] = _build_shape(settings, element)
        return shapes[element.id()]

    # Phần tử vẽ bằng mặt cắt của từng tầng: (phần tử, lớp IFC, tầng được gán).
    cut_candidates: list[tuple[Any, str, Any]] = []
    for storey in storeys:
        elev = storey_elevation(storey, unit_scale)
        cut_z = elev + cut_offset_m
        items = []
        for el in elements_in_storey(storey):
            cat = category_of(el)
            if cat is None:
                continue
            rec = extract_element(el, cat, cut_z, settings, unit_scale, shape_of, plan_lines)
            items.append(rec)
            if is_cut_candidate(cat, rec["layer"]):
                cut_candidates.append((el, cat, storey))
            status_count[cat][rec["status"]] += 1
            try:
                psets = E.get_psets(el)
            except Exception:  # noqa: BLE001 - pset hỏng không chặn hiển thị
                psets = {}
            etype = E.get_type(el)
            properties[el.GlobalId] = _jsonable(
                {
                    "name": el.Name,
                    "type": el.is_a(),
                    "type_name": etype.Name if etype else None,
                    "storey": storey.Name,
                    "psets": psets,
                }
            )
        plan["storeys"].append(
            {
                "guid": storey.GlobalId,
                "name": storey.Name,
                "elevation": round(elev, ROUND),
                "cut_z": round(cut_z, ROUND),
                "elements": items,
            }
        )
    _add_crossing_elements(plan["storeys"], storeys, cut_candidates, shape_of, settings, unit_scale)
    for s in plan["storeys"]:
        s["bounds"] = _bounds(s["elements"])
    roles = storey_roles(plan["storeys"])
    for s in plan["storeys"]:
        s["role"] = roles.get(s["guid"])
    plan["summary"] = {cat: dict(c) for cat, c in status_count.items()}
    return _jsonable(plan), properties
