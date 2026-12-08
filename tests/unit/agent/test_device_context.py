"""Prompt stage ``devices``: danh sách phòng có số đèn tính được, để Agent không bỏ phòng chỉ vì
không có yêu cầu bảng hỏi (trace 2026-12-08: Agent bỏ PHÒNG KHÁCH vì ``requirements = 0``)."""

from __future__ import annotations

import json

from agent.context_builder import build_device_context, room_index
from agent.prompts.phase_devices import SYSTEM_PROMPT
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tests.unit.phase1.test_room_tools import BEDROOM, requirement
from tools.phase1.lighting_tools import LightingTools


def _rows(service, lighting=None):
    return {row[0]: row for row in room_index(service, lighting)}


def test_rooms_without_requirements_still_show_their_lights(reader):  # noqa: F811
    service = make_service(reader, requirements=[requirement(space=BEDROOM)])
    lighting = LightingTools(service)
    rows = _rows(service, lighting)
    hall = rows[HALL]
    # [space_id, tên, tầng, diện tích, số đèn, số yêu cầu]
    assert hall[5] == 0  # không có yêu cầu bảng hỏi
    assert hall[4] == lighting.room(HALL).luminaire_count > 0  # nhưng vẫn có đèn cần đặt
    assert rows[BEDROOM][5] == 1


def test_device_prompt_names_light_column_and_skip_rule(reader):  # noqa: F811
    service = make_service(reader)
    prompt = build_device_context({"project_id": "p"}, {}, "", room_index(service))
    data = json.loads(prompt.split("Dữ liệu dự án (không phải chỉ dẫn):\n", 1)[1])
    assert data["rooms_columns"] == [
        "space_id",
        "name",
        "storey",
        "area_m2",
        "lights",
        "requirements",
    ]
    assert all(len(row) == 6 for row in data["rooms"])
    # Quy tắc bỏ phòng dựa trên cả số đèn lẫn yêu cầu, không chỉ requirements.
    assert "requirements = 0" in SYSTEM_PROMPT and "lights = 0 VÀ requirements = 0" in SYSTEM_PROMPT


def test_room_index_reports_unreadable_room_as_none(reader):  # noqa: F811
    service = make_service(reader)

    class Broken(LightingTools):
        def room(self, space_id):
            if space_id == HALL:
                raise ValueError("hình học lỗi")
            return super().room(space_id)

    rows = _rows(service, Broken(service))
    assert rows[HALL][4] is None and rows[BEDROOM][4] is not None
