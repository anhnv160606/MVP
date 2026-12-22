"""M12–M15 — bốn engine trong một lượt chạy trên IFC mẫu (``tools/phase1/engine_run.py``, §10.14)."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode, Point3
from contracts.placement import Equipment, FurnitureItem
from database.playbook_store import build_snapshot
from engines.terminals.points import serves_of
from tests.support.playbook_fixture import one_run_tables
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tests.unit.phase1.test_room_tools import BEDROOM, requirement
from tools.phase1.device_form import DeviceForms
from tools.phase1.engine_run import AC_TYPE_QUESTION, EngineRun
from tools.phase1.placement_drafts import device_id_for
from tools.phase1.room_tools import RoomTools
from tools.phase2.panel_context import shared_circuits

LIVING = "3w0zWKm7n8SB1qbfwUzt0U"
# Nhà mẫu trần 2,2 m: hạ cao độ máy để có chỗ lắp.
LOW_M = {"DTB-DH-TUONG": 1.9, "DTB-NL-THAP": 1.7, "DTB-DN-MAT-NGOAI": 1.5}
FACADE = {("KS.2_3.vi_tri_dan_nong", None): ["treo_mat_ngoai"]}


def needs(rid, space, load, ref, *, count=1, p_w=1000.0):
    return requirement(rid, space, load).model_copy(
        update={"count": count, "p_w": p_w, "source_ref": ref}
    )


def snapshot(**drop):
    tables = one_run_tables()
    for rule in tables["quy_tac_dat_thiet_bi"]:
        rule["cao_do_m"] = LOW_M.get(rule["ma_quy_tac"], rule["cao_do_m"])
    for rule in tables["quy_tac_cong_tac_phong"]:  # nhà mẫu không có WC: dùng phòng ngủ thay
        rule["dat_ngoai_cua"] = rule["dat_ngoai_cua"] and not drop.get("inside")
    tables["tham_so_thiet_ke"] = [
        r for r in tables["tham_so_thiet_ke"] if r["ma_tham_so"] not in drop.get("parameters", ())
    ]
    return build_snapshot(tables)


def build(reader, requirements=(), answers=None, unallocated=(), **drop):  # noqa: F811
    return RoomTools(
        make_service(
            reader,
            snapshot=snapshot(**drop),
            requirements=requirements,
            answers=answers or {},
            unallocated=unallocated,
        )
    )


def devices(tools):
    payload = tools.service.payload_of(tools.service.latest())
    return {d.proposed_id: d for d in payload.devices}


def engineer(tools, *operations):
    ops = [{"entity_type": "device", "reason": "test", **op} for op in operations]
    version = tools.service.latest()["version"]
    return tools.service.modify(version, DeviceForms(tools).operations(ops), "engineer")


def errors(tools):
    return [i for i in tools.service.latest()["validation"]["issues"] if i["severity"] == "error"]


def furniture(gid, name, space_id, x, y, size=0.5, storey=None):
    corners = ((x, y), (x + size, y), (x + size, y + size), (x, y + size))
    return FurnitureItem(
        element_id=gid * 22,
        ifc_class="IfcFurniture",
        name=name,
        storey_id=storey,
        space_id=space_id,
        outline=[Point3(x=a, y=b, z=0) for a, b in corners],
    )


@pytest.fixture
def ac_tools(reader):  # noqa: F811
    return build(reader, [needs("R-AC", BEDROOM, "TẢI-006", None, p_w=1000.0)], FACADE)


def test_one_version_holds_all_four_engines(reader):  # noqa: F811
    tools = build(reader)
    version, _notes = tools.seed_devices("r1")
    assert version == 1
    placed = devices(tools)
    for space_id in (HALL, BEDROOM, LIVING):
        kinds = {d.device_type for d in placed.values() if d.space_id == space_id}
        assert {"light", "outlet", "switch"} <= kinds
    assert errors(tools) == []
    lights = {d.device_id for d in placed.values() if d.device_type == "light"}
    controlled = [
        i for d in placed.values() if d.device_type == "switch" for i in d.controls_device_ids
    ]
    assert sorted(controlled) == sorted(lights)  # mọi đèn có đúng một công tắc
    first = tools.service.payload_of(tools.service.latest())
    tools.seed_devices("r2")
    again = tools.service.payload_of(tools.service.latest())
    assert {d.device_id: d.position_m for d in again.devices} == {
        d.device_id: d.position_m for d in first.devices
    }


def test_running_twice_gives_the_same_devices(ac_tools):
    def snapshot():
        return {i: d.model_dump(exclude={"meta"}) for i, d in devices(ac_tools).items()}

    ac_tools.seed_devices("r1")
    first = snapshot()
    RoomTools(ac_tools.service).seed_devices("r2")
    assert snapshot() == first


def test_large_room_has_one_gang_per_light_group(reader):  # noqa: F811
    tools = build(reader)
    tools.seed_devices("r1")
    switch = devices(tools)[f"{LIVING}:CT1"]
    groups = tools.lighting.room(LIVING).groups
    gangs = switch.properties["switch"]["gangs"]
    assert len(groups) > 1 and [len(g["controls"]) for g in gangs] == [len(g) for g in groups]
    assert switch.properties["switch"]["kind"] == "thuong"


def test_air_conditioner_gets_linked_outdoor_unit_and_split_power(ac_tools):
    ac_tools.seed_devices("r1")
    placed = devices(ac_tools)
    indoor, outdoor = placed[f"{BEDROOM}:DH1"], placed[f"DN:{BEDROOM}:DH1"]
    assert indoor.linked_device_ids == [outdoor.device_id]
    assert outdoor.linked_device_ids == [indoor.device_id]
    assert outdoor.properties["appliance"]["outside"] is True
    points = {serves_of(d): d for d in placed.values() if serves_of(d)}
    inner, outer = points[indoor.device_id], points[outdoor.device_id]
    assert (inner.p_w, outer.p_w) == (50.0, 950.0)  # 5% / 95% của 1000 W
    assert inner.linked_device_ids == [outdoor.device_id]
    assert outer.linked_device_ids == [indoor.device_id]
    # Phase 2: điểm chờ dàn nóng theo mạch của điểm chờ dàn lạnh
    assert shared_circuits(list(placed.values())) == {outer.device_id: inner.device_id}
    assert errors(ac_tools) == []


def test_indoor_unit_keeps_full_power_when_outdoor_is_not_placed(reader):  # noqa: F811
    # nhà mẫu không có ban công
    balcony = {("KS.2_3.vi_tri_dan_nong", None): ["ban_cong"]}
    tools = build(reader, [needs("R-AC", BEDROOM, "TẢI-006", None)], balcony)
    _version, notes = tools.seed_devices("r1")
    placed = devices(tools)
    assert not [k for k in placed if k.startswith("DN:")]
    assert any("dàn nóng" in n for n in notes)
    (point,) = [d for d in placed.values() if serves_of(d)]
    assert point.p_w == 1000.0


def test_multi_split_shares_one_outdoor_unit(reader):  # noqa: F811
    tools = build(
        reader,
        [
            needs("R1", BEDROOM, "TẢI-006", None, p_w=1000.0),
            needs("R2", LIVING, "TẢI-006", None, p_w=2000.0),
        ],
        {**FACADE, (AC_TYPE_QUESTION, None): ["multi"]},
    )
    tools.seed_devices("r1")
    placed = devices(tools)
    outdoor = placed["DN:nha"]
    assert sorted(outdoor.linked_device_ids) == sorted(
        placed[f"{s}:DH1"].device_id for s in (BEDROOM, LIVING)
    )
    (point,) = [d for d in placed.values() if serves_of(d) == outdoor.device_id]
    assert point.p_w == pytest.approx(0.95 * 3000)
    leaders = shared_circuits(list(placed.values()))
    assert len(leaders) == 2 and set(leaders.values()) == {point.device_id}


def test_engineer_removes_outdoor_unit_and_links_are_cleaned(ac_tools):
    ac_tools.seed_devices("r1")
    outdoor = devices(ac_tools)[f"DN:{BEDROOM}:DH1"]
    engineer(ac_tools, {"op": "remove", "entity_id": outdoor.device_id})
    assert devices(ac_tools)[f"{BEDROOM}:DH1"].linked_device_ids == []
    ac_tools.seed_devices("r2")
    placed = devices(ac_tools)
    assert f"DN:{BEDROOM}:DH1" not in placed
    assert placed[f"{BEDROOM}:DH1"].linked_device_ids == []


def test_engineer_edits_link_in_form_and_other_side_follows(ac_tools):
    ac_tools.seed_devices("r1")
    placed = devices(ac_tools)
    indoor, outdoor = placed[f"{BEDROOM}:DH1"], placed[f"DN:{BEDROOM}:DH1"]
    form = DeviceForms(ac_tools).form(indoor.device_id, {})
    link = next(f for f in form.fields if f.key == "linked_device_ids")
    assert link.label == "Dàn nóng" and [o.value for o in link.options] == [outdoor.device_id]
    engineer(
        ac_tools,
        {
            "op": "set",
            "entity_id": indoor.device_id,
            "path": "form",
            "value": {"linked_device_ids": []},
        },
    )
    assert devices(ac_tools)[outdoor.proposed_id].linked_device_ids == []


def test_water_heater_has_its_own_switch_type(reader):  # noqa: F811
    tools = build(reader, [needs("R-NL", BEDROOM, "TẢI-007", None, p_w=2500.0)])
    tools.seed_devices("r1")
    placed = devices(tools)
    heater, switch = placed[f"{BEDROOM}:NL1"], placed[f"{BEDROOM}:CTNL1"]
    assert switch.controls_device_ids == [heater.device_id]
    info = switch.properties["switch"]
    assert (info["kind"], info["poles"], info["indicator"]) == ("binh_nong_lanh", 2, True)
    assert heater.device_id not in placed[f"{BEDROOM}:CT1"].controls_device_ids
    assert errors(tools) == []
    # kỹ sư đổi sang công tắc thường → bộ kiểm tra báo
    out = engineer(
        tools,
        {
            "op": "set",
            "entity_id": switch.device_id,
            "path": "form",
            "value": {"switch_type": "CT-THUONG"},
        },
    )
    assert any("công tắc riêng" in i.message for i in out.validation.issues)


def test_devices_in_ifc_and_questionnaire_are_supplied_once(reader):  # noqa: F811
    tools = build(
        reader, [needs("R-GIAT", HALL, "TẢI-010", "P.thiet_bi_khac:may_giat", count=1, p_w=500.0)]
    )
    washer = furniture("G", "Máy giặt", HALL, 3.0, 0.2)
    tools.service._supply_items = [washer]
    tools.seed_devices("r1")
    points = [d for d in devices(tools).values() if "supply" in d.properties]
    (point,) = points
    assert point.proposed_id == f"{HALL}:CD-MAY-GIAT:{'G' * 22}"
    assert point.device_type == "outlet" and point.requirement_id == "R-GIAT"
    assert point.properties["supply"]["serves"] == washer.element_id
    assert point.properties["outlet"]["waterproof"] and point.dedicated_circuit
    assert point.terminal_class_id == "ĐIỂM-010" and point.p_w == 500.0
    assert errors(tools) == []


def test_fixed_connection_is_a_wall_junction_box(reader):  # noqa: F811
    tools = build(reader, [needs("R-BEP", HALL, "TẢI-008", "P.thiet_bi_bep:bep_tu", p_w=4000.0)])
    hob = furniture("H", "Bếp từ", HALL, 3.0, 0.2)
    codes = {r for x in tools.service.snapshot.supply_rules for r in x.requirement_refs}
    ref = next(r for r in codes if r.endswith(":bep_tu"))
    tools.service.requirements[0] = tools.service.requirements[0].model_copy(
        update={"source_ref": ref}
    )
    tools.service._furniture = [hob]
    tools.service._supply_items = []
    tools.seed_devices("r1")
    point = devices(tools)[f"{HALL}:CD-BEP-TU-1"]
    assert point.device_type == "junction_box" and point.p_w == 4000.0
    assert point.mounting_height_m == pytest.approx(0.6)  # không phải cao độ hộp nối trần
    assert "outlet" not in point.properties
    assert not [i for i in errors(tools) if i["entity_id"] == point.device_id]


def test_device_outside_every_room_goes_to_the_nearest_room(reader):  # noqa: F811
    tools = build(reader)
    storey = tools.service.space(HALL).storey_id
    corner = min(tools.service.geometry(HALL).footprint, key=lambda p: (p.y, -p.x))
    near = furniture("G", "Máy giặt", None, corner.x - 0.5, corner.y - 1.0, storey=storey)
    far = furniture("X", "Máy giặt", None, corner.x, corner.y - 50, storey=storey)
    assert tools.service._located(near).space_id == HALL
    assert tools.service._located(far).space_id is None


def test_machine_outside_the_house_is_supplied_on_its_side_of_the_wall(reader):  # noqa: F811
    tools = build(reader)
    service = tools.service
    inner_x = max(p.x for p in service.geometry(HALL).footprint)  # tường ngoài phía đông, không cửa
    service._supply_items = [furniture("G", "Máy giặt", HALL, inner_x + 0.5, -0.3)]
    tools.seed_devices("r1")
    (point,) = [d for d in devices(tools).values() if "supply" in d.properties]
    assert point.position_m.x == pytest.approx(inner_x + 0.29, abs=0.03)  # dày tường 0,29 m
    assert point.properties["supply"]["outside"] and point.properties["outlet"]["waterproof"]
    assert errors(tools) == []


def test_outlet_of_device_counts_towards_room_target(reader):  # noqa: F811
    plain = build(reader)
    plain.seed_devices("r1")
    general = len(plain.outlet_plan(BEDROOM).outlets)
    tools = build(reader)
    tools.service._supply_items = [furniture("G", "Máy giặt", BEDROOM, 3.0, 1.5)]
    tools.seed_devices("r1")
    assert len(tools.outlet_plan(BEDROOM).outlets) == general - 1


def test_unplaced_and_unallocated_devices_are_reported(reader):  # noqa: F811
    tools = build(
        reader,
        [needs("R-TL", HALL, "TẢI-014", None)],
        unallocated=[needs("R-BOM", None, "TẢI-012", None)],
    )
    _version, notes = tools.seed_devices("r1")
    payload = tools.service.payload_of(tools.service.latest())
    # N4 (2026-12-23): tủ lạnh khai trong bảng hỏi mà IFC không vẽ → đặt tạm + PLACEMENT_ASSUMED
    assert "R-TL" not in dict(payload.unplaced)
    assert any("chưa chọn phòng" in n for n in notes)
    issues = tools.service.latest()["validation"]["issues"]
    assert [i for i in issues if i["code"] == ErrorCode.REQUIREMENT_UNPLACED]
    assumed = [i for i in issues if i["code"] == ErrorCode.PLACEMENT_ASSUMED]
    assert assumed and all(i["severity"] == "warning" for i in assumed)
    engineer(  # sửa tay không làm mất ghi chú của lượt chạy
        tools, {"op": "remove", "entity_id": devices(tools)[f"{HALL}:L1"].device_id}
    )
    assert tools.service.payload_of(tools.service.latest()).engine_notes == payload.engine_notes


def test_missing_switch_parameter_only_stops_the_switch_engine(reader):  # noqa: F811
    tools = build(reader, parameters=("BO_TRI_CONG_TAC_CACH_GOC_M",))
    result = EngineRun(tools).run()
    kinds = {p.device_type for p in result.proposals}
    assert "switch" not in kinds and {"light", "outlet"} <= kinds
    assert [n.code for n in result.notes if n.engine == "cong_tac"] == [
        ErrorCode.PLAYBOOK_MISSING_DATA
    ]


def test_one_bad_room_does_not_stop_the_others(reader, monkeypatch):  # noqa: F811
    tools = build(reader)
    original = tools.service.openings

    def broken(space_id):
        if space_id == HALL:
            raise ValueError("GEOMETRY_MISSING: không đọc được cửa")
        return original(space_id)

    monkeypatch.setattr(tools.service, "openings", broken)
    result = EngineRun(tools).run()
    assert {p.space_id for p in result.proposals if p.device_type == "outlet"} >= {BEDROOM, LIVING}
    assert any(n.space_id == HALL for n in result.notes)


def test_removed_light_leaves_the_gang_and_engineer_switch_replaces_engine_one(reader):  # noqa: F811
    tools = build(reader)
    tools.seed_devices("r1")
    light = devices(tools)[f"{HALL}:L1"]
    engineer(tools, {"op": "remove", "entity_id": light.device_id})
    switch = devices(tools)[f"{HALL}:CT1"]
    assert light.device_id not in switch.controls_device_ids
    assert all(light.proposed_id not in g["controls"] for g in switch.properties["switch"]["gangs"])
    left = [d.device_id for k, d in devices(tools).items() if k.startswith(f"{HALL}:L")]
    engineer(tools, {"op": "remove", "entity_id": switch.device_id})
    spot = tools.outlet_candidates(HALL).kept[0]
    value = {"device_type": "switch", "space_id": HALL, "x_m": spot.x_m, "y_m": spot.y_m}
    engineer(tools, {"op": "add", "value": {**value, "controls_device_ids": left}})
    tools.seed_devices("r2")
    placed = devices(tools)
    assert f"{HALL}:CT1" not in placed and placed[f"{HALL}:K1"].controls_device_ids == left


def test_ifc_outdoor_unit_is_linked_by_global_id(ac_tools):
    service = ac_tools.service
    point = service.geometry(BEDROOM).footprint[0]
    service._ifc_equipment = [
        Equipment(
            equipment_id="N" * 22,
            source="ifc",
            name="Dàn nóng",
            space_id=BEDROOM,
            position=point.model_copy(update={"z": point.z + 0.4}),
            terminal_class_id="ĐIỂM-027",
        )
    ]
    ac_tools.seed_devices("r1")
    placed = devices(ac_tools)
    assert not [k for k in placed if k.startswith("DN:")]
    indoor = placed[f"{BEDROOM}:DH1"]
    assert indoor.linked_device_ids == ["N" * 22]
    tp = placed[f"tp-{'N' * 22}"]
    assert tp.linked_device_ids == [indoor.device_id] and tp.p_w == 950.0
    assert tp.device_id == device_id_for(service.project_id, f"tp-{'N' * 22}")
    assert errors(ac_tools) == []


def test_engineer_added_ac_warns_until_rerun_places_its_outdoor_unit(reader):  # noqa: F811
    """V5: điều hòa kỹ sư thêm bằng tay chưa có dàn nóng → cảnh báo nhắc chạy lại; chạy lại engine
    đặt dàn nóng cho nó theo bảng hỏi (bản kỹ sư được giữ)."""
    tools = build(reader, [], FACADE)
    tools.seed_devices("r1")
    spot = tools.outlet_candidates(BEDROOM).kept[0]
    value = {"device_type": "appliance", "terminal_class_id": "ĐIỂM-006", "space_id": BEDROOM}
    engineer(tools, {"op": "add", "value": {**value, "x_m": spot.x_m, "y_m": spot.y_m}})
    indoor = devices(tools)[f"{BEDROOM}:K1"]
    issues = tools.service.latest()["validation"]["issues"]
    (warning,) = [i for i in issues if i["code"] == "OUTDOOR_UNIT_MISSING"]
    assert warning["severity"] == "warning" and warning["entity_id"] == indoor.device_id
    tools.seed_devices("r2")
    placed = devices(tools)
    outdoor = placed[f"DN:{BEDROOM}:K1"]
    assert outdoor.linked_device_ids == [indoor.device_id]
    assert placed[f"{BEDROOM}:K1"].linked_device_ids == [outdoor.device_id]
    issues = tools.service.latest()["validation"]["issues"]
    assert not [i for i in issues if i["code"] == "OUTDOOR_UNIT_MISSING"]
