"""F017 — layer ``panels`` tất định (``ifc_engine/layers.py``, ``writers/panels.py``)."""

from __future__ import annotations

import hashlib

import ifcopenshell
import ifcopenshell.util.element
import pytest

from contracts.common import Dimensions, EntityMeta, Point3, Stage
from contracts.panels import Panel, PanelLocation, PanelPlanPayload
from contracts.placement import Orientation
from ifc_engine.ids import deterministic_global_id
from ifc_engine.layers import build_layer
from tests.unit.ifc_engine.test_layers_devices import FIXTURE, GROUND, HALL, PARTITION

META = EntityMeta(origin="agent", inputs_fingerprint="a" * 64, updated_in_version=1)


def panel(located: bool = True) -> Panel:
    return Panel(
        panel_id="panel-main",
        name="TĐ-T1",
        role="main",
        storey_id=GROUND,
        served_storey_ids=[GROUND],
        phases=["L1"],
        envelope_m=Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1),
        location=PanelLocation(
            space_id=HALL,
            host_id=PARTITION,
            position_m=Point3(x=2.0, y=-0.5, z=1.75),
            orientation=Orientation(yaw_deg=90),
            mounting="surface",
        )
        if located
        else None,
        meta=META,
    )


def payload(*panels: Panel) -> PanelPlanPayload:
    return PanelPlanPayload(
        context_id="ctx-1",
        topology_mode="centralized",
        supply_profile_id="N-1P-TT",
        panels=list(panels),
        feeders=[],
        circuits=[],
        rcd_groups=[],
        phase_loads=[],
    )


def test_panels_layer_is_deterministic_and_on_storey(tmp_path):
    first = build_layer(Stage.PANELS, payload(panel()), {}, FIXTURE, tmp_path / "a.ifc", "proj")
    again = build_layer(Stage.PANELS, payload(panel()), {}, FIXTURE, tmp_path / "b.ifc", "proj")
    assert (
        hashlib.sha256(first.read_bytes()).digest() == hashlib.sha256(again.read_bytes()).digest()
    )

    model = ifcopenshell.open(str(first))
    (board,) = model.by_type("IfcElectricDistributionBoard")
    assert board.GlobalId == deterministic_global_id("proj:panels", "panel-main", "element")
    assert board.PredefinedType == "SWITCHBOARD"
    assert [r.RelatingStructure.GlobalId for r in board.ContainedInStructure] == [GROUND]
    design = ifcopenshell.util.element.get_pset(board, "Pset_MVP_Design")
    assert design["Status"] == "preliminary" and design["PanelId"] == "panel-main"
    (body,) = board.Representation.Representations
    assert body.RepresentationIdentifier == "Body"
    solid = body.Items[0]
    # Đơn vị dự án mm: chiều cao 0,5 m, rộng 0,4 m, sâu 0,1 m (theo pháp tuyến).
    assert solid.Depth == pytest.approx(500.0)
    assert (solid.SweptArea.XDim, solid.SweptArea.YDim) == pytest.approx((100.0, 400.0))
    assert not model.by_type("IfcProtectiveDevice")


def test_unlocated_panel_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="chưa có vị trí"):
        build_layer(Stage.PANELS, payload(panel(False)), {}, FIXTURE, tmp_path / "x.ifc", "proj")


def test_payload_type_must_match_stage(tmp_path):
    with pytest.raises(ValueError, match="Chưa hỗ trợ layer"):
        build_layer(Stage.DEVICES, payload(panel()), {}, FIXTURE, tmp_path / "x.ifc", "proj")
