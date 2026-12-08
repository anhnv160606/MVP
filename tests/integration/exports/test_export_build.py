"""F029 — ``export_build()`` (``tools/phase3/export_build.py``) trên IFC mẫu.

Integration không chạm cloud: IFC mẫu + fake Supabase (Storage, ``project_files``, RPC ``artifact_set``).
Layer đầu vào do ``design_apply`` (F028) sinh. Kiểm: ``model.ifc`` gộp hợp lệ (``ifcopenshell.validate``
không lỗi ở phần tử hệ thống) và có ``Pset_MVP_Design`` §15.1; CSV đúng cột, UTF-8 BOM; xuất lại cho
cùng ``export_id``, cùng byte, không thêm dòng; playbook thiếu tham số → ``PLAYBOOK_MISSING_DATA``.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import ifcopenshell
import ifcopenshell.util.element
import pytest

from contracts.common import Dimensions, ErrorCode, RevisionRef, Stage
from contracts.project import Storey
from database.errors import StoreConflict
from exports.boq import BOQ_COLUMNS, LENGTH_ALLOWANCE_PCT
from exports.cable_schedule import CABLE_SCHEDULE_COLUMNS
from ifc_engine.layers import build_layer
from ifc_engine.validator import validate_model
from tests.fakes.fake_supabase import FakeSupabase
from tests.support.storage_read import stored_ifc
from tests.unit.exports.test_boq import allowance
from tests.unit.ifc_engine.test_layers_devices import FIXTURE
from tests.unit.ifc_engine.test_routing_writer import scenario
from tools.phase3.design_apply import design_apply
from tools.phase3.export_build import ExportInputs, export_build, export_object_path

SIZING_PLAN = "22222222-2222-2222-2222-222222222222"
EXPORT_PLAN = "33333333-3333-3333-3333-333333333333"
HASH = "a" * 64


def ref(stage: Stage, version: int) -> RevisionRef:
    return RevisionRef(stage=stage, plan_id=SIZING_PLAN, version=version, payload_hash=HASH)


@pytest.fixture
def inputs(tmp_path):  # noqa: ANN201
    panels, routing, sizing, placement, snapshot = scenario()
    snapshot = snapshot.model_copy(
        update={"parameters": {**snapshot.parameters, LENGTH_ALLOWANCE_PCT: allowance()}}
    )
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
    revision = {"plan_id": SIZING_PLAN, "version": 2, "payload": sizing.model_dump(mode="json")}
    design_apply(
        project_id,
        revision,
        client=client,
        base_path=FIXTURE,
        devices_layer=devices_layer,
        placement=placement,
        panels=panels,
        routing=routing,
        snapshot=snapshot,
        workdir=tmp_path / "apply",
    )
    bucket = client.storage.from_("ifc-files")
    layers = {"layer_devices": devices_layer}
    for row in client.tables["project_files"]:
        if row["file_kind"] in ("layer_panels", "layer_routing"):
            path = tmp_path / f"{row['file_kind']}.ifc"
            path.write_bytes(stored_ifc(bucket, row["object_path"]))
            layers[row["file_kind"]] = path
    storeys = [
        Storey(storey_id=panels.panels[0].storey_id, name="Tầng 1", elevation_m=0.0, height_m=3.0)
    ]
    data = ExportInputs(
        project_id=project_id,
        plan_id=EXPORT_PLAN,
        version=1,
        sources=[
            ref(Stage.DEVICES, 1),
            ref(Stage.PANELS, 1),
            ref(Stage.ROUTING, 1),
            ref(Stage.SIZING, 2),
        ],
        playbook_revision=snapshot.playbook_revision,
        base_path=FIXTURE,
        layers=layers,
        placement=placement,
        panels=panels,
        routing=routing,
        sizing=sizing,
        snapshot=snapshot,
        storeys=storeys,
        sld=[],
        created_at="2026-12-02T00:00:00+00:00",
    )
    return client, data, tmp_path


def export_files(client: FakeSupabase) -> list[dict]:
    return [r for r in client.tables["project_files"] if "/exports/" in r["object_path"]]


def test_export_build_writes_valid_model_and_csv_idempotently(inputs):
    client, data, tmp_path = inputs
    manifest, issues = export_build(data, client=client, workdir=tmp_path / "exports")
    pid, eid = data.project_id, manifest.export_id
    files = {r["file_kind"]: r for r in export_files(client)}
    assert sorted(files) == ["boq_csv", "cable_schedule_csv", "export_ifc"]
    assert files["export_ifc"]["object_path"] == export_object_path(pid, eid, "model.ifc")
    assert files["export_ifc"]["bucket"] == "ifc-files"
    assert files["boq_csv"]["bucket"] == "artifacts"
    arts = [r for r in client.tables["artifacts"] if r["stage"] == "export"]
    assert sorted(r["kind"] for r in arts) == ["boq", "cable_schedule", "ifc_export"]
    assert {str(r["plan_id"]) for r in arts} == {EXPORT_PLAN} and {r["version"] for r in arts} == {
        1
    }
    assert manifest.ifc.file_id == files["export_ifc"]["id"] and manifest.ifc.status == "ready"
    assert manifest.ifc_validation.valid
    assert [s.stage for s in manifest.sources] == ["devices", "panels", "routing", "sizing"]

    # model.ifc gộp: hợp lệ, đủ hệ điện, Pset_MVP_Design §15.1
    model_bytes = stored_ifc(client.storage.from_("ifc-files"), files["export_ifc"]["object_path"])
    assert manifest.ifc_validation.validated_payload_hash == hashlib.sha256(model_bytes).hexdigest()
    path = tmp_path / "model.ifc"
    path.write_bytes(model_bytes)
    model = ifcopenshell.open(str(path))
    assert model.schema == "IFC4"
    for kind in (
        "IfcOutlet",
        "IfcElectricDistributionBoard",
        "IfcProtectiveDevice",
        "IfcCableSegment",
    ):
        assert model.by_type(kind), kind
    cable = model.by_type("IfcCableSegment")[0]
    pset = ifcopenshell.util.element.get_pset(cable, "Pset_MVP_Design")
    assert pset["ProjectId"] == pid and pset["ExportId"] == eid and pset["Stage"] == "sizing"
    for key in (
        "EntityId",
        "PanelName",
        "Ib_A",
        "In_A",
        "Iz_A",
        "CableDesignation",
        "Length_m",
        "VoltageDrop_pct",
        "VerificationStatus",
    ):
        assert key in pset, key
    outlet = ifcopenshell.util.element.get_pset(model.by_type("IfcOutlet")[0], "Pset_MVP_Design")
    assert outlet["Stage"] == "devices" and outlet["ExportId"] == eid
    first = min(e.id() for e in model.by_type("IfcOutlet"))
    report = validate_model(
        path,
        first_system_step_id=first,
        system_global_ids=[e.GlobalId for e in model.by_type("IfcElement") if e.id() >= first],
    )
    assert report.valid, [i.message for i in report.system_errors]

    # CSV UTF-8 BOM, đúng cột
    artifacts = client.storage.from_("artifacts")
    schedule = artifacts.download(files["cable_schedule_csv"]["object_path"])
    boq = artifacts.download(files["boq_csv"]["object_path"])
    assert schedule.startswith(b"\xef\xbb\xbf") and boq.startswith(b"\xef\xbb\xbf")
    assert schedule.decode("utf-8-sig").splitlines()[0] == ",".join(CABLE_SCHEDULE_COLUMNS)
    assert boq.decode("utf-8-sig").splitlines()[0] == ",".join(BOQ_COLUMNS)
    assert {i.code for i in issues} >= {ErrorCode.PLAYBOOK_MISSING_DATA}  # phụ kiện chưa có mã

    # xuất lại: cùng export_id, cùng byte, không thêm file/artifact
    again, _ = export_build(data, client=client, workdir=tmp_path / "exports-again")
    assert again == manifest
    assert len(export_files(client)) == 3
    assert len([r for r in client.tables["artifacts"] if r["stage"] == "export"]) == 3
    assert (
        stored_ifc(client.storage.from_("ifc-files"), files["export_ifc"]["object_path"])
        == model_bytes
    )


def test_other_sources_give_other_export_id(inputs):
    client, data, tmp_path = inputs
    first, _ = export_build(data, client=client, workdir=tmp_path / "a")
    newer = ExportInputs(**{**data.__dict__, "sources": [*data.sources[:3], ref(Stage.SIZING, 3)]})
    second, _ = export_build(newer, client=client, workdir=tmp_path / "b")
    assert second.export_id != first.export_id
    assert len(export_files(client)) == 6


def test_missing_playbook_parameter_blocks_export_without_upload(inputs):
    client, data, tmp_path = inputs
    snapshot = data.snapshot.model_copy(
        update={
            "parameters": {
                k: v for k, v in data.snapshot.parameters.items() if k != LENGTH_ALLOWANCE_PCT
            }
        }
    )
    broken = ExportInputs(**{**data.__dict__, "snapshot": snapshot})
    with pytest.raises(StoreConflict) as error:
        export_build(broken, client=client, workdir=Path(tmp_path) / "x")
    assert error.value.code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert not export_files(client)
    assert not [r for r in client.tables.get("artifacts", []) if r["stage"] == "export"]
