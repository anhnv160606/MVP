"""F011 — gộp base + layer devices, kiểm tra, ``placement_apply`` idempotent.

Integration không chạm cloud: IFC mẫu + fake Supabase (Storage, ``project_files``).
"""

from __future__ import annotations

import hashlib

import ifcopenshell
import pytest

from contracts.common import Stage
from contracts.placement import PlacementPayload
from database.playbook_store import build_snapshot
from ifc_engine.layers import build_layer
from ifc_engine.merger import merge_layers
from ifc_engine.validator import validate_model
from tests.fakes.fake_supabase import FakeSupabase
from tests.support.playbook_fixture import playbook_tables
from tests.unit.ifc_engine.test_layers_devices import DEVICES, FIXTURE, HALL, SIZES
from tools.phase1.placement_apply import placement_apply


@pytest.fixture(scope="module")
def merged(tmp_path_factory):
    folder = tmp_path_factory.mktemp("merge")
    layer = build_layer(
        Stage.DEVICES, PlacementPayload(devices=DEVICES), SIZES, FIXTURE, folder / "l.ifc", "proj"
    )
    report = merge_layers(FIXTURE, [layer], folder / "m1.ifc")
    return folder, layer, report


def test_merge_twice_same_sha256(merged):
    folder, layer, report = merged
    again = merge_layers(FIXTURE, [layer], folder / "m2.ifc")
    assert again.output_sha256 == report.output_sha256
    assert hashlib.sha256((folder / "m1.ifc").read_bytes()).hexdigest() == report.output_sha256
    assert report.element_counts == {"IfcLightFixture": 1, "IfcOutlet": 1, "IfcSwitchingDevice": 1}


def test_merge_preserves_base_global_ids(merged):
    folder, _layer, report = merged
    base_ids = {e.GlobalId for e in ifcopenshell.open(str(FIXTURE)).by_type("IfcRoot")}
    model = ifcopenshell.open(str(folder / "m1.ifc"))
    merged_ids = [e.GlobalId for e in model.by_type("IfcRoot")]
    assert base_ids <= set(merged_ids)
    assert len(merged_ids) == len(set(merged_ids))
    # Khung không gian không bị nhân đôi.
    assert len(model.by_type("IfcProject")) == len(model.by_type("IfcSite")) == 1
    assert len(model.by_type("IfcBuildingStorey")) == 2


def test_merge_rebuilds_spatial_relations_from_pset_link(merged):
    folder, _layer, _report = merged
    model = ifcopenshell.open(str(folder / "m1.ifc"))
    for device in DEVICES:
        element = model.by_guid(device.ifc_global_id)
        assert [r.RelatingStructure.GlobalId for r in element.ContainedInStructure] == [
            device.storey_id
        ]
        assert [r.RelatingStructure.GlobalId for r in element.ReferencedInStructures] == [HALL]
        context = element.Representation.Representations[0].ContextOfItems
        assert context in model.by_type("IfcGeometricRepresentationSubContext")


def test_merged_model_validates(merged):
    folder, _layer, report = merged
    result = validate_model(
        folder / "m1.ifc",
        first_system_step_id=report.first_system_step_id,
        system_global_ids=report.system_global_ids,
    )
    assert result.valid, [i.message for i in result.system_errors]
    # Lỗi có sẵn của file kiến trúc mẫu (IfcStyledItem trùng) chỉ là cảnh báo.
    assert all(i.severity == "warning" for i in result.base_warnings)


class CrashOnce:
    """Storage giả ném lỗi sau khi upload lần đầu (giả lập crash giữa APPLYING)."""

    def __init__(self, bucket):
        self.bucket, self.crashed = bucket, False

    def upload(self, path, data, options=None):
        result = self.bucket.upload(path, data, options)
        if not self.crashed:
            self.crashed = True
            raise OSError("crash sau upload")
        return result

    def __getattr__(self, name):
        return getattr(self.bucket, name)


def test_placement_apply_rerun_same_artifacts(tmp_path):
    client = FakeSupabase()
    project_id = client.table("projects").insert({"name": "p"}).execute().data[0]["id"]
    snapshot = build_snapshot(playbook_tables())
    revision = {
        "plan_id": "11111111-1111-1111-1111-111111111111",
        "version": 1,
        "payload": PlacementPayload(devices=DEVICES).model_dump(mode="json"),
        "diff": {"changes": [{"change": "added"}] * 3},
    }
    args = dict(
        client=client,
        base_path=FIXTURE,
        snapshot=snapshot,
        space_types={HALL: None},
        workdir=tmp_path,
    )
    bucket = client.storage.from_("ifc-files")
    original = client.storage.from_
    crashing = CrashOnce(bucket)
    client.storage.from_ = lambda name: crashing if name == "ifc-files" else original(name)
    with pytest.raises(OSError):
        placement_apply(project_id, revision, **args)
    client.storage.from_ = original
    first, files = placement_apply(project_id, revision, **args)
    second, files_again = placement_apply(project_id, revision, **args)
    assert first.data == second.data and files == files_again
    assert first.data.created == 3
    kinds = sorted(r["file_kind"] for r in client.tables["project_files"])
    assert kinds == ["layer_devices", "working_model"]
    assert all(r["status"] == "ready" for r in client.tables["project_files"])
    assert len(bucket.store) == 2
