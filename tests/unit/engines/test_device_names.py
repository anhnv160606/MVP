"""F042 — tên thiết bị tất định (``engines/devices/names.py``)."""

from __future__ import annotations

from contracts.common import EntityMeta, Point3
from contracts.placement import Orientation, PlacedDevice
from engines.devices.names import assign_names, base_name
from engines.terminals.points import TERMINAL_PROPERTY

LUM = {"DEN-9": "Đèn LED downlight 9 W"}
TC = {"ĐIỂM-001": "Điểm đèn trần", "ĐIỂM-006": "Điểm chờ điều hòa"}
LOAD = {"TẢI-002": "Ổ cắm phòng khách", "TẢI-005": "Điều hòa"}


S1, S2 = "S" * 22, "R" * 22


def dev(pid, kind, space=S1, *, load=None, tc=None, props=None, locked=(), name=None):
    return PlacedDevice(
        device_id=f"id-{pid}",
        proposed_id=pid,
        ifc_global_id="0" * 22,
        name=name,
        device_type=kind,
        ifc_class="IfcOutlet",
        space_id=space,
        storey_id="T" * 22,
        host_id="W" * 22,
        position_m=Point3(x=0, y=0, z=0),
        orientation=Orientation(),
        mounting_height_m=0.3,
        requirement_id=None,
        load_class_id=load,
        terminal_class_id=tc,
        p_w=None,
        power_factor=None,
        requires_supply=kind != "switch",
        properties=props or {},
        meta=EntityMeta(
            origin="agent",
            locked_fields=list(locked),
            inputs_fingerprint="0" * 64,
            updated_in_version=1,
        ),
    )


def names(devices):
    out = assign_names(devices, luminaires=LUM, terminals=TC, loads=LOAD, equipment_names={})
    return {d.proposed_id: d.name for d in out}


def test_base_name_priority_and_fallback():
    light = dev("L1", "light", tc="ĐIỂM-001", props={"luminaire": {"id": "DEN-9"}})
    assert base_name(light, LUM, TC, LOAD) == "Đèn LED downlight 9 W"
    assert base_name(dev("L2", "light", tc="ĐIỂM-001"), LUM, TC, LOAD) == "Điểm đèn trần"
    assert base_name(dev("O1", "outlet", load="TẢI-002"), LUM, TC, LOAD) == "Ổ cắm phòng khách"
    given = dev("A1", "appliance", load="TẢI-005", props={"name_base": " Điều hòa master "})
    assert base_name(given, LUM, TC, LOAD) == "Điều hòa master"
    # playbook thiếu tên → nhãn loại, không bao giờ rỗng
    assert base_name(dev("X", "appliance", load="KHONG-CO"), LUM, TC, LOAD) == "Thiết bị điện"
    assert base_name(dev("S", "switch"), LUM, TC, LOAD) == "Công tắc"


def test_numbering_per_room_natural_order_and_single_without_number():
    got = names(
        [
            dev("S1:O10", "outlet", load="TẢI-002"),
            dev("S1:O2", "outlet", load="TẢI-002"),
            dev("S2:O1", "outlet", S2, load="TẢI-002"),
            dev("S1:S1", "switch"),
        ]
    )
    assert got == {
        "S1:O2": "Ổ cắm phòng khách 1",
        "S1:O10": "Ổ cắm phòng khách 2",
        "S2:O1": "Ổ cắm phòng khách",  # phòng khác, chỉ một → không đánh số
        "S1:S1": "Công tắc",
    }


def test_terminal_point_named_after_served_device_and_locked_name_kept():
    ac = dev("ac", "appliance", tc="ĐIỂM-006", load="TẢI-005", props={"name_base": "Điều hòa"})
    point = dev(
        "tp-id-ac",
        "junction_box",
        tc="ĐIỂM-006",
        props={TERMINAL_PROPERTY: {"serves": "id-ac", "source": "agent"}},
    )
    ifc_point = dev(
        "tp-G1", "junction_box", tc="ĐIỂM-006", props={TERMINAL_PROPERTY: {"serves": "G1"}}
    )
    kept = dev("O1", "outlet", load="TẢI-002", locked=["name"], name="Ổ cắm TV")
    out = assign_names(
        [ac, point, ifc_point, kept],
        luminaires=LUM,
        terminals=TC,
        loads=LOAD,
        equipment_names={"G1": "Bình nóng lạnh 30L"},
    )
    got = {d.proposed_id: d.name for d in out}
    assert got == {
        "ac": "Điều hòa",
        "tp-id-ac": "Điểm chờ – Điều hòa",
        "tp-G1": "Điểm chờ – Bình nóng lạnh 30L",
        "O1": "Ổ cắm TV",
    }
    assert (
        assign_names(
            out,
            luminaires=LUM,
            terminals=TC,
            loads=LOAD,
            equipment_names={"G1": "Bình nóng lạnh 30L"},
        )
        == out
    )  # tất định, chạy lại không đổi
