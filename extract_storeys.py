"""
extract_storeys.py
Trich xuat du lieu mat bang theo tung tang tu file IFC ra JSON.

Dau ra:
  per_storey.json   : hinh 2D (met, toa do the gioi) + thong tin co ban + chan doan
  properties.json   : property set day du, tra theo GUID (frontend chi tai khi bam)

Cach dung:
  python extract_storeys.py AC20-FZK-Haus.ifc
  python extract_storeys.py model.ifc --out out_dir --cut-offset 1.2 --no-props

Phu thuoc: pip install ifcopenshell numpy shapely
"""
import argparse
import json
import os
import sys
from collections import Counter, defaultdict

import numpy as np
import ifcopenshell
import ifcopenshell.geom
import ifcopenshell.util.element as E
import ifcopenshell.util.placement as P
import ifcopenshell.util.shape as S
import ifcopenshell.util.unit as U
from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

# Loai phan tu se duoc ve. is_a() nen cac lop con (IfcWallStandardCase...) cung khop.
INCLUDE_TYPES = [
    "IfcSpace", "IfcWall", "IfcCurtainWall", "IfcDoor", "IfcWindow",
    "IfcColumn", "IfcStair", "IfcStairFlight", "IfcRailing",
]

# Hai loai nay thuong khong cat trung o do cao 1.2 m nen ve dau chan (footprint).
FOOTPRINT_ONLY = ("IfcSpace","IfcStair")

ROUND = 4          # so chu so thap phan khi ghi JSON (0.1 mm)
MIN_AREA = 1e-6    # bo cac manh dien tich qua nho (m2)


# --------------------------------------------------------------------------
# Hinh hoc: mat cat va dau chan
# --------------------------------------------------------------------------
def _even_odd(polys):
    """Ghep cac da giac theo quy tac chan-le de co lo (vd. vong trong tuong)."""
    polys = sorted(polys, key=lambda p: p.area, reverse=True)
    result = polys[0]
    for p in polys[1:]:
        result = result.symmetric_difference(p)
    return result


def section_polygons(verts, faces, z):
    """Cat mesh bang mat phang nam ngang z -> list shapely Polygon (2D)."""
    tri = verts[faces]                      # (n, 3, 3)
    d = tri[:, :, 2] - z
    eps = 1e-9
    d = np.where(np.abs(d) < eps, eps, d)   # tranh dinh nam dung tren mat phang

    crossings = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        da, db = d[:, i], d[:, j]
        mask = (da * db) < 0
        denom = np.where(mask, da - db, 1.0)   # tranh chia cho 0 o tam giac nam phang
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

    rings = list(polygonize(unary_union(lines)))
    rings = [r for r in rings if r.area > MIN_AREA]
    if not rings:
        return []
    merged = _even_odd(rings)
    merged = merged.simplify(1e-5, preserve_topology=True)  # bo dinh thang hang
    geoms = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
    return [g for g in geoms if g.geom_type == "Polygon" and g.area > MIN_AREA]


def footprint_polygons(verts, faces):
    """Chieu mesh xuong mat bang XY va hop cac tam giac -> list Polygon."""
    tri = verts[faces][:, :, :2]
    polys = []
    for t in tri:
        p = Polygon(t)
        if p.is_valid and p.area > 1e-9:
            polys.append(p)
    if not polys:
        return []
    merged = unary_union(polys).simplify(1e-4)
    geoms = list(merged.geoms) if hasattr(merged, "geoms") else [merged]
    return [g for g in geoms if g.geom_type == "Polygon" and g.area > MIN_AREA]


def poly_to_json(poly):
    ext = [[round(x, ROUND), round(y, ROUND)] for x, y in poly.exterior.coords]
    holes = [[[round(x, ROUND), round(y, ROUND)] for x, y in r.coords]
             for r in poly.interiors]
    return {"exterior": ext, "holes": holes}


# --------------------------------------------------------------------------
# IFC: tang, phan tu thuoc tang, chan doan representation
# --------------------------------------------------------------------------
# Can xem truoc thuoc tinh vi tri vi chua chac goc toa do da duoc dat ở đáy
def storey_elevation(storey, unit_scale):
    """Cao do tang (met). Uu tien ma tran placement, du phong thuoc tinh Elevation."""
    try:
        if storey.ObjectPlacement is not None:
            return float(P.get_local_placement(storey.ObjectPlacement)[2][3]) * unit_scale
    except Exception:
        pass
    if getattr(storey, "Elevation", None) is not None:
        return float(storey.Elevation) * unit_scale
    return 0.0


def elements_in_storey(storey):
    """Moi phan tu thuoc tang: chua truc tiep (Contains) va phan ra (IsDecomposedBy)."""
    seen, out, stack = set(), [], [storey]
    while stack:
        node = stack.pop()
        children = []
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


def category_of(element):
    for t in INCLUDE_TYPES:
        if element.is_a(t):
            return t
    return None


def representation_inventory(element):
    """Liet ke cac representation phan tu co: giup biet file thieu gi."""
    inv = []
    rep = getattr(element, "Representation", None)
    if rep is None:
        return inv
    for r in rep.Representations:
        ctx = r.ContextOfItems
        inv.append({
            "context_type": getattr(ctx, "ContextType", None),
            "identifier": r.RepresentationIdentifier,
            "rep_type": r.RepresentationType,
        })
    return inv


def build_shape(settings, element):
    """Tra ve (verts, faces, loi). verts da o toa do the gioi (met)."""
    try:
        shape = ifcopenshell.geom.create_shape(settings, element)
        verts = np.array(S.get_vertices(shape.geometry), dtype=float)
        faces = np.array(S.get_faces(shape.geometry), dtype=int)
        if len(verts) == 0 or len(faces) == 0:
            return None, None, "empty_mesh"
        return verts, faces, None
    except Exception as exc:  # kernel khong dung duoc hinh
        return None, None, f"{type(exc).__name__}: {exc}"

def door_window_info(element, unit_scale):
    info = {}
    for attr in ("OverallWidth", "OverallHeight"):
        v = getattr(element, attr, None)
        if v is not None:
            info[attr] = round(float(v) * unit_scale, ROUND)
    # Goc va huong truc X local (dung ve cung mo cua o frontend)
    try:
        M = P.get_local_placement(element.ObjectPlacement)
        info["origin"] = [round(float(M[0][3]) * unit_scale, ROUND),
                          round(float(M[1][3]) * unit_scale, ROUND)]
        info["x_axis"] = [round(float(M[0][0]), 6), round(float(M[1][0]), 6)]
    except Exception:
        pass
    return info


def extract_element(element, cat, cut_z, settings, unit_scale):
    """Tra ve (dict phan tu, chuoi trang thai)."""
    rec = {
        "guid": element.GlobalId,
        "type": element.is_a(),
        "name": element.Name,
        "geometry": [],
        "geometry_mode": None,
        "status": "ok",
        "representations": representation_inventory(element),
    }
    if element.is_a("IfcSpace"):
        rec["long_name"] = getattr(element, "LongName", None)
    if cat in ("IfcDoor", "IfcWindow"):
        rec.update(door_window_info(element, unit_scale))

    if getattr(element, "Representation", None) is None:
        rec["status"] = "no_representation"
        return rec

    verts, faces, err = build_shape(settings, element)
    if err:
        rec["status"] = "geometry_failed"
        rec["error"] = err
        return rec

    polys = []
    if cat not in FOOTPRINT_ONLY:
        polys = section_polygons(verts, faces, cut_z)
        rec["geometry_mode"] = "section"
    if not polys:
        polys = footprint_polygons(verts, faces)
        rec["geometry_mode"] = "footprint"
    if not polys:
        rec["status"] = "no_2d_result"
        rec["geometry_mode"] = None
        return rec

    rec["geometry"] = [poly_to_json(p) for p in polys]
    if cat == "IfcSpace":
        union = unary_union(polys)
        pt = union.representative_point()
        rec["label_point"] = [round(pt.x, ROUND), round(pt.y, ROUND)]
        rec["area_m2"] = round(union.area, 3)
    return rec


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def bounds_of(elements):
    xs, ys = [], []
    for el in elements:
        for poly in el["geometry"]:
            for x, y in poly["exterior"]:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ifc")
    ap.add_argument("--out", default=".")
    ap.add_argument("--cut-offset", type=float, default=1.2,
                    help="do cao cat so voi cao do tang (m)")
    ap.add_argument("--no-props", action="store_true",
                    help="khong xuat properties.json")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    model = ifcopenshell.open(args.ifc)
    unit_scale = U.calculate_unit_scale(model)  # don vi file -> met

    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)

    storeys = sorted(model.by_type("IfcBuildingStorey"),
                     key=lambda s: storey_elevation(s, unit_scale))
    if not storeys:
        sys.exit("Model khong co IfcBuildingStorey.")

    result = {"source": os.path.basename(args.ifc), "unit": "m",
              "storeys": [], "summary": {}}
    properties = {}
    status_count = defaultdict(Counter)   # loai -> trang thai -> so luong

    for storey in storeys:
        elev = storey_elevation(storey, unit_scale)
        cut_z = elev + args.cut_offset
        items = []
        for el in elements_in_storey(storey):
            cat = category_of(el)
            if cat is None:
                continue
            rec = extract_element(el, cat, cut_z, settings, unit_scale)
            rec["category"] = cat
            items.append(rec)
            status_count[cat][rec["status"]] += 1
            if not args.no_props:
                try:
                    psets = E.get_psets(el)
                except Exception:
                    psets = {}
                etype = E.get_type(el)
                properties[el.GlobalId] = {
                    "name": el.Name, "type": el.is_a(),
                    "type_name": etype.Name if etype else None,
                    "storey": storey.Name, "psets": psets,
                }
        result["storeys"].append({
            "guid": storey.GlobalId, "name": storey.Name,
            "elevation": round(elev, ROUND), "cut_z": round(cut_z, ROUND),
            "bounds": bounds_of(items), "elements": items,
        })
        print(f"[{storey.Name}] elevation={elev:.2f} m, "
              f"{len(items)} phan tu, cat o z={cut_z:.2f} m")

    result["summary"] = {cat: dict(c) for cat, c in status_count.items()}

    with open(os.path.join(args.out, "per_storey.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    if not args.no_props:
        with open(os.path.join(args.out, "properties.json"), "w", encoding="utf-8") as f:
            json.dump(properties, f, ensure_ascii=False, default=str)

    print("\nTong ket theo loai phan tu (status):")
    for cat, c in result["summary"].items():
        print(f"  {cat:16s} {dict(c)}")
    bad = sum(n for c in status_count.values() for s, n in c.items() if s != "ok")
    if bad:
        print(f"\nCo {bad} phan tu khong ve duoc. Xem truong 'status' va "
              f"'representations' trong per_storey.json de biet ly do.")


if __name__ == "__main__":
    main()