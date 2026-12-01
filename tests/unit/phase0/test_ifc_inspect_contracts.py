"""F008 — đọc IFC trả contract §9.3 và upload IFC4 (fixture mẫu, fake Supabase, không mạng)."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid
import pytest
from pydantic import TypeAdapter

from contracts.common import ErrorCode, canonical_hash
from contracts.playbook import ObjectRule
from contracts.project import (
    Adjacency,
    BuildingSummary,
    ElementRef,
    IfcUploadInput,
    Opening,
    Space,
    SpaceGeometry,
    Storey,
)
from database.errors import VersionConflict
from database.project_store import ProjectStore
from ifc_engine.reader import BuildingReader, space_type_label
from tests.fakes.fake_supabase import FakeSupabase
from tools.phase0.ifc_inspect import IfcInspection
from tools.phase0.ifc_upload import check_ifc_file, ifc_upload_architecture
from tools.registry import ToolRegistry

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
LIVING, BEDROOM, HALL, ROOF = (
    "3w0zWKm7n8SB1qbfwUzt0U",
    "3w0zWKm7n8SB1qbfwUzt0J",
    "3w0zWKm7n8SB1qbfwUzt0G",
    "09J5N7xMHBfQZeQGAEMota",
)
PARTITION, DOOR_LIVING_BEDROOM = "3cUkl32yn9qRSPvBJVyWXt", "3cUkl32yn9qRSPvBJVyWax"


def shaft_rule(keyword: str) -> ObjectRule:
    """Quy tắc giả (dữ liệu test), giống dòng NHẬN-016 của playbook."""
    return ObjectRule(
        rule_id="NHẬN-TEST",
        name="hộp kỹ thuật",
        ifc_field="IfcSpace",
        keywords=[keyword],
        match_method="ci",
        terminal_class_id=None,
        common_spaces="Hộp kỹ thuật",
        extra_condition=None,
        warning_action=None,
        verification_status="Cần xác minh",
    )


@pytest.fixture(scope="module")
def inspection() -> IfcInspection:
    return IfcInspection(FIXTURE, "rev-test")


def test_inspect_sample_house_storeys_spaces(inspection):
    storeys = inspection.ifc_get_storeys().data
    assert [s.name for s in storeys] == ["Ground Floor", "Roof"]
    assert storeys[1].elevation_m == pytest.approx(2.5)  # fixture mm → mét
    assert storeys[0].height_m == pytest.approx(2.5) and storeys[1].height_m is None
    spaces = inspection.ifc_get_spaces().data
    assert len(spaces) == 4
    living = next(s for s in spaces if s.space_id == LIVING)
    assert living.storey_id == storeys[0].storey_id
    assert living.bbox.max.z == pytest.approx(2.5)
    assert living.space_type is None  # không có quy tắc playbook → không đoán theo tên
    ground = inspection.ifc_get_spaces(storeys[0].storey_id).data
    assert {s.space_id for s in ground} == {LIVING, BEDROOM, HALL}


def test_space_geometry_has_ceiling_z(inspection):
    result = inspection.ifc_get_space_geometry(LIVING)
    geometry = result.data
    assert geometry.floor_z_m == pytest.approx(0.0)
    assert geometry.ceiling_z_m == pytest.approx(2.2)
    assert geometry.slab_above_bottom_z_m == pytest.approx(2.335)
    assert len(geometry.footprint) == 6  # phòng khách chữ L
    assert result.issues == []
    walls = {w.wall_id: w for w in geometry.walls}
    assert walls[PARTITION].is_external is False
    assert walls[PARTITION].thickness_m == pytest.approx(0.095, abs=1e-3)
    assert DOOR_LIVING_BEDROOM in walls[PARTITION].openings


def test_space_without_ceiling_reports_geometry_missing(inspection):
    result = inspection.ifc_get_space_geometry(ROOF)
    assert result.data.ceiling_z_m is None
    assert result.issues[0].code == ErrorCode.GEOMETRY_MISSING
    assert result.issues[0].data == {"missing": "ceiling"}


def test_doors_and_adjacency(inspection):
    openings = inspection.ifc_get_doors_windows(BEDROOM).data
    assert {(o.kind, o.element_id) for o in openings} >= {("door", DOOR_LIVING_BEDROOM)}
    assert all(o.host_wall_id for o in openings)
    roof_openings = inspection.ifc_get_doors_windows(ROOF).data
    assert roof_openings == []  # cửa tầng dưới không lẫn sang tầng mái
    adjacency = {a.space_id: a for a in inspection.ifc_get_space_adjacency(LIVING).data}
    assert set(adjacency) == {BEDROOM, HALL}
    assert adjacency[BEDROOM].shared_wall_ids == [PARTITION]
    assert adjacency[BEDROOM].door_ids == [DOOR_LIVING_BEDROOM]


def test_search_elements_pages(inspection):
    result = inspection.ifc_search_elements("IfcDoor", limit=2)
    assert result.page.total == 3 and result.page.next_offset == 2
    assert len(result.data) == 2 and all(e.ifc_class == "IfcDoor" for e in result.data)
    with pytest.raises(ValueError):
        inspection.ifc_search_elements("IfcNotAClass")


def test_inspect_outputs_validate_against_contracts(inspection):
    registry = ToolRegistry()
    for tool in inspection.tools():
        registry.add(tool)
    expected = {
        "ifc_get_building_summary": ({}, BuildingSummary),
        "ifc_get_storeys": ({}, list[Storey]),
        "ifc_get_spaces": ({}, list[Space]),
        "ifc_get_space_geometry": ({"space_id": BEDROOM}, SpaceGeometry),
        "ifc_get_doors_windows": ({"space_id": BEDROOM}, list[Opening]),
        "ifc_get_space_adjacency": ({"space_id": BEDROOM}, list[Adjacency]),
        "ifc_search_elements": ({"ifc_class": "IfcWall"}, list[ElementRef]),
    }
    assert {s["name"] for s in registry.schemas()} == set(expected)
    for name, (arguments, model) in expected.items():
        result = registry.execute(name, arguments)
        assert result["status"] == "ok", (name, result)
        TypeAdapter(model).validate_python(result["data"])
    bad = registry.execute("ifc_get_space_geometry", {"space_id": "khong-ton-tai"})
    assert bad["status"] == "error" and bad["issues"][0]["code"] == ErrorCode.INVALID_TOOL_CALL


def test_summary_deterministic_and_shaft_from_playbook_rule():
    plain = BuildingReader(FIXTURE, "r").summary()
    again = BuildingReader(FIXTURE, "r").summary()
    assert canonical_hash(plain) == canonical_hash(again)
    assert plain.has_ceilings and plain.shaft_space_ids == []
    ruled = BuildingReader(FIXTURE, "r", [shaft_rule("entrance")]).summary()
    assert ruled.shaft_space_ids == [HALL]
    assert ruled.space_count_by_type == {"hop_ky_thuat": 1, "unknown": 3}
    assert space_type_label("Cầu thang") == "cau_thang"


# --- upload ----------------------------------------------------------------------------


def write_ifc2x3(path: Path) -> Path:
    """IFC2X3 tối thiểu sinh trong tmp_path (U5): có tầng và phòng, chỉ sai schema."""
    model = ifcopenshell.file(schema="IFC2X3")
    model.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="p")
    model.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="T1")
    model.create_entity("IfcSpace", GlobalId=ifcopenshell.guid.new(), Name="P1")
    model.write(str(path))
    return path


def write_without(path: Path, ifc_class: str) -> Path:
    model = ifcopenshell.open(str(FIXTURE))
    for element in list(model.by_type(ifc_class)):
        ifcopenshell.api.run("root.remove_product", model, product=element)
    model.write(str(path))
    return path


def new_project(client: FakeSupabase) -> str:
    return client.table("projects").insert({"name": "p"}).execute().data[0]["id"]


def upload(client, project_id, path):
    return ifc_upload_architecture(
        IfcUploadInput(project_id=project_id, local_path=str(path), original_name=path.name),
        client=client,
    )


def test_upload_rejects_ifc2x3(tmp_path):
    client = FakeSupabase()
    project_id = new_project(client)
    result = upload(client, project_id, write_ifc2x3(tmp_path / "old.ifc"))
    assert result.status == "error"
    assert result.issues[0].code == ErrorCode.IFC_SCHEMA_UNSUPPORTED
    assert not client.tables.get("project_state")
    assert not client.tables.get("project_files")
    assert client.storage.from_("ifc-files").store == {}


def test_upload_rejects_model_without_spaces(tmp_path):
    result = check_ifc_file(write_without(tmp_path / "nospace.ifc", "IfcSpace"))
    assert result is not None and result.issues[0].code == ErrorCode.IFC_VALIDATION_FAILED
    text = tmp_path / "x.ifc"
    text.write_text("not an ifc", encoding="utf-8")
    assert check_ifc_file(text).issues[0].code == ErrorCode.IFC_VALIDATION_FAILED


def test_upload_without_ceiling_warns(tmp_path):
    client = FakeSupabase()
    project_id = new_project(client)
    result = upload(client, project_id, write_without(tmp_path / "noceil.ifc", "IfcCovering"))
    assert result.status == "ok"
    missing = {i.data.get("missing") for i in result.issues if i.code == ErrorCode.GEOMETRY_MISSING}
    assert missing == {"ceiling", "shaft"}
    assert all(i.severity == "warning" for i in result.issues)
    assert ProjectStore(client).get_state(project_id).model_revision == result.data.sha256


def test_upload_same_file_twice_same_revision():
    client = FakeSupabase()
    project_id = new_project(client)
    first = upload(client, project_id, FIXTURE)
    second = upload(client, project_id, FIXTURE)
    assert first.status == second.status == "ok"
    assert first.data == second.data
    assert first.data.sha256 == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    assert (first.data.storey_count, first.data.space_count) == (2, 4)
    assert {i.data["missing"] for i in first.issues} == {"shaft"}  # fixture có trần
    assert len(client.tables["project_files"]) == 1
    assert len(client.tables["project_state"]) == 1
    assert list(client.storage.from_("ifc-files").store) == [
        f"{project_id}/architecture/{first.data.file_id}.ifc"
    ]
    other = new_project(client)
    assert upload(client, other, FIXTURE).data.file_id != first.data.file_id


def test_upload_different_model_conflicts(tmp_path):
    client = FakeSupabase()
    project_id = new_project(client)
    upload(client, project_id, FIXTURE)
    with pytest.raises(VersionConflict):
        upload(client, project_id, write_without(tmp_path / "noceil.ifc", "IfcCovering"))
    assert uuid.UUID(client.tables["project_files"][0]["id"])
