"""F038 — tool ``lighting_calculate_room`` trên IFC mẫu (PlacementService ghim, fake Supabase)."""

from __future__ import annotations

from contracts.common import ErrorCode
from tests.unit.phase1.test_placement_validate import CEILING, HALL, make_service, reader  # noqa: F401
from tools.phase1.lighting_tools import LightingTools


def test_lighting_calculate_room_on_sample_house(reader):  # noqa: F811
    tools = LightingTools(make_service(reader))
    result = tools.lighting_calculate_room(HALL)
    assert result.status == "ok"
    data = result.data
    assert data.standard_id == "CS-SANH"  # 'Entrance hall' khớp từ khóa 'hall'
    assert data.luminaire_count >= 1 and len(data.points) == data.luminaire_count
    assert data.achieved_lux >= data.required_lux
    assert CEILING in tools.service.ceiling_hosts(HALL)
    assert tools.lighting_calculate_room(HALL).data == data  # cache, tất định


def test_lighting_blocked_without_playbook_data(reader):  # noqa: F811
    service = make_service(reader)
    service.snapshot = service.snapshot.model_copy(update={"lighting_standards": []})
    result = LightingTools(service).lighting_calculate_room(HALL)
    assert result.status == "blocked"
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA
