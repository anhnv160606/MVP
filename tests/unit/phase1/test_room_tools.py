"""F040 — ``devices_get_room_brief`` / ``placement_upsert_room`` trên IFC mẫu (fake Supabase).

F046: Agent không đặt ổ cắm; test F040–F045 đặt ổ theo slot O* dùng ``RoomTools.save_room(...,
allow_outlets=True)`` (đường nội bộ), brief lấy slot O* từ ``RoomTools.slots()``."""

from __future__ import annotations

import math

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
    assert kinds == {"S", "L"}  # F046: không có slot O* cho Agent
    assert brief.requirements == []  # REQ-1 là ổ cắm (ĐIỂM-003 "Ổ cắm") → engine/kỹ sư
    assert brief.outlets_auto == {} and brief.outlets_missing == [] and brief.slot_tags == {}
    assert len(brief.model_dump_json()) < 1500


def test_upsert_room_places_valid_devices(tools):
    brief = tools.brief(HALL)
    outlet = next(s for s in tools.slots(HALL) if s.startswith("O"))
    items = [
        *lights(brief),
        {"type": "switch", "slot": "S1"},
        {"type": "outlet", "slot": outlet, "req": "REQ-1"},
    ]
    saved = tools.save_room(HALL, items, "r1", auto_outlets=False, allow_outlets=True).data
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
    o1, o2 = [s for s in tools.slots(HALL) if s.startswith("O")][:2]
    tools.save_room(
        HALL, [{"id": "hall-o", "type": "outlet", "slot": o1}], "r1", allow_outlets=True
    )
    bed = tools.brief(BEDROOM)
    tools.save_room(BEDROOM, lights(bed), "r2")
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
        tools.save_room(
            HALL, [{"id": "hall-o", "type": "outlet", "slot": o2}], "r3", allow_outlets=True
        )
    assert error.value.code == ErrorCode.LOCK_CONFLICT
    # F046: ổ cắm kỹ sư khóa được giữ dù Agent không gửi lại (trước đây: LockConflict khi thiếu)
    kept = tools.save_room(HALL, [], "r4")
    assert kept.data.version == 4
    locked = [d for d in service.payload_of(service.latest()).devices if d.proposed_id == "hall-o"]
    assert len(locked) == 1 and locked[0].meta.locked_fields == ["position_m"]
    assert all(e["type"] != "outlet" for e in tools.brief(HALL).existing)


def test_agent_appliance_on_wall_gets_terminal_point(tools):
    saved = tools.save_room(
        HALL,
        [{"id": "ac", "type": "appliance", "wall": "W2@1.50", "tc": "ĐIỂM-006"}],
        "r1",
        auto_outlets=False,
        allow_outlets=True,
    ).data
    assert saved.terminal_points == 1 and saved.room_devices == 1
    assert not [i for i in saved.issues if i["code"] == ErrorCode.TERMINAL_POINT_MISSING]


def test_lights_carry_lighting_result(tools):
    """F041: đèn mang đèn catalog, công suất, lớp đầu cuối/lớp tải và quy tắc của tính toán chiếu sáng."""
    brief = tools.brief(HALL)
    items = [*lights(brief), {"id": "free", "type": "light", "host": "h", "pos": [0, 0, 3]}]
    items[-1]["host"] = tools.service.ceiling_hosts(HALL)[0]
    tools.save_room(HALL, items, "r1")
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
    tools.save_room(HALL, lights(brief)[:1], "r1", auto_outlets=False, allow_outlets=True)
    light = service.payload_of(service.latest()).devices[0]
    assert light.p_w == 9.0  # công suất vẫn lấy từ catalog
    assert light.terminal_class_id is None and light.load_class_id is None


def test_devices_get_names_from_agent_and_playbook(tools):
    """F042: tên Agent ghi + số thứ tự trong phòng; đèn theo catalog; điểm chờ theo thiết bị cấp."""
    brief = tools.brief(HALL)
    o1, o2 = [s for s in tools.slots(HALL) if s.startswith("O")][:2]
    items = [
        *lights(brief),
        {"type": "outlet", "slot": o1, "req": "REQ-1"},
        {"type": "outlet", "slot": o2, "req": "REQ-1"},
        {"id": "ac", "type": "appliance", "name": "Điều hòa", "wall": "W2@1.50", "tc": "ĐIỂM-006"},
        {"type": "switch", "slot": "S1"},
    ]
    tools.save_room(HALL, items, "r1", auto_outlets=False, allow_outlets=True)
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
    tools.save_room(HALL, items, "r2", auto_outlets=False, allow_outlets=True)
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
        tools.save_room(HALL, [{"type": "outlet", "slot": "O99"}], "r1", allow_outlets=True)
    with pytest.raises(ValueError, match="W9"):
        tools.save_room(HALL, [{"type": "outlet", "wall": "W9@1"}], "r1", allow_outlets=True)


def test_outlet_slots_carry_tags_and_all_are_placeable(tools):
    """F044: mọi slot O* đều hợp lệ khi lưu; ứng viên có tag (dev view; F046 không đưa cho LLM)."""
    outlets = [s for s in tools.slots(HALL) if s.startswith("O")]
    kept = tools.outlet_candidates(HALL).kept
    assert outlets and {c.label for c in kept if c.tags} <= set(outlets)
    assert any("trong" in t or "ngoai" in t for c in kept for t in c.tags)
    saved = tools.save_room(
        HALL,
        [{"type": "outlet", "slot": s} for s in outlets],
        "r-all",
        auto_outlets=False,
        allow_outlets=True,
    ).data
    assert saved.room_devices == len(outlets)
    assert not [i for i in saved.issues if i["sev"] == "error"], saved.issues
    rejected = tools.outlet_candidates(HALL).rejected
    assert all(r.reason for r in rejected)


def test_auto_outlets_from_engine_are_saved_valid_and_skippable(tools):
    """F045: ổ engine tự đặt (A*) được lưu kèm phòng, có thể bỏ bằng skip_outlets (nội bộ)."""
    brief = tools.brief(HALL)
    plan = tools.outlet_plan(HALL)
    assert plan.outlets, plan.notes
    labels = sorted(o.label for o in plan.outlets)
    saved = tools.save_room(HALL, lights(brief), "r1").data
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
    again = tools.save_room(HALL, lights(brief), "r2").data
    assert again.room_devices == saved.room_devices
    skipped = tools.save_room(HALL, lights(brief), "r3", skip_outlets=labels[:1]).data
    assert skipped.room_devices == saved.room_devices - 1
    kept = {d.proposed_id for d in service.payload_of(service.latest()).devices}
    assert f"{HALL}:{labels[0]}" not in kept


def test_room_without_walls_says_so(tools):
    geometry = tools.service.geometry(HALL)
    tools.service._geometry[HALL] = geometry.model_copy(update={"walls": []})
    brief = tools.brief(HALL)
    assert not [s for s in brief.slots if s[0] in "SO"]
    assert any(str(ErrorCode.GEOMETRY_MISSING) in n for n in brief.notes)


# --- F046: Agent không đặt ổ cắm; engine seed + kỹ sư thêm trên mặt bằng -------------------------


def _devices(service):
    return {d.proposed_id: d for d in service.payload_of(service.latest()).devices}


def test_agent_tools_reject_outlets_and_hide_outlet_requirements(tools):
    brief = tools.brief(HALL)
    with pytest.raises(ValueError, match="Ổ cắm do engine"):
        tools.placement_upsert_room(HALL, [{"type": "outlet", "wall": "W1@1.00"}], "r1")
    saved = tools.placement_upsert_room(HALL, lights(brief), "r2").data
    # REQ-1 (ổ cắm) chưa đủ thiết bị → REQUIREMENT_UNPLACED không đưa cho Agent
    assert not [i for i in saved.issues if i["code"] == ErrorCode.REQUIREMENT_UNPLACED]
    outlet = next(d for d in _devices(tools.service).values() if d.device_type == "outlet")
    service = tools.service
    move = {"op": "set", "entity_type": "device", "entity_id": outlet.device_id}
    with pytest.raises(ValueError, match="Agent không"):
        service.modify(
            1,
            [{**move, "path": "position_m", "value": {"x": 0, "y": 0, "z": 0.4}, "reason": "x"}],
            "agent",
        )
    assert tools.outlet_requirement_ids() == {"REQ-1"}


def test_seed_outlets_places_engine_outlets_and_drops_agent_ones(tools):
    service = tools.service
    o1 = next(s for s in tools.slots(HALL) if s.startswith("O"))
    tools.save_room(
        HALL, [{"type": "outlet", "slot": o1}], "old", auto_outlets=False, allow_outlets=True
    )
    version, notes = tools.seed_outlets("seed-1")
    assert version == 2 and notes == []
    devices = _devices(service)
    assert f"{HALL}:{o1}" not in devices  # ổ Agent đặt theo slot O* (draft cũ) bị bỏ
    expected = {f"{HALL}:{o.label}" for o in tools.outlet_plan(HALL).outlets}
    expected |= {f"{BEDROOM}:{o.label}" for o in tools.outlet_plan(BEDROOM).outlets}
    outlets = {k for k, d in devices.items() if d.device_type == "outlet"}
    assert expected <= outlets and all(devices[k].meta.origin == "rule" for k in expected)
    # chạy lại: cùng tập ổ, không nhân đôi (idempotent theo nội dung)
    tools.seed_outlets("seed-2")
    assert {k for k, d in _devices(service).items() if d.device_type == "outlet"} == outlets


def test_engineer_adds_outlet_by_clicking_plan_and_it_survives_agent_and_seed(tools):
    service = tools.service
    tools.seed_outlets("seed")
    geometry = service.geometry(HALL)
    spot = tools.outlet_candidates(HALL).kept[-1]  # vị trí hợp lệ sát tường
    click = {"x": spot.x_m + 0.05, "y": spot.y_m + 0.05}  # bấm lệch khỏi tường một chút
    ops = tools.engineer_operations(
        [
            {
                "op": "add",
                "entity_type": "device",
                "value": {"device_type": "outlet", "space_id": HALL, "point": click},
                "reason": "Ổ TV",
            }
        ]
    )
    proposal = ops[0]["value"]
    assert proposal["proposed_id"] == f"{HALL}:K1" and proposal["device_type"] == "outlet"
    out = service.modify(1, ops, "engineer")
    assert not [
        i
        for i in out.validation.issues
        if i.entity_id == device_id_for(service.project_id, f"{HALL}:K1") and i.severity == "error"
    ]
    added = _devices(service)[f"{HALL}:K1"]
    assert added.meta.origin == "engineer" and added.meta.locked_fields == ["position_m"]
    assert added.host_id in {w.wall_id for w in geometry.walls}
    assert added.mounting_height_m == pytest.approx(0.4)  # cao độ ổ bổ sung của phòng (playbook)
    # bắt vào mặt tường gần nhất (điểm ứng viên nằm trên mặt tường)
    assert math.dist((added.position_m.x, added.position_m.y), (spot.x_m, spot.y_m)) < 0.08
    # Agent lưu lại phòng (không gửi ổ) và seed lại: ổ kỹ sư vẫn còn, vị trí không đổi
    tools.placement_upsert_room(HALL, lights(tools.brief(HALL)), "agent")
    tools.seed_outlets("seed-again")
    assert _devices(service)[f"{HALL}:K1"].position_m == added.position_m
    # thêm ổ thứ hai → K2
    more = tools.engineer_operations([{**ops[0], "value": {"space_id": HALL, "point": click}}])
    assert more[0]["value"]["proposed_id"] == f"{HALL}:K2"


def test_engineer_drag_outlet_snaps_to_wall_and_updates_host(tools):
    service = tools.service
    tools.seed_outlets("seed")
    outlet = next(d for d in _devices(service).values() if d.device_type == "outlet")
    spot = tools.outlet_candidates(outlet.space_id).kept[0]
    inside = {"x": spot.x_m + 0.05, "y": spot.y_m + 0.05, "z": outlet.position_m.z}
    op = {
        "op": "set",
        "entity_type": "device",
        "entity_id": outlet.device_id,
        "path": "position_m",
        "value": inside,
        "reason": "x",
    }
    ops = tools.engineer_operations([op])
    snapped = ops[0]["value"]
    assert math.dist((snapped["x"], snapped["y"]), (spot.x_m, spot.y_m)) < 0.08
    assert snapped["z"] == pytest.approx(inside["z"])
    hosts = [o for o in ops if o.get("path") == "host_id"]
    service.modify(service.latest()["version"], ops, "engineer")
    moved = _devices(service)[outlet.proposed_id]
    assert moved.position_m.x == pytest.approx(snapped["x"])
    if hosts:
        assert moved.host_id == hosts[0]["value"]


def test_engineer_click_in_room_without_walls_is_rejected(tools):
    geometry = tools.service.geometry(HALL)
    tools.service._geometry[HALL] = geometry.model_copy(update={"walls": []})
    op = {
        "op": "add",
        "entity_type": "device",
        "value": {"space_id": HALL, "point": {"x": 0, "y": 0}},
        "reason": "x",
    }
    with pytest.raises(ValueError, match="GEOMETRY_MISSING"):
        tools.engineer_operations([op])


def test_room_index_does_not_count_outlet_requirements(tools):
    from agent.context_builder import room_index

    rows = {r[0]: r for r in room_index(tools.service, tools.lighting)}
    skipped = {
        r[0]: r for r in room_index(tools.service, tools.lighting, tools.outlet_requirement_ids())
    }
    assert rows[HALL][5] == 1 and skipped[HALL][5] == 0
