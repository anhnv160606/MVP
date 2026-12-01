"""F010 — engine thuần ``engines/validation/placements.py`` và ``engines/load/preliminary.py``."""

from __future__ import annotations

from contracts.common import BBox3, Dimensions, EntityMeta, ErrorCode, Point3, Severity
from contracts.placement import Orientation, PlacedDevice
from contracts.playbook import LoadClass, MountingHeightRule
from contracts.project import Opening, SpaceGeometry, WallFace
from contracts.questionnaire import LoadRequirement
from engines.load.preliminary import preliminary_load
from engines.validation.placements import (
    PlacementInputs,
    has_errors,
    select_mounting_rule,
    validate_placements,
)

SPACE, STOREY, WALL, CEIL = "S" * 22, "T" * 22, "W" * 22, "C" * 22
SIZE = Dimensions(width_m=0.1, height_m=0.1, depth_m=0.05)


def rule(rule_id, device_type, mounting, height, terminal=None, space=None, status="Cần xác minh"):
    return MountingHeightRule(
        rule_id=rule_id,
        device_type=device_type,
        terminal_class_id=terminal,
        space_type=space,
        mounting=mounting,
        height_m=height,
        tolerance_m=0.05,
        size_m=SIZE,
        verification_status=status,
    )


RULES = [
    rule("R-OUT", "outlet", "tuong", 0.4),
    rule("R-OUT-K", "outlet", "tuong", 1.1, terminal="T-K"),
    rule("R-LIGHT", "light", "tran", None),
    rule("R-SW", "switch", "tuong", 1.25, status="Đã phê duyệt"),
]
GEOMETRY = SpaceGeometry(
    space_id=SPACE,
    footprint=[Point3(x=x, y=y, z=0) for x, y in ((0, 0), (4, 0), (4, 3), (0, 3))],
    floor_z_m=0.0,
    ceiling_z_m=2.6,
    slab_above_bottom_z_m=2.8,
    walls=[
        WallFace(
            wall_id=WALL,
            start=Point3(x=-0.05, y=0, z=0),
            end=Point3(x=-0.05, y=3, z=0),
            thickness_m=0.1,
            height_m=2.8,
            is_external=False,
            openings=[],
        )
    ],
)
DOOR = Opening(
    element_id="D" * 22,
    kind="door",
    host_wall_id=WALL,
    bbox=BBox3(min=Point3(x=-0.1, y=2.0, z=0), max=Point3(x=0.0, y=2.9, z=2.1)),
)


def device(pid, kind, x, y, z, host=WALL, **extra):
    return PlacedDevice(
        device_id=f"id-{pid}",
        proposed_id=pid,
        ifc_global_id="G" * 22,
        device_type=kind,
        ifc_class="IfcOutlet",
        space_id=SPACE,
        storey_id=STOREY,
        host_id=host,
        position_m=Point3(x=x, y=y, z=z),
        orientation=Orientation(),
        mounting_height_m=z,
        requirement_id=extra.pop("requirement_id", None),
        load_class_id=extra.pop("load_class_id", None),
        terminal_class_id=extra.pop("terminal_class_id", None),
        p_w=extra.pop("p_w", None),
        power_factor=None,
        requires_supply=kind != "switch",
        controls_device_ids=extra.pop("controls", []),
        meta=EntityMeta(origin="agent", inputs_fingerprint="a" * 64, updated_in_version=1),
    )


def inputs(requirements=(), **rules):
    return PlacementInputs(
        geometries={SPACE: GEOMETRY},
        openings={SPACE: [DOOR]},
        ceiling_hosts={SPACE: {CEIL}},
        space_types={SPACE: None},
        mounting_rules=RULES,
        requirements=list(requirements),
        rules=rules,
    )


def checks(issues, code=ErrorCode.PLACEMENT_INVALID):
    return sorted(i.data["check"] for i in issues if i.code == code)


def test_select_mounting_rule_most_specific_wins():
    assert select_mounting_rule(RULES, "outlet", None, None).rule_id == "R-OUT"
    assert select_mounting_rule(RULES, "outlet", "T-K", "bep").rule_id == "R-OUT-K"
    assert select_mounting_rule(RULES, "junction_box", None, None) is None


def test_valid_layout_has_only_unverified_warnings():
    issues = validate_placements(
        [
            device("o1", "outlet", 0.0, 1.0, 0.4),
            device("l1", "light", 2.0, 1.5, 2.6, host=CEIL),
            device("s1", "switch", 0.0, 0.5, 1.25, controls=["id-l1"]),
        ],
        inputs(),
    )
    assert not has_errors(issues)
    assert {i.code for i in issues} == {ErrorCode.PLAYBOOK_UNVERIFIED}
    assert {i.entity_id for i in issues} == {"R-OUT", "R-LIGHT"}  # R-SW đã phê duyệt


def test_height_host_space_and_opening_errors():
    issues = validate_placements(
        [
            device("high", "outlet", 0.0, 1.0, 0.9),  # sai cao độ
            device("far", "outlet", 2.0, 1.0, 0.4),  # không nằm trên tường host
            device("out", "outlet", 9.0, 1.0, 0.4),  # ngoài phòng
            device("door", "outlet", 0.0, 2.5, 0.4),  # trùng cửa đi
            device("lamp", "light", 2.0, 1.0, 2.6, host=WALL),  # đèn gắn trần nhưng host là tường
        ],
        inputs(),
    )
    assert has_errors(issues)
    by_device = {}
    for issue in issues:
        if issue.code == ErrorCode.PLACEMENT_INVALID:
            by_device.setdefault(issue.data["proposed_id"], set()).add(issue.data["check"])
    assert by_device["high"] == {"mounting_height"}
    assert by_device["far"] == {"host"}
    assert "space" in by_device["out"]
    assert by_device["door"] == {"openings"}
    assert by_device["lamp"] == {"host"}


def test_missing_mounting_rule_is_playbook_missing_data():
    issues = validate_placements([device("j", "junction_box", 2.0, 1.0, 2.6, host=CEIL)], inputs())
    assert [i.code for i in issues] == [ErrorCode.PLAYBOOK_MISSING_DATA]


def test_references_requirements_and_separation():
    req = LoadRequirement(
        requirement_id="REQ-1",
        space_id=SPACE,
        load_class_id="L1",
        count=2,
        p_w=None,
        power_factor=None,
        phases=1,
        dedicated_circuit=None,
        hint=None,
    )
    issues = validate_placements(
        [
            device("a", "outlet", 0.0, 1.0, 0.4, requirement_id="REQ-1"),
            device("b", "outlet", 0.0, 1.05, 0.4, requirement_id="REQ-X"),
            device("s", "switch", 0.0, 0.5, 1.25, controls=["id-a"]),
        ],
        inputs([req], min_separation_m=0.2),
    )
    assert checks(issues) == ["min_separation", "references", "references"]
    unplaced = [i for i in issues if i.code == ErrorCode.REQUIREMENT_UNPLACED]
    assert (
        unplaced[0].severity == Severity.WARNING and unplaced[0].data["requirement_id"] == "REQ-1"
    )


def test_preliminary_load_reports_unknowns():
    classes = [
        LoadClass(
            load_class_id="L1",
            name="x",
            load_group="g",
            p_min_w=1,
            p_max_w=2,
            demand_factor=0.5,
            power_factor=0.8,
            source=None,
            verification_status="Cần xác minh",
        )
    ]
    known = [device("a", "outlet", 0, 1, 0.4, load_class_id="L1", p_w=1000)]
    result = preliminary_load(known, classes, "room", SPACE)
    assert (result.p_installed_w, result.p_demand_w, result.s_demand_va) == (1000, 500, 625)
    unknown = known + [device("b", "outlet", 0, 2, 0.4, load_class_id="L1")]
    partial = preliminary_load(unknown, classes, "building", None)
    assert partial.p_installed_w is None and partial.unknown_loads[0].field == "p_w"
