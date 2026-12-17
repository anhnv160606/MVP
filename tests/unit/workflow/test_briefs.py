"""Brief stage ``devices`` (M12): kết quả bốn engine theo phòng, việc chưa làm được cho kỹ sư."""

from __future__ import annotations

from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tests.unit.phase1.test_room_tools import BEDROOM, requirement
from tools.phase1.room_tools import RoomTools
from workflow.briefs import device_brief, room_index


def test_device_brief_summarises_engine_result(reader):  # noqa: F811
    service = make_service(reader, requirements=[requirement("R-AC", BEDROOM, "TẢI-006")])
    RoomTools(service).seed_devices("r1")
    payload = service.payload_of(service.latest())
    brief = device_brief({"project_id": "p"}, payload, room_index(service), "dời ổ")
    assert brief["rooms_columns"] == ["space_id", "name", "storey", "area_m2", "devices"]
    rows = {row[0]: row for row in brief["rooms"]}
    assert set(rows) == {s.space_id for s in service.spaces()}  # phòng trống vẫn có trong danh sách
    assert rows[HALL][4]["light"] > 0 and rows[HALL][4]["outlet"] > 0
    assert brief["engine_notes"] and brief["engineer_feedback"] == "dời ổ"
