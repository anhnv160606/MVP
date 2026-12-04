"""F028 — ``design_apply`` (``tools/phase3/design_apply.py``): layer cuối + working model trên IFC mẫu.

Integration không chạm cloud: IFC mẫu + fake Supabase (Storage, ``project_files``). Kiểm: model gộp
(base + ``layer_devices`` + ``layer_panels`` cuối + ``layer_routing``) qua ``ifcopenshell.validate``
không lỗi ở phần tử hệ thống; apply lại (kể cả sau crash giữa chừng) cho cùng file, cùng SHA-256.
"""

from __future__ import annotations

import hashlib

import ifcopenshell
import pytest

from contracts.common import Dimensions, ErrorCode, Stage
from database.errors import StoreConflict
from ifc_engine.layers import build_layer
from ifc_engine.validator import validate_model
from tests.fakes.fake_supabase import FakeSupabase
from tests.integration.ifc_engine.test_layers_merge import CrashOnce
from tests.support.storage_read import stored_ifc
from tests.unit.ifc_engine.test_layers_devices import FIXTURE
from tests.unit.ifc_engine.test_routing_writer import scenario
from tools.phase3.design_apply import design_apply

PLAN = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def setup(tmp_path):  # noqa: ANN201
    panels, routing, sizing, placement, snapshot = scenario()
    client = FakeSupabase()
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    devices_layer = build_layer(
        Stage.DEVICES,
        placement,
        {"D": Dimensions(width_m=0.1, height_m=0.08, depth_m=0.05)},
        FIXTURE,
        tmp_path / "layer_devices.ifc",
        project_id,
    )
    revision = {"plan_id": PLAN, "version": 2, "payload": sizing.model_dump(mode="json")}
    args = dict(
        client=client,
        base_path=FIXTURE,
        devices_layer=devices_layer,
        placement=placement,
        panels=panels,
        routing=routing,
        snapshot=snapshot,
        workdir=tmp_path / "apply",
    )
    return client, project_id, revision, args


def test_design_apply_validates_and_is_idempotent(setup, tmp_path):
    client, project_id, revision, args = setup
    bucket = client.storage.from_("ifc-files")
    original = client.storage.from_
    crashing = CrashOnce(bucket)
    client.storage.from_ = lambda name: crashing if name == "ifc-files" else original(name)
    with pytest.raises(OSError):
        design_apply(project_id, revision, **args)
    client.storage.from_ = original

    first, files = design_apply(project_id, revision, **args)
    assert first.status == "ok" and first.data is not None
    rows = {r["file_kind"]: r for r in client.tables["project_files"]}
    assert sorted(rows) == ["layer_panels", "layer_routing", "working_model"]
    assert (
        rows["layer_routing"]["object_path"] == f"{project_id}/layers/routing/sizing-{PLAN}-v2.ifc"
    )
    assert rows["layer_panels"]["object_path"] == f"{project_id}/layers/panels/sizing-{PLAN}-v2.ifc"
    assert [f["file_id"] for f in files] == [
        rows["layer_panels"]["id"],
        rows["layer_routing"]["id"],
    ]
    assert {f["kind"] for f in files} == {"ifc_layer"}
    assert first.data.layer_file_id == rows["layer_routing"]["id"]

    # model gộp: ifcopenshell.validate không lỗi ở phần tử hệ thống sinh
    working = stored_ifc(bucket, rows["working_model"]["object_path"])
    path = tmp_path / "working.ifc"
    path.write_bytes(working)
    model = ifcopenshell.open(str(path))
    assert model.by_type("IfcCableSegment") and model.by_type("IfcCableCarrierSegment")
    assert model.by_type("IfcProtectiveDevice") and model.by_type("IfcDistributionCircuit")
    first_system = min(e.id() for e in model.by_type("IfcCableSegment"))
    report = validate_model(
        path,
        first_system_step_id=min(first_system, min(e.id() for e in model.by_type("IfcOutlet"))),
        system_global_ids=[
            e.GlobalId for e in model.by_type("IfcElement") if e.id() >= first_system
        ],
    )
    assert report.valid, [i.message for i in report.system_errors]

    # chạy lại: cùng file_id, cùng SHA-256, không thêm dòng
    second, files_again = design_apply(project_id, revision, **args)
    assert files_again == files and second.data == first.data
    assert len(client.tables["project_files"]) == 3
    assert (
        hashlib.sha256(stored_ifc(bucket, rows["layer_routing"]["object_path"])).hexdigest()
        == (files[1]["content_hash"])
    )


def test_design_apply_rejects_panel_without_cabinet(setup):
    client, project_id, revision, args = setup
    payload = {**revision["payload"], "panel_selections": []}
    with pytest.raises(StoreConflict) as error:
        design_apply(project_id, {**revision, "payload": payload}, **args)
    assert error.value.code == ErrorCode.CABINET_NOT_FOUND
    assert not client.tables.get("project_files")
