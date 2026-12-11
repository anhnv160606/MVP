"""F040 — ``devices_get_room_brief`` / ``placement_upsert_room`` trên IFC mẫu (fake Supabase)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from contracts.questionnaire import LoadRequirement
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tools.phase1.placement_drafts import LockConflict, device_id_for
from tools.phase1.room_tools import RoomTools

BEDROOM = "3w0zWKm7n8SB1qbfwUzt0J"


def requirement(rid="REQ-1", space=HALL, load="TẢI-002"):
    return LoadRequirement(
        requirement_id=rid,
        space_id=space,
        load_class_id=load,
        count=1,
        p_w=150,
        power_factor=0.9,
        phases=1,
        dedicated_circuit=None,
        hint=None,
    )


@pytest.fixture
def tools(reader):  # noqa: F811
    return RoomTools(make_service(reader, requirements=[requirement()]))


def lights(brief):
    return [{"type": "light", "slot": s} for s in brief.slots if s.startswith("L")]


def test_brief_is_compact_and_has_slots(tools):
    brief = tools.devices_get_room_brief(HALL).data
    assert set(brief.walls) == {"W1", "W2", "W3", "W4"}
    assert brief.lighting["std"] == "CS-SANH" and brief.lighting["n"] == len(lights(brief))
    kinds = {s[0] for s in brief.slots}
    assert kinds == {"S", "O", "L"}
    assert brief.requirements == [
        {"req": "REQ-1", "load": "TẢI-002", "n": 1, "p_w": 150.0, "tc": "ĐIỂM-003"}
    ]
    assert len(brief.model_dump_json()) < 1500


def test_upsert_room_places_valid_devices(tools):
    brief = tools.brief(HALL)
    outlet = next(s for s in brief.slots if s.startswith("O"))
    items = [
        *lights(brief),
        {"type": "switch", "slot": "S1"},
        {"type": "outlet", "slot": outlet, "req": "REQ-1"},
    ]
    saved = tools.placement_upsert_room(HALL, items, "r1", auto_outlets=False).data
    assert saved.version == 1 and saved.valid, saved.issues
    assert saved.room_devices == len(items) and saved.issues == []
    devices = {d.proposed_id: d for d in tools.service.payload_of(tools.service.latest()).devices}
    sw = devices[f"{HALL}:S1"]
    assert sw.mounting_height_m == pytest.approx(1.25)
    assert sorted(sw.controls_device_ids) == sorted(
        device_id_for(tools.service.project_id, f"{HALL}:{i['slot']}") for i in lights(brief)
    )
    assert devices[f"{HALL}:{outlet}"].mounting_height_m == pytest.approx(0.4)


def test_upsert_keeps_other_rooms_and_respects_locks(tools):
    brief = tools.brief(HALL)
    o1, o2 = [s for s in brief.slots if s.startswith("O")][:2]
    tools.placement_upsert_room(HALL, [{"id": "hall-o", "type": "outlet", "slot": o1}], "r1")
    bed = tools.brief(BEDROOM)
    tools.placement_upsert_room(BEDROOM, lights(bed), "r2")
    service = tools.service
    rooms = {d.space_id for d in service.payload_of(service.latest()).devices}
    assert rooms == {HALL, BEDROOM}  # lưu phòng ngủ không xóa thiết bị sảnh
    outlet = device_id_for(service.project_id, "hall-o")
    op = {
        "op": "lock",
        "entity_type": "device",
        "entity_id": outlet,
        "path": "position_m",
        "reason": "x",
    }
    service.modify(2, [op], "engineer")
    with pytest.raises(LockConflict) as error:
        tools.placement_upsert_room(HALL, [{"id": "hall-o", "type": "outlet", "slot": o2}], "r3")
    assert error.value.code == ErrorCode.LOCK_CONFLICT
    with pytest.raises(LockConflict):
        tools.placement_upsert_room(HALL, [], "r4")  # xóa thiết bị khóa
    kept = tools.placement_upsert_room(HALL, [{"id": "hall-o", "type": "outlet", "slot": o1}], "r5")
    assert kept.data.version == 4
    assert {"id": "hall-o", "type": "outlet", "locked": ["position_m"]} in tools.brief(
        HALL
    ).existing


def test_agent_appliance_on_wall_gets_terminal_point(tools):
    saved = tools.placement_upsert_room(
        HALL,
        [{"id": "ac", "type": "appliance", "wall": "W2@1.50", "tc": "ĐIỂM-006"}],
        "r1",
        auto_outlets=False,
    ).data
    assert saved.terminal_points == 1 and saved.room_devices == 1
    assert not [i for i in saved.issues if i["code"] == ErrorCode.TERMINAL_POINT_MISSING]


def test_lights_carry_lighting_result(tools):
    """F041: đèn mang đèn catalog, công suất, lớp đầu cuối/lớp tải và quy tắc của tính toán chiếu sáng."""
    brief = tools.brief(HALL)
    items = [*lights(brief), {"id": "free", "type": "light", "host": "h", "pos": [0, 0, 3]}]
    items[-1]["host"] = tools.service.ceiling_hosts(HALL)[0]
    tools.placement_upsert_room(HALL, items, "r1")
    result = tools.lighting.room(HALL)
    devices = [d for d in tools.service.payload_of(tools.service.latest()).devices]
    placed = [d for d in devices if d.device_type == "light"]
    assert len(placed) == len(items)
    for device in placed:
        assert device.properties["luminaire"] == {
            "id": result.luminaire_id,
            "name": result.luminaire_id,
            "power_w": 9.0,
            "flux_lm": 900.0,
            "standard_id": "CS-SANH",
            "required_lux": result.required_lux,
        }
        assert device.p_w == 9.0 and device.power_factor == 0.9
        assert device.terminal_class_id == "ĐIỂM-001" and device.load_class_id == "TẢI-001"
        assert device.rule_ids == result.rule_ids and device.requires_supply
    assert brief.notes == []


def test_light_without_terminal_class_is_reported(reader):  # noqa: F811
    service = make_service(reader)
    service.snapshot = service.snapshot.model_copy(
        update={
            "luminaires": [
                x.model_copy(update={"terminal_class_id": None})
                for x in service.snapshot.luminaires
            ]
        }
    )
    tools = RoomTools(service)
    brief = tools.brief(HALL)
    assert any("PLAYBOOK_MISSING_DATA" in n and "ma_lop_dau_cuoi" in n for n in brief.notes)
    tools.placement_upsert_room(HALL, lights(brief)[:1], "r1", auto_outlets=False)
    light = service.payload_of(service.latest()).devices[0]
    assert light.p_w == 9.0  # công suất vẫn lấy từ catalog
    assert light.terminal_class_id is None and light.load_class_id is None


def test_devices_get_names_from_agent_and_playbook(tools):
    """F042: tên Agent ghi + số thứ tự trong phòng; đèn theo catalog; điểm chờ theo thiết bị cấp."""
    brief = tools.brief(HALL)
    o1, o2 = [s for s in brief.slots if s.startswith("O")][:2]
    items = [
        *lights(brief),
        {"type": "outlet", "slot": o1, "req": "REQ-1"},
        {"type": "outlet", "slot": o2, "req": "REQ-1"},
        {"id": "ac", "type": "appliance", "name": "Điều hòa", "wall": "W2@1.50", "tc": "ĐIỂM-006"},
        {"type": "switch", "slot": "S1"},
    ]
    tools.placement_upsert_room(HALL, items, "r1", auto_outlets=False)
    service = tools.service
    devices = {d.proposed_id: d for d in service.payload_of(service.latest()).devices}
    assert all(d.name for d in devices.values())
    outlets = sorted(devices[f"{HALL}:{s}"].name for s in (o1, o2))
    load_name = next(c.name for c in service.snapshot.load_classes if c.load_class_id == "TẢI-002")
    assert outlets == [f"{load_name} 1", f"{load_name} 2"]
    assert devices["ac"].name == "Điều hòa"
    assert devices[f"tp-{devices['ac'].device_id}"].name == "Điểm chờ – Điều hòa"
    # kỹ sư đổi tên → khóa; Agent lưu lại phòng không đổi tên đó, số thứ tự ổ cắm còn lại giữ nguyên
    o1_id = devices[f"{HALL}:{o1}"].device_id
    op = {"op": "set", "entity_type": "device", "entity_id": o1_id, "path": "name"}
    service.modify(1, [{**op, "value": "Ổ cắm TV", "reason": "x"}], "engineer")
    tools.placement_upsert_room(HALL, items, "r2", auto_outlets=False)
    again = {d.proposed_id: d for d in service.payload_of(service.latest()).devices}
    assert again[f"{HALL}:{o1}"].name == "Ổ cắm TV"
    assert again[f"{HALL}:{o2}"].name == load_name  # còn một ổ cùng tên gốc → bỏ số
    light_names = {devices[f"{HALL}:{i['slot']}"].name for i in lights(brief)}
    if len(light_names) > 1:
        assert all(n.startswith("DEN-DL-9W ") for n in light_names)
    else:
        assert light_names == {"DEN-DL-9W"}


def test_bad_references_are_rejected(tools):
    with pytest.raises(ValueError, match="slot"):
        tools.placement_upsert_room(HALL, [{"type": "outlet", "slot": "O99"}], "r1")
    with pytest.raises(ValueError, match="W9"):
        tools.placement_upsert_room(HALL, [{"type": "outlet", "wall": "W9@1"}], "r1")


def test_outlet_slots_carry_tags_and_all_are_placeable(tools):
    """F044: mọi slot O* đều hợp lệ khi lưu; brief có tag cho LLM chọn."""
    brief = tools.brief(HALL)
    outlets = [s for s in brief.slots if s.startswith("O")]
    assert outlets and set(brief.slot_tags) <= set(outlets)
    assert any("trong" in t or "ngoai" in t for t in brief.slot_tags.values())
    saved = tools.placement_upsert_room(
        HALL, [{"type": "outlet", "slot": s} for s in outlets], "r-all", auto_outlets=False
    ).data
    assert saved.room_devices == len(outlets)
    assert not [i for i in saved.issues if i["sev"] == "error"], saved.issues
    rejected = tools.outlet_candidates(HALL).rejected
    assert all(r.reason for r in rejected)


def test_auto_outlets_from_engine_are_saved_valid_and_skippable(tools):
    """F045: brief báo ổ engine tự đặt (A*); lưu phòng kèm ổ đó, có thể bỏ bằng skip_outlets."""
    brief = tools.brief(HALL)
    assert brief.outlets_auto, brief.notes
    labels = sorted(brief.outlets_auto)
    saved = tools.placement_upsert_room(HALL, lights(brief), "r1").data
    assert saved.valid, saved.issues
    assert saved.room_devices == len(lights(brief)) + len(labels)
    service = tools.service
    devices = {d.proposed_id: d for d in service.payload_of(service.latest()).devices}
    auto = [devices[f"{HALL}:{a}"] for a in labels]
    for device in auto:
        info = device.properties["outlet"]
        assert device.device_type == "outlet" and info["room_rule"] in device.rule_ids
        assert device.terminal_class_id == "ĐIỂM-003"
    # chạy lại idempotent: không nhân đôi ổ tự động
    again = tools.placement_upsert_room(HALL, lights(brief), "r2").data
    assert again.room_devices == saved.room_devices
    skipped = tools.placement_upsert_room(HALL, lights(brief), "r3", skip_outlets=labels[:1]).data
    assert skipped.room_devices == saved.room_devices - 1
    kept = {d.proposed_id for d in service.payload_of(service.latest()).devices}
    assert f"{HALL}:{labels[0]}" not in kept


def test_room_without_walls_says_so(tools):
    geometry = tools.service.geometry(HALL)
    tools.service._geometry[HALL] = geometry.model_copy(update={"walls": []})
    brief = tools.brief(HALL)
    assert not [s for s in brief.slots if s[0] in "SO"]
    assert any(str(ErrorCode.GEOMETRY_MISSING) in n for n in brief.notes)
