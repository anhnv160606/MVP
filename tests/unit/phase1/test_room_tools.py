"""Đèn, ổ cắm chung của từng phòng và thao tác kỹ sư trên mặt bằng, IFC mẫu (fake Supabase)."""

from __future__ import annotations

import math

import pytest

from contracts.questionnaire import LoadRequirement
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tools.phase1.placement_drafts import device_id_for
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


def _devices(service):
    return {d.proposed_id: d for d in service.payload_of(service.latest()).devices}


def test_lights_carry_lighting_result(tools):
    """F041, M14: đèn mang đèn catalog, công suất, lớp đầu cuối/lớp tải và quy tắc của tính toán."""
    tools.seed_devices("r1")
    result = tools.lighting.room(HALL)
    placed = [
        d
        for d in _devices(tools.service).values()
        if d.device_type == "light" and d.space_id == HALL
    ]
    assert len(placed) == result.luminaire_count == len(result.points) > 0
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
    _version, notes = RoomTools(service).seed_devices("r1")
    assert any("PLAYBOOK_MISSING_DATA" in n and "ma_lop_dau_cuoi" in n for n in notes)
    watts = {x.luminaire_id: x.power_w for x in service.snapshot.luminaires}
    lights = [d for d in _devices(service).values() if d.device_type == "light"]
    assert lights
    for light in lights:
        # công suất vẫn lấy từ catalog
        assert light.p_w == watts[light.properties["luminaire"]["id"]]
        assert light.terminal_class_id is None and light.load_class_id is None


def test_names_from_playbook_and_engineer_rename_survives(tools):
    """F042: số thứ tự trong phòng; kỹ sư đổi tên → chạy lại engine không đổi tên đó."""
    tools.seed_devices("r1")
    service = tools.service
    devices = _devices(service)
    assert all(d.name for d in devices.values())
    outlet = next(d for d in devices.values() if d.device_type == "outlet")
    op = {"op": "set", "entity_type": "device", "entity_id": outlet.device_id, "path": "name"}
    service.modify(1, [{**op, "value": "Ổ cắm TV", "reason": "x"}], "engineer")
    tools.seed_devices("r2")
    assert _devices(service)[outlet.proposed_id].name == "Ổ cắm TV"


def test_auto_outlets_are_valid_and_rerun_does_not_duplicate(tools):
    """F045: ổ engine đặt (A*) hợp lệ, mang quy tắc phòng và lớp đầu cuối."""
    tools.seed_devices("r1")
    service = tools.service
    labels = sorted(o.label for o in tools.outlet_plan(HALL).outlets)
    first = _devices(service)
    assert labels and service.latest()["validation"]["valid"]
    for label in labels:
        device = first[f"{HALL}:{label}"]
        info = device.properties["outlet"]
        assert device.device_type == "outlet" and info["room_rule"] in device.rule_ids
        assert device.terminal_class_id == "ĐIỂM-003" and device.meta.origin == "rule"
    tools.seed_devices("r2")
    assert {k: d.position_m for k, d in _devices(service).items()} == {
        k: d.position_m for k, d in first.items()
    }


def test_room_without_walls_does_not_stop_other_rooms(tools):
    geometry = tools.service.geometry(HALL)
    tools.service._geometry[HALL] = geometry.model_copy(update={"walls": []})
    _version, _notes = tools.seed_devices("r1")
    kinds = {(d.space_id, d.device_type) for d in _devices(tools.service).values()}
    assert (HALL, "outlet") not in kinds and (BEDROOM, "outlet") in kinds


def test_agent_moves_outlet_and_rerun_keeps_it(tools):
    tools.seed_devices("r1")
    outlet = next(d for d in _devices(tools.service).values() if d.device_type == "outlet")
    name = {"op": "set", "entity_type": "device", "entity_id": outlet.device_id, "path": "name"}
    tools.service.modify(1, [{**name, "value": "Ổ của AI", "reason": "x"}], "agent")
    tools.seed_devices("r2")
    kept = _devices(tools.service)[outlet.proposed_id]
    assert kept.name == "Ổ của AI" and kept.meta.agent_locked_fields == ["name"]


def test_rerun_drops_devices_agent_placed_in_old_drafts(tools):
    service = tools.service
    spot = tools.outlet_candidates(HALL).kept[0]
    proposal = tools.engineer_outlet(HALL, spot.x_m, spot.y_m, f"{HALL}:O1")
    service.placement_save_draft([proposal.model_dump(mode="json")], "old")  # draft F046 cũ
    tools.seed_devices("r1")
    assert f"{HALL}:O1" not in _devices(service)


def test_engineer_adds_outlet_by_clicking_plan_and_it_survives_rerun(tools):
    service = tools.service
    tools.seed_devices("seed")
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
    # chạy lại engine: ổ kỹ sư vẫn còn, vị trí không đổi
    tools.seed_devices("seed-again")
    assert _devices(service)[f"{HALL}:K1"].position_m == added.position_m
    # thêm ổ thứ hai → K2
    more = tools.engineer_operations([{**ops[0], "value": {"space_id": HALL, "point": click}}])
    assert more[0]["value"]["proposed_id"] == f"{HALL}:K2"


def test_engineer_drag_outlet_snaps_to_wall_and_updates_host(tools):
    service = tools.service
    tools.seed_devices("seed")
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
