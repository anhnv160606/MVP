"""F014 — ``panel_suggest_location`` trên ``Ifc4_SampleHouse.ifc`` với playbook của Supabase project test.

Snapshot playbook đọc thật qua ``PlaybookRepository`` (loại phòng nhận diện bằng ``object_rules``).
Tham số/quy tắc vị trí tủ mà playbook test chưa seed chỉ được bổ sung **trong ngữ cảnh của test**
(không ghi vào playbook); giá trị chỉ dùng trong test.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pytest

from contracts.common import Dimensions, ErrorCode, Point3, SourceRefs
from contracts.panels import PanelDesignContext
from contracts.playbook import DesignParameter, ObjectRule, PanelLocationRule
from database.playbook_store import PlaybookRepository
from database.project_store import ProjectStore, create_file_record
from engines.location.panel_location import BOTTOM_HEIGHT, MIN_PLASTER, SCAN_STEP
from ifc_engine.reader import BuildingReader
from tools.phase2.panel_location import PanelLocationTools, storey_geometry

pytestmark = pytest.mark.cloud

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
TEST_VALUES = {BOTTOM_HEIGHT: 1.5, SCAN_STEP: 0.2, MIN_PLASTER: 0.02}


def _space_rule(keyword: str, space: str) -> ObjectRule:
    return ObjectRule(
        rule_id=f"TEST-{space}",
        name=space,
        ifc_field="Name",
        keywords=[keyword],
        match_method="contains",
        terminal_class_id=None,
        common_spaces=space,
        extra_condition=None,
        warning_action=None,
        verification_status="Cần xác minh",
    )


# IFC mẫu đặt tên phòng tiếng Anh; playbook nhận diện theo từ khóa tiếng Việt → bổ sung trong test.
TEST_SPACE_RULES = [
    _space_rule("Living room", "Phòng khách"),
    _space_rule("Bedroom", "Phòng ngủ"),
    _space_rule("Entrance hall", "Sảnh"),
]


def _param(code: str, value: float) -> DesignParameter:
    return DesignParameter(
        code=code,
        group="vi_tri_tu",
        value_num=value,
        value_text=None,
        unit="m",
        description=f"{code} (giá trị test)",
        standard_ref=None,
        verification_status="Cần xác minh",
    )


@pytest.fixture
def setup(cloud_client, cloud_project):
    project_id = cloud_project["id"]
    sha = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    file_row = create_file_record(
        cloud_client,
        {
            "project_id": project_id,
            "file_kind": "architecture",
            "original_name": FIXTURE.name,
            "object_path": f"{project_id}/architecture/{uuid.uuid4().hex}.ifc",
            "size_bytes": FIXTURE.stat().st_size,
            "sha256": sha,
            "ifc_schema": "IFC4",
        },
    )
    ProjectStore(cloud_client).create_state(
        project_id, architecture_file_id=file_row["id"], model_revision=sha
    )
    snapshot = PlaybookRepository(cloud_client).snapshot(project_id)
    context = PanelDesignContext(
        context_id=f"ctx-{project_id}",
        source_refs=SourceRefs(
            project_id=project_id,
            architecture_file_id=file_row["id"],
            model_revision=sha,
            playbook_revision=snapshot.playbook_revision,
        ),
        supply=snapshot.supply_profiles[0],
        devices=[],
        storeys=[],
        circuit_rules=snapshot.circuit_rules,
        rcd_rules=snapshot.rcd_rules,
        panel_location_rules=snapshot.panel_location_rules,
        panel_envelopes=snapshot.panel_envelopes,
        parameters=sorted(snapshot.parameters.values(), key=lambda p: p.code),
    )
    reader = BuildingReader(FIXTURE, sha, [*TEST_SPACE_RULES, *snapshot.object_rules])
    storey = next(s for s in reader.storeys() if reader.spaces(s.storey_id))
    return context, reader, storey


def completed(context: PanelDesignContext, rules=None) -> PanelDesignContext:
    """Bổ sung (chỉ trong test) tham số vị trí tủ mà playbook test chưa có."""
    have = {p.code for p in context.parameters if p.value_num is not None}
    extra = [_param(code, value) for code, value in TEST_VALUES.items() if code not in have]
    update: dict = {"parameters": [*context.parameters, *extra]}
    if rules is not None:
        update["panel_location_rules"] = [*context.panel_location_rules, *rules]
    return context.model_copy(update=update)


def suggest(context, reader, storey, depth=0.08, mounting="recessed", max_candidates=20):
    return PanelLocationTools(context, reader).panel_suggest_location(
        "panel-main",
        "main",
        storey.storey_id,
        Point3(x=0.0, y=0.0, z=storey.elevation_m),
        Dimensions(width_m=0.4, height_m=0.5, depth_m=depth),
        mounting=mounting,
        max_candidates=max_candidates,
    )


def test_real_playbook_missing_location_parameters_blocks(setup):
    context, reader, storey = setup
    have = {p.code for p in context.parameters if p.value_num is not None}
    absent = {code for code in TEST_VALUES if code not in have}
    result = suggest(context, reader, storey)
    if not absent:
        assert result.status in ("ok", "partial")
        return
    assert result.status == "blocked"
    assert {i.code for i in result.issues} == {ErrorCode.PLAYBOOK_MISSING_DATA.value}
    assert {m.entity_id for m in result.missing_data} == absent


def test_forbidden_space_type_never_returned_on_fixture(setup):
    context, reader, storey = setup
    free = suggest(completed(context), reader, storey, mounting="surface")
    assert free.status == "ok" and free.data is not None and free.data.candidates
    types = {s.space_id: s.space_type for s in reader.spaces(storey.storey_id)}
    best_type = types[free.data.candidates[0].location.space_id]
    assert best_type is not None  # phòng được phân loại theo object_rules

    rule = PanelLocationRule(
        rule_id="TEST-CAM",
        panel_role="all",
        space_type=best_type,
        allowed=False,
        penalty=0.0,
        min_door_clearance_m=None,
        verification_status="Cần xác minh",
    )
    banned = suggest(completed(context, [rule]), reader, storey, mounting="surface")
    assert banned.data is not None and banned.data.candidates  # vẫn có phòng khác
    assert all(types[c.location.space_id] != best_type for c in banned.data.candidates)


def test_recessed_panel_rejected_on_walls_thinner_than_depth_plus_plaster(setup):
    context, reader, storey = setup
    ctx = completed(context)
    plaster = next(p.value_num for p in ctx.parameters if p.code == MIN_PLASTER)
    assert plaster is not None
    geometry = storey_geometry(reader, storey.storey_id)
    thickness = {w.wall_id: w.thickness_m for g in geometry.geometries.values() for w in g.walls}
    thickest = max(thickness.values())

    too_deep = thickest - plaster + 0.01
    none = suggest(ctx, reader, storey, depth=too_deep)
    assert none.status == "partial" and none.data is not None and none.data.candidates == []
    invalid = [i for i in none.issues if i.code == ErrorCode.PANEL_LOCATION_INVALID.value]
    assert invalid and invalid[0].data["rejected"]["wall_too_thin"] > 0

    depth = round(thickest - plaster - 0.01, 3)
    assert depth > 0
    ok = suggest(ctx, reader, storey, depth=depth)
    assert ok.data is not None and ok.data.candidates
    for candidate in ok.data.candidates:
        assert thickness[candidate.location.host_id] >= depth + plaster
        assert candidate.location.mounting == "recessed"
    # Lắp nổi không phụ thuộc độ dày tường: có ứng viên trên tường mỏng hơn
    surface = suggest(ctx, reader, storey, depth=too_deep, mounting="surface")
    assert surface.data is not None and surface.data.candidates
