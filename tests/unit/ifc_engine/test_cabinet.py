"""M18 — xếp thiết bị bảo vệ trong tủ và hình tủ cho tab 3D (§6.5)."""

from __future__ import annotations

import math

import ifcopenshell
import pytest

from contracts.common import Dimensions
from contracts.sizing import ProtectionSpec
from ifc_engine.layers import panel_devices
from ifc_engine.shapes import build_cabinet
from ifc_engine.writers.common import new_layer
from ifc_engine.writers.panels import protective_device_global_id, write_panels
from tests.unit.ifc_engine.test_layers_devices import FIXTURE
from tests.unit.ifc_engine.test_layers_panels import world_box
from tests.unit.ifc_engine.test_routing_writer import scenario
from tests.unit.ifc_engine.test_shapes import assert_closed
from tools.phase2.panel_shapes import panel_shapes

CABINET = Dimensions(width_m=0.29, height_m=0.25, depth_m=0.095)


def breaker(modules=1.0, kind="mcb", poles=1) -> ProtectionSpec:
    return ProtectionSpec(
        protective_device_id="d",
        catalog_id="c",
        kind=kind,
        in_a=16,
        poles=poles,
        curve=None,
        breaking_capacity_ka=None,
        idn_ma=None,
        rcd_type=None,
        modules=modules,
        i2t_a2s=None,
    )


def boxes(slots):
    out = []
    for slot in slots:
        low, high = slot.shape.bounds
        out.append(
            (
                [a + o for a, o in zip(low, slot.at_m, strict=True)],
                [a + o for a, o in zip(high, slot.at_m, strict=True)],
            )
        )
    return out


@pytest.mark.parametrize("count", [1, 2, 7, 12, 24, 40])
@pytest.mark.parametrize(
    "size",
    [CABINET, Dimensions(width_m=0.2, height_m=0.22, depth_m=0.11),
     Dimensions(width_m=0.4, height_m=0.55, depth_m=0.095)],
)  # fmt: skip
def test_devices_stay_inside_and_do_not_overlap(count, size):
    devices = [breaker((1, 2, 3, 1.5)[i % 4]) for i in range(count)]
    shell, slots = build_cabinet(size, devices)
    low, high = shell.bounds
    assert (low, high) == (
        pytest.approx((-size.width_m / 2, 0, -size.height_m / 2)),
        pytest.approx((size.width_m / 2, size.depth_m, size.height_m / 2)),
    )
    placed = boxes(slots)
    assert len(placed) == count
    for box_low, box_high in placed:
        assert all(a < b for a, b in zip(low, box_low, strict=True))
        assert all(a > b for a, b in zip(high, box_high, strict=True))
    for i, a in enumerate(placed):
        for b in placed[i + 1 :]:
            assert any(a[1][k] <= b[0][k] + 1e-5 or b[1][k] <= a[0][k] + 1e-5 for k in (0, 2))


def test_width_follows_modules_and_order_is_left_to_right():
    _, (first, second) = build_cabinet(CABINET, [breaker(1), breaker(3)])
    assert second.shape.size.width_m == pytest.approx(3 * first.shape.size.width_m, abs=1e-4)
    assert first.at_m[0] > second.at_m[0]  # nhìn từ trước, +X nằm bên trái


def test_spare_modules_leave_room():
    _, (tight,) = build_cabinet(CABINET, [breaker()])
    _, (spare,) = build_cabinet(CABINET, [breaker()], modules_available=12)
    assert spare.shape.size.width_m < tight.shape.size.width_m


def test_zero_modules_and_triangle_limits():
    shell, slots = build_cabinet(CABINET, [breaker(0), breaker(0)])
    assert len(slots) == 2 and shell.triangle_count <= 400
    assert_closed(shell)
    for kind in ("mcb", "mccb", "rccb", "rcbo", "isolator"):
        for poles in (1, 2, 3, 4):
            _, (slot,) = build_cabinet(CABINET, [breaker(poles, kind, poles)])
            assert slot.shape.triangle_count <= 60
            assert_closed(slot.shape)


def test_preliminary_cabinet_is_empty():
    shell, slots = build_cabinet(CABINET)
    assert slots == [] and shell.size == CABINET


@pytest.mark.parametrize(("mounting", "proud_m"), [("surface", 0.0), ("recessed", 0.01)])
def test_workbench_matches_the_ifc(tmp_path, mounting, proud_m):
    panels, _, sizing, _, _ = scenario()
    (only,) = panels.panels
    location = only.location.model_copy(update={"mounting": mounting})
    panels = panels.model_copy(update={"panels": [only.model_copy(update={"location": location})]})
    layer = new_layer(ifcopenshell.open(str(FIXTURE)), "proj:panels", "layer_panels.ifc")
    selections = {s.panel_id: s for s in sizing.panel_selections}
    write_panels(layer, panels.panels, selections, panel_devices(panels, sizing))
    layer.file.write(str(tmp_path / "panels.ifc"))
    model = ifcopenshell.open(str(tmp_path / "panels.ifc"))
    web = panel_shapes(panels, sizing)
    (panel,) = panels.panels
    item, at = web["items"][panel.panel_id], panel.location.position_m
    a, (dx, dy) = math.radians(item["rotation_deg"]), item["shift_m"]

    def world(key, offset=(0.0, 0.0, 0.0)):
        points = []
        for part in web["shapes"][key]["parts"]:
            flat = part["positions"]
            for i in range(0, len(flat), 3):
                x, y, z = (c + o for c, o in zip(flat[i : i + 3], offset, strict=True))
                points.append(
                    (
                        at.x + dx + x * math.cos(a) - y * math.sin(a),
                        at.y + dy + x * math.sin(a) + y * math.cos(a),
                        at.z + z,
                    )
                )
        return tuple(min(p[k] for p in points) for k in range(3)), tuple(
            max(p[k] for p in points) for k in range(3)
        )

    def same(web_box, element):
        for got, expected in zip(world_box(model, element), web_box, strict=True):
            assert got == pytest.approx(expected, abs=1e-5)

    (board,) = model.by_type("IfcElectricDistributionBoard")
    same(world(item["shape"]), board)
    # Pháp tuyến +Y: tủ âm tường nhô 1 cm, điểm đặt trong IFC vẫn là position_m.
    assert world_box(model, board)[0][1] == pytest.approx(at.y + proud_m, abs=1e-5)
    origin = board.ObjectPlacement.RelativePlacement.Location.Coordinates
    assert origin == pytest.approx((at.x * 1000, at.y * 1000, at.z * 1000))
    main = model.by_guid(protective_device_global_id("proj", "main", panel.panel_id))
    same(world(item["inner"][0]["shape"], item["inner"][0]["at_m"]), main)  # CB tổng đứng đầu
    assert len(item["inner"]) == len(model.by_type("IfcProtectiveDevice"))


def test_without_sizing_the_cabinet_uses_the_envelope():
    panels, *_ = scenario()
    (item,) = panel_shapes(panels, None)["items"].values()
    assert item["inner"] == []
