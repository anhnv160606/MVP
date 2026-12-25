"""M26 — đọc DXF, đoán layer, tách và chồng tầng."""

from __future__ import annotations

import io

import ezdxf
import pytest

from dxf_engine.layers import guess_role
from dxf_engine.reading import DxfError, read_plans


def drawing(
    units: int = 4, door_mm: float = 900, title: str = "MẶT BẰNG TẦNG 1", axes: bool = True
):
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = units
    msp = doc.modelspace()
    if axes:
        for tag, a, b in (("1", (0, -2000), (0, 6000)), ("A", (-2000, 0), (6000, 0))):
            msp.add_line(a, b, dxfattribs={"layer": "A-TRUC"})
            msp.add_text(tag, height=200, dxfattribs={"layer": "A-TRUC"}).set_placement(a)
    msp.add_text(title, height=400).set_placement((0, -3000))
    msp.add_lwpolyline([(0, 0), (4000, 0), (4000, 200), (0, 200)], close=True,
                       dxfattribs={"layer": "A-TUONG"})  # fmt: skip
    msp.add_arc((1000, 0), door_mm, 0, 90, dxfattribs={"layer": "A-CUA-DI"})
    return doc


def payload(doc) -> list[tuple[str, bytes]]:  # noqa: ANN001
    out = io.StringIO()
    doc.write(out)
    return [("mau.dxf", out.getvalue().encode("utf-8"))]


def code(files, **kwargs) -> tuple[str, str]:  # noqa: ANN001
    with pytest.raises(DxfError) as caught:
        read_plans(files, **kwargs)
    return caught.value.code, caught.value.message


def close(a, b) -> bool:  # noqa: ANN001
    """Hai điểm trùng nhau; file mẫu làm tròn 0,1 mm nên cho lệch 0,2 mm."""
    return len(a) == len(b) and all(abs(p - q) < 2e-4 for p, q in zip(a, b, strict=True))


def test_separate_and_combined_files_read_the_same(separate, combined):
    assert [p.name for p in separate.plans] == ["TẦNG 1", "TẦNG 2", "MÁI"]
    assert not separate.issues and not combined.issues
    for a, b in zip(separate.plans, combined.plans, strict=True):
        assert (a.key, a.name, a.roof, a.elevation, a.height, a.slab_thickness) == (
            b.key, b.name, b.roof, b.elevation, b.height, b.slab_thickness,
        )  # fmt: skip
        assert len(a.lines) == len(b.lines) > 0
        for p, q in zip(a.lines, b.lines, strict=True):
            assert p.layer == q.layer and p.closed == q.closed
            assert all(close(i, j) for i, j in zip(p.points, q.points, strict=True))
        assert [(t.layer, t.value) for t in a.texts] == [(t.layer, t.value) for t in b.texts]
        assert all(close(p.at, q.at) for p, q in zip(a.texts, b.texts, strict=True))
        assert [(i.layer, i.attribs) for i in a.blocks] == [(i.layer, i.attribs) for i in b.blocks]
        assert all(close(p.at, q.at) for p, q in zip(a.blocks, b.blocks, strict=True))


def test_axes_and_levels_match_ifc(combined, expected):
    for plan, storey in zip(combined.plans, expected["storeys"], strict=True):
        axes = plan.axes_x | plan.axes_y
        assert axes == pytest.approx(expected["axes"], abs=1e-3)
        assert plan.elevation.value_m == pytest.approx(storey["elevation_m"], abs=1e-4)
        assert plan.elevation.source == "drawing"
    first, second, roof = combined.plans
    assert first.height.value_m == second.height.value_m == 3.3
    assert roof.roof and (roof.height.value_m, roof.height.source) == (0.6, "drawing")
    assert first.slab_thickness.value_m == 0.12


@pytest.mark.parametrize(
    ("layer", "role"),
    [("A-TUONG", "wall"), ("A-TUONG-THAP", "low_wall"), ("A-TUONG-HATCH", "ignore"),
     ("Tường xây", "wall"), ("A-WALL", "wall"), ("A-CỬA-ĐI", "door"), ("A-CUA-SO", "window"),
     ("A-THONG-TANG", "void"), ("A-THANG-KHUAT", "stair_hidden"), ("A-RANH-PHONG", "room_boundary"),
     ("S-DAM", "beam"), ("0", "ignore")],
)  # fmt: skip
def test_guess_role(layer, role):
    assert guess_role(layer) == role


def test_layer_roles_can_be_overridden():
    doc = drawing()
    for e in doc.modelspace().query('*[layer=="A-TUONG"]'):
        e.dxf.layer = "NET-DAM"
    files = payload(doc)
    missing = read_plans(files)
    assert [(i.code, i.severity) for i in missing.issues] == [("WALL_LAYER_MISSING", "error")]
    fixed = read_plans(files, {"NET-DAM": "wall"})
    assert fixed.issues == []
    assert len(fixed.lines(fixed.plans[0], "wall")) == 1
    assert {i.name: i.guessed for i in fixed.layers}["NET-DAM"] is False
    assert code(files, layer_roles={"KHONG-CO": "wall"})[0] == "LAYER_UNKNOWN"
    assert code(files, layer_roles={"NET-DAM": "tuong"})[0] == "LAYER_ROLE_UNKNOWN"


def test_not_a_dxf_file():
    assert code([("a.dxf", b"xin chao")]) == ("DXF_INVALID", "a.dxf không phải file DXF đọc được.")
    assert code([("a.dwg", b"AC1032" + bytes(200))])[0] == "DWG_NOT_SUPPORTED"
    assert code([("a.dxf", b"")])[0] == "DXF_EMPTY"
    assert code([])[0] == "NO_FILE"


def test_units():
    kind, message = code(payload(drawing(units=6)))  # khai mét nhưng vẽ mm
    assert kind == "UNIT_MISMATCH" and "đơn vị mm" in message and "UNITS" in message
    guessed = read_plans(payload(drawing(units=0)))
    assert [i.code for i in guessed.issues] == ["UNIT_GUESSED"]
    assert code(payload(drawing(units=0, door_mm=9)))[0] == "UNIT_UNKNOWN"
    assert code(payload(drawing(units=9)))[0] == "UNIT_UNSUPPORTED"


def test_missing_levels_are_marked_as_assumed():
    plan = read_plans(payload(drawing())).plans[0]
    assert (plan.elevation.value_m, plan.elevation.source) == (0.0, "assumed")
    assert (plan.height.value_m, plan.height.source) == (3.3, "assumed")
    assert (plan.slab_thickness.value_m, plan.slab_thickness.source) == (0.12, "assumed")


def test_stacking_errors():
    assert code(payload(drawing(axes=False)))[0] == "AXES_MISSING"
    [one] = payload(drawing())
    assert code([one, one])[0] == "STOREY_DUPLICATE"
