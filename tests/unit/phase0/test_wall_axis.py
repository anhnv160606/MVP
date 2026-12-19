"""Trục tường dạng IfcIndexedPolyCurve (IFC4, Revit xuất) phải đọc được như IfcPolyline.

Trước đây ``BuildingReader._wall_axis()`` chỉ nhận IfcPolyline → mọi tường của file Revit bị bỏ,
``SpaceGeometry.walls`` rỗng, Agent không đặt được ổ cắm/công tắc ("không có hình học tường").
"""

from __future__ import annotations

from pathlib import Path

import ifcopenshell
import pytest

from ifc_engine.reader import BuildingReader

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"


def _axis_items(model):
    for wall in model.by_type("IfcWall"):
        for rep in wall.Representation.Representations:
            if rep.RepresentationIdentifier == "Axis":
                for i, item in enumerate(rep.Items):
                    if item.is_a("IfcPolyline"):
                        yield rep, i, item


def _to_indexed(path: Path, out: Path, arc: bool = False) -> Path:
    """Đổi trục IfcPolyline → IfcIndexedPolyCurve (cùng điểm); ``arc`` thêm đoạn cung."""
    model = ifcopenshell.open(str(path))
    for rep, i, item in list(_axis_items(model)):
        coords = [tuple(float(c) for c in p.Coordinates) for p in item.Points]
        points = model.create_entity("IfcCartesianPointList2D", CoordList=[c[:2] for c in coords])
        segments = None
        if arc:
            first, last = coords[0], coords[-1]
            mid = ((first[0] + last[0]) / 2 + 0.3, (first[1] + last[1]) / 2 + 0.3)
            points.CoordList = [first[:2], mid, last[:2]]
            segments = [model.create_entity("IfcArcIndex", (1, 2, 3))]
        curve = model.create_entity("IfcIndexedPolyCurve", Points=points, Segments=segments)
        items = list(rep.Items)
        items[i] = curve
        rep.Items = items
    model.write(str(out))
    return out


def _axes(reader: BuildingReader):
    return {wall.GlobalId: (start, end) for wall, start, end, *_ in reader.walls()}


def test_indexed_poly_curve_axis_matches_polyline(tmp_path):
    original = _axes(BuildingReader(FIXTURE, "r"))
    assert original, "fixture phải có tường trục IfcPolyline"
    converted = _axes(BuildingReader(_to_indexed(FIXTURE, tmp_path / "indexed.ifc"), "r"))
    assert converted.keys() == original.keys()
    for gid, (start, end) in original.items():
        assert converted[gid][0] == pytest.approx(start)
        assert converted[gid][1] == pytest.approx(end)


def test_indexed_poly_curve_walls_reach_space_geometry(tmp_path):
    reader = BuildingReader(_to_indexed(FIXTURE, tmp_path / "indexed.ifc"), "r")
    assert any(reader.space_geometry(s.space_id).walls for s in reader.spaces())


def test_curved_axis_is_skipped(tmp_path):
    """Trục có đoạn cung (IfcArcIndex) không xấp xỉ bằng dây cung: tường bị bỏ qua."""
    reader = BuildingReader(_to_indexed(FIXTURE, tmp_path / "arc.ifc", arc=True), "r")
    assert reader.walls() == []
