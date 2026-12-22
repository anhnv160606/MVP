"""F047 — form thêm/sửa/xóa thiết bị cho kỹ sư trên IFC mẫu (``tools/phase1/device_form.py``)."""

from __future__ import annotations

import math

import pytest

from contracts.common import ErrorCode, Severity
from tests.unit.phase1.test_placement_validate import HALL, make_service, reader  # noqa: F401
from tests.unit.phase1.test_room_tools import requirement
from tools.phase1.device_form import DeviceForms
from tools.phase1.placement_drafts import device_id_for
from tools.phase1.room_tools import RoomTools


@pytest.fixture
def forms(reader):  # noqa: F811
    rooms = RoomTools(make_service(reader, requirements=[requirement()]))
    rooms.seed_devices("seed")
    return DeviceForms(rooms)


def devices(forms):
    service = forms.service
    return {d.proposed_id: d for d in service.payload_of(service.latest()).devices}


def apply(forms, *ops):
    service = forms.service
    expanded = forms.operations([{"entity_type": "device", "reason": "x", **op} for op in ops])
    return service.modify(service.latest()["version"], expanded, "engineer")


def edit(forms, device, **values):
    return apply(
        forms, {"op": "set", "entity_id": device.device_id, "path": "form", "value": values}
    )


def first(forms, kind):
    return next(d for d in devices(forms).values() if d.device_type == kind and d.space_id == HALL)


def test_height_edit_keeps_plan_position_and_only_warns(forms):
    outlet = first(forms, "outlet")
    out = edit(forms, outlet, mounting_height_m=1.1)
    after = devices(forms)[outlet.proposed_id]
    assert after.mounting_height_m == pytest.approx(1.1)
    assert (after.position_m.x, after.position_m.y) == (outlet.position_m.x, outlet.position_m.y)
    assert after.host_id == outlet.host_id
    assert after.meta.locked_fields == ["position_m"] and after.meta.origin == "engineer"
    issue = next(i for i in out.validation.issues if i.data.get("check") == "mounting_height")
    assert issue.severity == Severity.WARNING and issue.entity_id == outlet.device_id
    assert not [
        i
        for i in out.validation.issues
        if i.entity_id == outlet.device_id and i.severity == "error"
    ]


def test_typed_position_snaps_to_wall(forms):
    outlet = first(forms, "outlet")
    spot = forms.rooms.outlet_candidates(HALL).kept[0]
    edit(forms, outlet, x_m=spot.x_m + 0.05, y_m=spot.y_m + 0.05)
    after = devices(forms)[outlet.proposed_id]
    assert math.dist((after.position_m.x, after.position_m.y), (spot.x_m, spot.y_m)) < 0.08
    assert after.mounting_height_m == pytest.approx(outlet.mounting_height_m)


def test_electrical_fields_lock_only_what_changed(forms):
    outlet = first(forms, "outlet")
    current = forms.form(outlet.device_id, {}).values
    edit(
        forms,
        outlet,
        p_w=1500,
        power_factor=current["power_factor"],  # không đổi → không khóa
        dedicated_circuit=True,
        waterproof=True,
        note="Máy lọc nước",
        name="Ổ máy lọc nước",
    )
    after = devices(forms)[outlet.proposed_id]
    assert (after.p_w, after.dedicated_circuit, after.name) == (1500, True, "Ổ máy lọc nước")
    assert after.properties["outlet"]["waterproof"] is True
    assert after.properties["note"] == "Máy lọc nước"
    assert after.meta.locked_fields == [
        "dedicated_circuit",
        "name",
        "p_w",
        "properties.note",
        "properties.outlet.waterproof",
    ]
    # Chạy lại engine: giá trị kỹ sư nhập còn nguyên, không LOCK_CONFLICT
    forms.rooms.seed_devices("again")
    again = devices(forms)[outlet.proposed_id]
    assert (again.p_w, again.dedicated_circuit, again.name) == (1500, True, "Ổ máy lọc nước")
    assert again.properties["note"] == "Máy lọc nước"


def test_add_form_prefills_from_playbook_and_adds_any_type(forms):
    spot = forms.rooms.outlet_candidates(HALL).kept[-1]
    point = {"space_id": HALL, "x_m": spot.x_m, "y_m": spot.y_m}
    blank = forms.form(None, {"device_type": "appliance", "terminal_class_id": "ĐIỂM-006", **point})
    keys = {f.key for f in blank.fields}
    assert {"name", "space_id", "x_m", "y_m", "mounting_height_m", "host_id", "yaw_deg"} <= keys
    assert {"terminal_class_id", "load_class_id", "requirement_id", "p_w", "power_factor"} <= keys
    assert {"phases_required", "dedicated_circuit", "note"} <= keys
    assert blank.values["mounting_height_m"] == pytest.approx(2.2)  # quy tắc CDL-AC
    assert blank.values["load_class_id"]
    apply(
        forms,
        {
            "op": "add",
            "value": {
                "device_type": "appliance",
                "terminal_class_id": "ĐIỂM-006",
                **point,
                "name": "Điều hòa sảnh",
                "p_w": 1200,
            },
        },
    )
    added = devices(forms)[f"{HALL}:K1"]
    assert (added.name, added.p_w, added.device_type) == ("Điều hòa sảnh", 1200, "appliance")
    assert added.mounting_height_m == pytest.approx(2.2)
    assert {"name", "p_w", "position_m"} == set(added.meta.locked_fields)
    assert f"tp-{added.device_id}" in devices(forms)  # điểm chờ sinh tự động
    # chạy lại engine → thiết bị kỹ sư thêm vẫn còn
    forms.rooms.seed_devices("again")
    assert devices(forms)[f"{HALL}:K1"].p_w == 1200


def test_add_light_and_switch_with_controls(forms):
    light = first(forms, "light")
    form = forms.form(
        None,
        {
            "device_type": "light",
            "space_id": HALL,
            "x_m": light.position_m.x,
            "y_m": light.position_m.y + 0.3,
        },
    )
    assert "luminaire_id" in {f.key for f in form.fields}
    host = next(f for f in form.fields if f.key == "host_id")
    assert form.values["host_id"] in [o.value for o in host.options]
    spot = forms.rooms.outlet_candidates(HALL).kept[0]
    out = apply(
        forms,
        {
            "op": "add",
            "value": {
                "device_type": "switch",
                "space_id": HALL,
                "x_m": spot.x_m,
                "y_m": spot.y_m,
                "controls_device_ids": [light.device_id],
            },
        },
    )
    switch = devices(forms)[f"{HALL}:K1"]
    assert switch.controls_device_ids == [light.device_id] and switch.p_w is None
    assert out.validation.valid or not [
        i
        for i in out.validation.issues
        if i.entity_id == switch.device_id and i.severity == "error"
    ]
    # xóa đèn → công tắc không còn tham chiếu treo
    apply(forms, {"op": "remove", "entity_id": light.device_id})
    assert devices(forms)[f"{HALL}:K1"].controls_device_ids == []


def test_removed_devices_do_not_come_back(forms):
    outlet, light = first(forms, "outlet"), first(forms, "light")
    apply(
        forms,
        {"op": "remove", "entity_id": outlet.device_id},
        {"op": "remove", "entity_id": light.device_id},
    )
    forms.rooms.seed_devices("again")
    now = devices(forms)
    assert outlet.proposed_id not in now and light.proposed_id not in now
    # khôi phục → lượt chạy sau đặt lại
    apply(forms, {"op": "add", "value": {"restore": outlet.proposed_id}})
    forms.rooms.seed_devices("third")
    assert outlet.proposed_id in devices(forms)
    with pytest.raises(ValueError, match="không nằm trong mục đã xóa"):
        apply(forms, {"op": "add", "value": {"restore": outlet.proposed_id}})


def test_removed_terminal_point_warns_instead_of_blocking(forms):
    apply(
        forms,
        {
            "op": "add",
            "value": {
                "device_type": "appliance",
                "terminal_class_id": "ĐIỂM-006",
                "space_id": HALL,
                "x_m": forms.rooms.outlet_candidates(HALL).kept[0].x_m,
                "y_m": forms.rooms.outlet_candidates(HALL).kept[0].y_m,
            },
        },
    )
    key = f"tp-{device_id_for(forms.service.project_id, f'{HALL}:K1')}"
    out = apply(forms, {"op": "remove", "entity_id": devices(forms)[key].device_id})
    assert key not in devices(forms)
    issue = next(i for i in out.validation.issues if i.code == ErrorCode.TERMINAL_POINT_MISSING)
    assert issue.severity == Severity.WARNING
    apply(forms, {"op": "add", "value": {"restore": key}})
    assert key in devices(forms)


def test_bad_values_are_rejected_with_clear_messages(forms):
    outlet = first(forms, "outlet")
    for values, message in (
        ({"p_w": -1}, "không được âm"),
        ({"power_factor": 1.5}, "Hệ số công suất"),
        ({"mounting_height_m": None}, "Cao độ"),
        ({"load_class_id": "KHÔNG-CÓ"}, "không có trong playbook"),
        ({"foo": 1}, "không có trong form"),
        ({"name": " "}, "Tên thiết bị"),
        ({"x_m": "abc"}, "cần một số"),
        ({"mounting_height_m": outlet.mounting_height_m}, "trùng giá trị hiện tại"),
    ):
        with pytest.raises(ValueError, match=message):
            edit(forms, outlet, **values)
    version = forms.service.latest()["version"]
    assert version == 1  # không lần nào ghi draft


def test_form_previews_room_and_type_change(forms):
    outlet = first(forms, "outlet")
    form = forms.form(outlet.device_id, {"device_type": "switch"})
    assert form.values["device_type"] == "switch"
    assert "socket" not in {f.key for f in form.fields}
    assert "controls_device_ids" in {f.key for f in form.fields}
    assert form.draft_version == 1 and form.entity_id == outlet.device_id
    with pytest.raises(KeyError):
        forms.form("khong-co", {})


def test_terminal_classes_without_point_height_are_flagged_in_the_add_form(forms):
    """N7: lớp đầu cuối chưa có quy tắc cao độ điểm chờ → nhãn lựa chọn cảnh báo trước, không đợi
    PLAYBOOK_MISSING_DATA lúc duyệt."""
    spot = forms.rooms.outlet_candidates(HALL).kept[-1]
    point = {"space_id": HALL, "x_m": spot.x_m, "y_m": spot.y_m}
    blank = forms.form(None, {"device_type": "appliance", "terminal_class_id": "ĐIỂM-006", **point})
    field = next(f for f in blank.fields if f.key == "terminal_class_id")
    labels = {o.value: o.label for o in field.options}
    snapshot = forms.service.snapshot
    with_point = {
        r.terminal_class_id for r in snapshot.mounting_rules if r.device_type == "junction_box"
    }
    assert "thiếu cao độ điểm chờ" not in labels["ĐIỂM-006"]
    missing = [
        t.terminal_class_id
        for t in snapshot.terminal_classes
        if t.terminal_class_id not in with_point
    ]
    assert missing, "fixture cần ít nhất một lớp chưa có quy tắc điểm chờ"
    assert all("thiếu cao độ điểm chờ" in labels[m] for m in missing)
