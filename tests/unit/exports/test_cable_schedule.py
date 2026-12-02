"""F029 — ``build_cable_schedule()`` (``exports/cable_schedule.py``): cột §15.3, UTF-8 BOM, tất định."""

from __future__ import annotations

import csv
import io

from contracts.playbook import APPROVED_STATUS
from exports.cable_schedule import (
    CABLE_SCHEDULE_COLUMNS,
    SUPPLY_POINT,
    build_cable_schedule,
    protection_label,
)
from tests.unit.ifc_engine.test_routing_writer import scenario

# §15.3, đúng thứ tự tài liệu
SPEC_COLUMNS = [
    *("line_id", "owner_type", "owner_id"),
    *("panel_name", "circuit_no", "circuit_name"),
    *("from", "to"),
    "phases",
    *("p_demand_kw", "power_factor", "ib_a"),
    "protection",
    "in_a",
    *("cable_designation", "material", "insulation", "cores", "phase_mm2", "neutral_mm2", "pe_mm2"),
    *("install_method", "k_temperature", "k_grouping", "iz_a"),
    "length_m",
    *("du_own_pct", "du_total_pct", "du_limit_pct"),
    *("ik_max_ka", "ik_min_ka"),
    "containment_ids",
    "checks_ok",
    "verification_status",
]


def parse(content: bytes) -> list[dict[str, str]]:
    assert content.startswith(b"\xef\xbb\xbf")  # UTF-8 có BOM
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))


def test_columns_match_spec_and_one_row_per_line_sizing():
    panels, routing, sizing, placement, snapshot = scenario()
    content = build_cable_schedule(panels, routing, sizing, placement, snapshot)
    assert list(CABLE_SCHEDULE_COLUMNS) == SPEC_COLUMNS
    header = content.decode("utf-8-sig").splitlines()[0].split(",")
    assert header == SPEC_COLUMNS
    rows = parse(content)
    assert sorted(r["line_id"] for r in rows) == sorted(x.sizing_id for x in sizing.lines)
    assert [r["owner_type"] for r in rows] == ["feeder", "circuit", "circuit", "circuit"]
    assert [r["circuit_no"] for r in rows[1:]] == ["1", "2", "3"]


def test_feeder_and_circuit_values():
    panels, routing, sizing, placement, snapshot = scenario()
    rows = {
        r["owner_id"]: r
        for r in parse(build_cable_schedule(panels, routing, sizing, placement, snapshot))
    }
    feeder = rows["F1"]
    assert feeder["from"] == SUPPLY_POINT and feeder["to"] == panels.panels[0].name
    assert feeder["panel_name"] == "" and feeder["circuit_no"] == ""
    line = next(x for x in sizing.lines if x.owner_id == "C1")
    c1 = rows["C1"]
    assert (
        c1["panel_name"] == panels.panels[0].name and c1["to"] == "p1"
    )  # proposed_id thiết bị cuối
    assert c1["protection"] == "MCB 1P B6 6kA" and c1["in_a"] == "6"
    assert c1["cable_designation"] == line.cable.designation
    assert c1["phase_mm2"] == "1.5" and c1["cores"] == "1"
    assert c1["install_method"] == line.installation.method
    assert float(c1["iz_a"]) == round(line.overload.iz_a, 3)
    assert float(c1["du_total_pct"]) == round(line.voltage_drop.du_total_pct, 3)
    assert c1["containment_ids"] == "K1;T1"
    assert c1["checks_ok"] == "true"
    assert c1["verification_status"] == "unverified"  # catalog test "Cần xác minh"
    assert rows["C2"]["protection"] == "RCBO 2P C16 30mA A 6kA"
    # dấu thập phân "." và không có dấu "," trong số
    assert all("," not in r["ib_a"] for r in rows.values())


def test_verified_when_cable_and_protection_are_approved():
    panels, routing, sizing, placement, snapshot = scenario()
    approved = snapshot.model_copy(
        update={
            "catalog": [
                i.model_copy(update={"verification_status": APPROVED_STATUS})
                for i in snapshot.catalog
            ]
        }
    )
    rows = parse(build_cable_schedule(panels, routing, sizing, placement, approved))
    assert {r["verification_status"] for r in rows} == {"verified"}


def test_same_input_same_bytes_regardless_of_line_order():
    panels, routing, sizing, placement, snapshot = scenario()
    first = build_cable_schedule(panels, routing, sizing, placement, snapshot)
    shuffled = sizing.model_copy(update={"lines": list(reversed(sizing.lines))})
    assert build_cable_schedule(panels, routing, shuffled, placement, snapshot) == first


def test_protection_label_for_rccb_without_curve():
    _, _, sizing, _, _ = scenario()
    spec = sizing.lines[0].protection.model_copy(
        update={
            "kind": "rccb",
            "poles": 2,
            "curve": None,
            "in_a": 40.0,
            "idn_ma": 30,
            "rcd_type": "A",
            "breaking_capacity_ka": None,
        }
    )
    assert protection_label(spec) == "RCCB 2P 40A 30mA A"
