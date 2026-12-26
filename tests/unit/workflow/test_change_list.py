"""M37 — danh sách thay đổi và phần cần trả lại khi hoàn tác (hàm thuần, docs/agent-flow.md §5.2)."""

from __future__ import annotations

from typing import Any

from contracts.common import Stage
from engines.reconcile.sizing import OWN_INPUT, SHARED
from workflow.change_list import StageCause, entity_names, restore_entities, stage_changes

NAMES = {"c1": "C1 – Ổ cắm", "c2": "C2 – Đèn"}


def device(key: str, x: float, name: str = "Ổ", locks: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "device_id": key,
        "proposed_id": key,
        "ifc_global_id": f"g-{key}-{x}",
        "name": name,
        "position_m": {"x": x, "y": 0.0, "z": 0.4},
        "meta": {"origin": "rule", "locked_fields": list(locks), "agent_locked_fields": []},
    }


def line(owner: str, cable: str, in_a: float) -> dict[str, Any]:
    return {
        "sizing_id": f"s-{owner}",
        "owner_id": owner,
        "cable": {"catalog_id": cable, "designation": f"Cu/PVC {cable}"},
        "protection": {
            "catalog_id": f"mcb-{in_a}",
            "kind": "mcb",
            "in_a": in_a,
            "poles": 1,
            "curve": "C",
            "idn_ma": None,
        },
        "voltage_drop": {"du_total_pct": in_a / 10},
        "meta": {"origin": "rule", "locked_fields": [], "agent_locked_fields": []},
    }


def test_direct_edit_lists_values_and_the_reason_of_the_operation():
    before = {"devices": [device("a", 1.0), device("b", 2.0)]}
    after = {"devices": [device("a", 1.5), device("b", 2.0), device("n", 3.0)]}
    changes = stage_changes(
        Stage.DEVICES, before, after, StageCause(True, {"a": "Dời ổ", "": "Thêm ổ"}), {}
    )
    assert [(c.entity_id, c.kind, c.cause, c.reason) for c in changes] == [
        ("a", "modified", "direct", "Dời ổ"),
        ("n", "added", "direct", "Dời ổ"),
    ]
    [field] = changes[0].fields
    assert (field.path, field.before["x"], field.after["x"]) == ("position_m", 1.0, 1.5)


def test_only_a_lock_change_is_still_listed():
    before, after = (
        {"devices": [device("a", 1.0)]},
        {"devices": [device("a", 1.0, locks=("name",))]},
    )
    [change] = stage_changes(Stage.DEVICES, before, after, StageCause(True, {"a": "Khóa"}), {})
    assert [(f.path, f.after) for f in change.fields] == [("locked_fields", ["name"])]


def test_recomputed_lines_carry_the_reason_and_separate_shared_containment():
    before = {"lines": [line("c1", "2.5", 16), line("c2", "1.5", 10), line("c3", "1.5", 10)]}
    after = {"lines": [line("c1", "4", 20), line("c2", "2.5", 10), line("c3", "1.5", 10)]}
    # số tính kèm đổi mà cáp, CB không đổi: không phải thay đổi để kỹ sư đọc
    after["lines"][2]["voltage_drop"] = {"du_total_pct": 9.9}
    report = {
        "entities": [
            {"entity_type": "line", "entity_id": "c1", "status": "affected", "reason": OWN_INPUT},
            {"entity_type": "line", "entity_id": "c2", "status": "affected", "reason": SHARED},
            {"entity_type": "line", "entity_id": "c3", "status": "lock_conflict", "reason": None},
        ],
        "issues": [{"entity_id": "c3", "message": "Cáp đã khóa không còn đạt sụt áp"}],
    }
    changes = stage_changes(Stage.SIZING, before, after, StageCause(False, report=report), NAMES)
    assert [(c.label, c.kind, c.cause, c.reason) for c in changes] == [
        ("Cáp, CB C1 – Ổ cắm", "modified", "dependency", OWN_INPUT),
        ("Cáp, CB C2 – Đèn", "modified", "shared_containment", SHARED),
        ("Cáp, CB c3", "kept_locked", "dependency", "Cáp đã khóa không còn đạt sụt áp"),
    ]
    assert [(f.path, f.before, f.after) for f in changes[0].fields] == [
        ("cable", "Cu/PVC 2.5", "Cu/PVC 4"),
        ("protection", "MCB 16 A 1P loại C", "MCB 20 A 1P loại C"),
    ]


def test_regrouped_containments_are_not_listed_as_added_or_removed():
    def run(key: str, kind: str) -> dict[str, Any]:
        return {"containment_id": key, "kind": kind, "meta": {}}

    before = {"routes": [], "risers": [], "containments": [run("k", "conduit"), run("old", "tray")]}
    after = {"routes": [], "risers": [], "containments": [run("k", "tray"), run("new", "tray")]}
    changes = stage_changes(Stage.ROUTING, before, after, StageCause(False), {})
    assert [(c.entity_id, c.kind) for c in changes] == [("k", "modified")]


def test_route_path_ignores_points_on_the_same_straight_line():
    def route(*xs: float) -> dict[str, Any]:
        at = [{"x": x, "y": 0.0, "z": 0.0} for x in xs]
        return {
            "route_id": "r",
            "owner_id": "c1",
            "riser_id": None,
            "stops": [],
            "via_points": [],
            "length_total_m": xs[-1],
            "segments": [{"start": a, "end": b} for a, b in zip(at, at[1:], strict=False)],
        }

    before, after = {"routes": [route(0, 1, 4)]}, {"routes": [route(0, 2, 3, 4)]}
    assert stage_changes(Stage.ROUTING, before, after, StageCause(False), NAMES) == []
    [change] = stage_changes(
        Stage.ROUTING, before, {"routes": [route(0, 2, 5)]}, StageCause(False), NAMES
    )
    assert {f.path for f in change.fields} == {"path", "length_total_m"}
    assert change.label == "Tuyến C1 – Ổ cắm"


def test_names_come_from_every_panel_section():
    payload = {
        "panels": [{"panel_id": "p", "name": "TĐT"}],
        "feeders": [{"feeder_id": "f", "name": "Nguồn → TĐT"}],
        "circuits": [{"circuit_id": "c", "name": "C1"}],
        "rcd_groups": [],
    }
    assert entity_names(payload) == {"p": "TĐT", "f": "Nguồn → TĐT", "c": "C1"}
    assert entity_names(None) == {}


# --- hoàn tác --------------------------------------------------------------------------------


def test_restore_puts_back_untouched_entities_and_keeps_later_edits():
    before = {"devices": [device("a", 1.0), device("b", 2.0), device("gone", 5.0)]}
    after = {"devices": [device("a", 1.5), device("b", 2.5), device("new", 7.0)]}
    current = {
        "devices": [
            device("a", 1.5, name="Tên mới"),  # sửa tiếp trường khác: vẫn trả được vị trí
            device("b", 2.9),  # dời tiếp: giữ
            device("new", 7.0),
        ]
    }
    result = restore_entities(Stage.DEVICES, before, after, current, {})
    chosen = result.entities["devices"]
    assert set(chosen) == {"a", "new", "gone"}
    assert chosen["a"]["position_m"]["x"] == 1.0 and chosen["a"]["name"] == "Tên mới"
    assert chosen["new"] is None  # đợt đó thêm vào → bỏ
    assert chosen["gone"]["device_id"] == "gone"  # đợt đó xóa → đặt lại
    assert result.kept == ["Ổ"]


def test_restore_keeps_an_entity_the_engineer_locked_afterwards():
    before, after = {"devices": [device("a", 1.0)]}, {"devices": [device("a", 1.5)]}
    current = {"devices": [device("a", 1.5, locks=("position_m",))]}
    result = restore_entities(Stage.DEVICES, before, after, current, {})
    assert result.entities == {} and result.kept == ["Ổ"]


def test_restore_returns_the_locks_of_the_older_version():
    before = {"devices": [device("a", 1.0)]}
    after = {"devices": [device("a", 1.5, locks=("position_m",))]}
    result = restore_entities(Stage.DEVICES, before, after, after, {})
    assert result.entities["devices"]["a"]["meta"]["locked_fields"] == []


def test_restore_ignores_computed_values_that_moved_on():
    """Ib của mạch đổi do đợt sau không cản việc trả lại tên mạch."""

    def circuit(name: str, ib: float) -> dict[str, Any]:
        return {
            "circuit_id": "c",
            "name": name,
            "ib_a": ib,
            "device_ids": ["d"],
            "meta": {"origin": "rule", "locked_fields": [], "agent_locked_fields": []},
        }

    payloads = [{"circuits": [circuit(*x)]} for x in (("Cũ", 3.0), ("Mới", 3.0), ("Mới", 8.0))]
    result = restore_entities(Stage.PANELS, *payloads, {})
    assert result.entities["circuits"]["c"]["name"] == "Cũ"
    assert result.entities["circuits"]["c"]["ib_a"] == 8.0


def test_float_noise_is_not_a_change():
    """Tổng công suất cộng lại theo thứ tự khác lệch ở chữ số cuối: không phải thay đổi."""
    feeder = {"feeder_id": "f1", "name": "Nguồn", "ib_a": 45.91884057971014}
    before = {"feeders": [feeder]}
    after = {"feeders": [{**feeder, "ib_a": 45.91884057971015}]}
    cause = StageCause(False)
    assert stage_changes(Stage.PANELS, before, after, cause, {}) == []
    after["feeders"][0]["ib_a"] = 46.0
    [change] = stage_changes(Stage.PANELS, before, after, cause, {})
    assert change.fields[0].path == "ib_a"
