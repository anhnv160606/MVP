"""M20 — chia mạch trong từng tầng (engines/circuits/split.py)."""

from __future__ import annotations

from contracts.common import ErrorCode
from contracts.playbook import RcdRule
from engines.circuits.split import classify_devices, order_rooms, shared_drafts, split_shared
from tests.unit.engines.panel_context import T1, T2, context, device, rule


def lights(counts, p_w=10.0, limit=12):
    """Mỗi phòng một danh sách đèn; phòng i ở x = 5·i."""
    r = rule("Chiếu sáng", 1.0).model_copy(update={"max_points": limit})
    rooms, n = [], 1
    for i, count in enumerate(counts):
        room = []
        for k in range(count):
            d = device(n, T1, 5.0 * i + 0.1 * k, 0.0, group="Chiếu sáng", p_w=p_w)
            room.append([d.model_copy(update={"space_id": f"{i:022d}"})])
            n += 1
        rooms.append(room)
    return r, rooms


def sizes(result):
    return [len(c) for c in result]


def test_fewest_circuits_then_most_even_load():
    assert sizes(split_shared(*lights([4, 4, 4, 1]))) == [8, 5]  # không phải 12 + 1
    assert sizes(split_shared(*lights([4, 4, 4]))) == [12]
    assert sizes(split_shared(*lights([5, 5, 5, 5, 4]))) in ([10, 10, 4], [10, 5, 9], [5, 10, 9])


def test_rooms_stay_whole_unless_one_room_exceeds_the_limit():
    rule_, rooms = lights([14, 3])
    result = split_shared(rule_, rooms)
    assert sum(sizes(result)) == 17 and len(result) == 2 and max(sizes(result)) <= 12
    small_room = {u[0].device_id for u in rooms[1]}
    assert any(small_room <= {d.device_id for d in c} for c in result)


def test_unknown_power_balances_by_points_and_power_limit_is_respected():
    rule_, rooms = lights([4, 4, 4, 1], p_w=None)
    assert sizes(split_shared(rule_, rooms)) == [8, 5]
    rule_, rooms = lights([2, 2, 2], p_w=600.0)  # giới hạn 2000 W → mỗi mạch tối đa 3 đèn
    assert all(sum(d.p_w for d in c) <= 2000 for c in split_shared(rule_, rooms))


def test_order_rooms_walks_to_the_nearest_unvisited_room():
    _, rooms = lights([1, 1, 1])
    units = [u for room in rooms for u in room]
    assert [r[0][0].space_id[-1] for r in order_rooms(units, (6.0, 0.0))] == ["1", "0", "2"]
    # Hai phòng cách đều: theo id, không phụ thuộc thứ tự đầu vào.
    tie = [rooms[0][0], rooms[2][0]]
    assert order_rooms(tie, (5.0, 0.0)) == order_rooms(tie[::-1], (5.0, 0.0))
    assert order_rooms(tie, (5.0, 0.0))[0][0][0].space_id == f"{0:022d}"


WC_RULE = RcdRule(
    rule_id="RCD-WC",
    circuit_group=None,
    space_type="wc",
    requirement="bat_buoc",
    idn_ma=10,
    rcd_type="A",
    implementation="per_circuit_rcbo",
    priority=20,
    verification_status="Cần xác minh",
)


def test_wc_gets_its_own_circuits_and_storeys_never_mix():
    devices = [
        device(1, T1, 0.0, 0.0, p_w=100.0),
        device(2, T1, 1.0, 0.0, p_w=100.0).model_copy(update={"space_type": "wc"}),
        device(3, T2, 0.0, 0.0, p_w=100.0),
    ]
    ctx = context(devices=devices).model_copy(update={"rcd_rules": [WC_RULE]})
    found = classify_devices(ctx, devices)
    drafts, _ = shared_drafts(ctx, found.shared, {T1: (0.0, 0.0), T2: (0.0, 0.0)})
    assert sorted([d.device_id for d in c.devices] for c in drafts) == [
        ["dev-001"],
        ["dev-002"],
        ["dev-003"],
    ]
    assert next(c for c in drafts if c.devices[0].device_id == "dev-002").room_label == "wc"


def test_dedicated_followers_and_unassigned():
    devices = [
        device(1, T1, 0.0, 0.0, group="Điều hòa"),
        device(2, T2, 0.0, 0.0, group="Điều hòa").model_copy(
            update={"circuit_with_device_id": "dev-001"}
        ),
        device(3, T1, 0.0, 0.0).model_copy(update={"dedicated_circuit": True}),
        device(4, T1, 0.0, 0.0).model_copy(update={"circuit_group": None}),
        device(5, T1, 0.0, 0.0).model_copy(update={"phases_required": 3}),
        device(6, T1, 0.0, 0.0, group="Lạ"),
    ]
    rules = [rule("Ổ cắm", 1.0), rule("Điều hòa", 1.0).model_copy(update={"dedicated": True})]
    found = classify_devices(context(devices=devices, rules=rules), devices)
    assert [[d.device_id for d in c.devices] for c in found.dedicated] == [
        ["dev-001", "dev-002"],  # dàn nóng tầng trên đi theo mạch dàn lạnh
        ["dev-003"],
    ]
    assert found.dedicated[0].storey_id == T1 and found.shared == {}
    assert found.unassigned == ["dev-004", "dev-005", "dev-006"]
    assert {n.code for n in found.notes} == {
        ErrorCode.PLAYBOOK_MISSING_DATA,
        ErrorCode.DEVICE_UNASSIGNED,
    }
