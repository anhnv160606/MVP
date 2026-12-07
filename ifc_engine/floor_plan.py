"""Mặt bằng 2D theo tầng để hiển thị trên frontend (chỉ đọc) — port logic ``extract_storeys.py``.

Mỗi tầng: cắt mesh IFC bằng mặt phẳng ngang ở cao độ tầng + ``cut_offset_m``; phòng, cầu thang và
mọi thiết bị điện (thường nằm dưới/ trên mặt cắt) vẽ bằng dấu chân (footprint) chiếu xuống XY.
Thiết bị điện luôn có ``point`` (gốc placement) để frontend vẽ ký hiệu kể cả khi không có hình học.

Đầu ra (mét, tọa độ thế giới):
- ``plan``: ``{"source", "unit", "storeys": [{guid, name, elevation, cut_z, bounds, elements}], "summary"}``
- ``properties``: property set đầy đủ theo GlobalId (frontend chỉ tải khi bấm).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element as E
import ifcopenshell.util.placement as P
import ifcopenshell.util.shape as S
import ifcopenshell.util.unit as U
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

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
    polys = []
    for t in verts[faces][:, :, :2]:
        p = Polygon(t)
        if p.is_valid and p.area > 1e-9:
            polys.append(p)
    if not polys:
        return []
    merged = unary_union(polys).simplify(1e-4)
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
    for t in ARCH_TYPES + ELECTRICAL_TYPES:
        if _is_a(element, t):
            return t
    return None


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


def extract_element(
    element: Any, cat: str, cut_z: float, settings: Any, unit_scale: float
) -> dict[str, Any]:
    electrical = cat in ELECTRICAL_TYPES
    rec: dict[str, Any] = {
        "guid": element.GlobalId,
        "type": element.is_a(),
        "category": cat,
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
    if cat in ("IfcDoor", "IfcWindow") or electrical:
        rec.update(_placement_info(element, unit_scale))
    if electrical:
        rec["predefined_type"] = getattr(element, "PredefinedType", None)

    if getattr(element, "Representation", None) is None:
        rec["status"] = "no_representation"
    else:
        verts, faces, err = _build_shape(settings, element)
        if err:
            rec["status"] = "geometry_failed"
            rec["error"] = err
        else:
            polys: list[Any] = []
            if cat not in FOOTPRINT_ONLY:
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
                if electrical:  # ký hiệu đặt ở tâm dấu chân (gốc placement có thể lệch)
                    c = union.centroid
                    rec["point"] = [round(c.x, ROUND), round(c.y, ROUND)]
    if electrical and "point" not in rec and "origin" in rec:
        rec["point"] = rec["origin"]
    return rec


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
    for storey in storeys:
        elev = storey_elevation(storey, unit_scale)
        cut_z = elev + cut_offset_m
        items = []
        for el in elements_in_storey(storey):
            cat = category_of(el)
            if cat is None:
                continue
            rec = extract_element(el, cat, cut_z, settings, unit_scale)
            items.append(rec)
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
                "bounds": _bounds(items),
                "elements": items,
            }
        )
    plan["summary"] = {cat: dict(c) for cat, c in status_count.items()}
    return _jsonable(plan), properties
