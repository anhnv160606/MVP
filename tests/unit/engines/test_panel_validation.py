"""F015 — ``panel_validate`` (docs/architecture.md §11.4): mỗi nhóm kiểm tra có test.

Một tủ tổng 1 pha "P" trên T1 cấp 3 mạch cho thiết bị mặc định của ``panel_context``; hình học tầng
T1 dùng lại phòng khách/WC tổng hợp của test F014. Giá trị playbook chỉ dùng trong test.
"""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode, Issue, Severity
from contracts.panels import (
    CalcCurrentsInput,
    GroupRcdInput,
    PanelDesignContext,
    PanelPlanPayload,
)
from contracts.playbook import RcdRule
from engines.circuits.currents import calc_currents, feeder_loads
from engines.circuits.rcd_groups import group_rcd
from engines.location.panel_location import suggest_location
from engines.validation.panels import CHECKED_RULES, has_errors, validate_panel_plan
from tests.unit.engines.panel_context import (
    T1,
    T2,
    circuit,
    context,
    feeder,
    panel,
    param,
)
from tests.unit.engines.test_panel_location import (
    PARAMS,
    SOUTH_LIV,
    WC,
    geometry,
    loc_rule,
    p,
    request,
)


def rcd_rule(rid: str = "RCD-OC", group: str | None = "Ổ cắm", impl: str = "shared_rccb"):
    return RcdRule(
        rule_id=rid,
        circuit_group=group,
        space_type=None,
        requirement="bat_buoc",
        idn_ma=30,
        rcd_type="A",
        implementation=impl,
        priority=10,
        verification_status="Cần xác minh",
    )


def ctx(phases: int = 1, max_kw: float | None = None, extra=(), drop=()) -> PanelDesignContext:
    base = context(phases=phases, max_kw=max_kw)
    params = [
        *PARAMS,
        param("HE_SO_DONG_THOI_TU_TONG", 0.8),
        param("HE_SO_DONG_THOI_TU_TANG", 0.9),
        param("SO_MACH_TOI_DA_MOI_RCCB", 4),
        param("LECH_PHA_MAX_PCT", 15),
    ]
    return base.model_copy(
        update={
            "parameters": [x for x in params if x.code not in drop] + list(extra),
            "rcd_rules": [rcd_rule()],
            "panel_location_rules": [loc_rule("VT-WC", "wc", False)],
        }
    )


def located(c: PanelDesignContext, role: str = "main"):
    out, _, _ = suggest_location(c, request(panel_role=role), geometry())
    return out.candidates[0].location


def plan(c: PanelDesignContext, circuits=None, panels=None, feeders=None) -> PanelPlanPayload:
    """Phương án hợp lệ: tính Ib, nhóm RCD và tải pha bằng engine F013."""
    panels = panels or [panel("P").model_copy(update={"location": located(c)})]
    feeders = feeders if feeders is not None else [feeder("P")]
    circuits = circuits or [
        circuit(1, device_ids=("dev-001", "dev-003")),
        circuit(2, group="Chiếu sáng", kind="lighting", device_ids=("dev-002", "dev-005")),
        circuit(3, group="Bơm nước", kind="dedicated", device_ids=("dev-004",)),
    ]
    out, _ = calc_currents(c, CalcCurrentsInput(circuits=circuits, feeders=feeders, panels=panels))
    grouped, _ = group_rcd(c, GroupRcdInput(circuits=out.circuits, panels=panels))
    new_feeders, phase_loads, _ = feeder_loads(c, panels, out.feeders, grouped.circuits)
    return PanelPlanPayload(
        context_id=c.context_id,
        topology_mode="centralized",
        supply_profile_id=c.supply.supply_profile_id,
        panels=panels,
        feeders=new_feeders,
        circuits=grouped.circuits,
        rcd_groups=grouped.rcd_groups,
        phase_loads=phase_loads,
    )


def run(payload, c, geo=True, previous=None) -> list[Issue]:
    return validate_panel_plan(payload, c, {T1: geometry()} if geo else None, previous)


def checks(issues: list[Issue], code: ErrorCode) -> set[str]:
    return {str(i.data.get("check")) for i in issues if i.code == code.value}


def with_circuit(payload: PanelPlanPayload, circuit_id: str, **update) -> PanelPlanPayload:
    circuits = [
        c.model_copy(update=update) if c.circuit_id == circuit_id else c for c in payload.circuits
    ]
    return payload.model_copy(update={"circuits": circuits})


def test_valid_plan_has_no_errors_and_lists_every_group():
    c = ctx()
    issues = run(plan(c), c)
    assert not has_errors(issues), issues
    assert CHECKED_RULES == [
        "panels.topology",
        "panels.devices",
        "panels.circuit_rules",
        "panels.phases",
        "panels.rcd",
        "panels.currents",
        "panels.geometry",
        "panels.locks",
    ]


# --- Topology --------------------------------------------------------------------------------


def test_topology_single_main_feeder_reference_and_disconnected_panel():
    c = ctx()
    base = plan(c)
    second_main = panel("M2").model_copy(update={"location": located(c)})
    issues = run(base.model_copy(update={"panels": [*base.panels, second_main]}), c)
    assert "single_main" in checks(issues, ErrorCode.PANEL_PLAN_INVALID)

    ghost = feeder("X", "P")
    issues = run(base.model_copy(update={"feeders": [*base.feeders, ghost]}), c)
    assert "feeder_reference" in checks(issues, ErrorCode.PANEL_PLAN_INVALID)

    # tủ tầng không có feeder vào → không nối về tủ tổng
    q = panel("Q", role="storey", storey=T2).model_copy(update={"location": located(c, "storey")})
    issues = run(base.model_copy(update={"panels": [*base.panels, q]}), c)
    assert {"panel_feed_count", "panel_disconnected"} <= checks(
        issues, ErrorCode.PANEL_PLAN_INVALID
    )


def test_topology_cycle_and_stale_context():
    c = ctx()
    base = plan(c)
    q = panel("Q", role="storey").model_copy(update={"location": located(c, "storey")})
    r = panel("R", role="sub").model_copy(update={"location": located(c, "sub")})
    cyc = base.model_copy(
        update={
            "panels": [*base.panels, q, r],
            "feeders": [*base.feeders, feeder("Q", "R"), feeder("R", "Q")],
            "context_id": "ctx-old",
        }
    )
    issues = run(cyc, c)
    disconnected = {i.entity_id for i in issues if i.data.get("check") == "panel_disconnected"}
    assert disconnected == {"Q", "R"}
    assert any(i.code == ErrorCode.STALE_SOURCE.value for i in issues)


# --- Gán thiết bị ------------------------------------------------------------------------------


def test_device_unassigned_duplicated_and_unknown():
    c = ctx()
    base = plan(c)
    issues = run(with_circuit(base, "c-P-01", device_ids=["dev-001"]), c)
    assert [i.entity_id for i in issues if i.code == ErrorCode.DEVICE_UNASSIGNED.value] == [
        "dev-003"
    ]
    issues = run(with_circuit(base, "c-P-03", device_ids=["dev-004", "dev-001"]), c)
    assert "multiple_circuits" in checks(issues, ErrorCode.DEVICE_UNASSIGNED)
    issues = run(with_circuit(base, "c-P-01", device_ids=["dev-001", "dev-003", "ghost"]), c)
    assert "unknown_device" in checks(issues, ErrorCode.PANEL_PLAN_INVALID)


# --- Quy tắc mạch ------------------------------------------------------------------------------


def test_circuit_rule_max_points_max_power_and_mixing():
    c = ctx()
    rules = [
        r.model_copy(update={"max_points": 1, "max_p_w": 1500.0})
        if r.circuit_group == "Ổ cắm"
        else r
        for r in c.circuit_rules
    ]
    strict = c.model_copy(update={"circuit_rules": rules})
    issues = run(plan(c), strict)
    overloaded = [i for i in issues if i.code == ErrorCode.CIRCUIT_OVERLOADED.value]
    assert {i.data["check"] for i in overloaded} == {"max_points", "max_p_w"}
    assert all(i.entity_id == "c-P-01" for i in overloaded)
    assert overloaded[0].rule_id == "quy_tac_phan_mach:Ổ cắm"

    mixed = plan(
        c,
        circuits=[
            circuit(1, device_ids=("dev-001", "dev-003", "dev-002", "dev-005")),
            circuit(3, group="Bơm nước", kind="dedicated", device_ids=("dev-004",)),
        ],
    )
    assert "mixed_groups" in checks(run(mixed, c), ErrorCode.CIRCUIT_OVERLOADED)


def test_dedicated_circuit_shared_and_missing_rule():
    c = ctx()
    shared = plan(
        c,
        circuits=[
            circuit(1, device_ids=("dev-001",)),
            circuit(2, group="Chiếu sáng", kind="lighting", device_ids=("dev-002", "dev-005")),
            circuit(3, group="Bơm nước", kind="dedicated", device_ids=("dev-004", "dev-003")),
        ],
    )
    issues = run(shared, c)
    assert {"dedicated_shared", "mixed_groups"} <= checks(issues, ErrorCode.CIRCUIT_OVERLOADED)

    no_rule = c.model_copy(
        update={"circuit_rules": [r for r in c.circuit_rules if r.circuit_group != "Bơm nước"]}
    )
    issues = run(plan(c), no_rule)
    missing = [i for i in issues if i.code == ErrorCode.PLAYBOOK_MISSING_DATA.value]
    assert [i.entity_id for i in missing] == ["c-P-03"]


# --- Pha ---------------------------------------------------------------------------------------


def test_three_phase_circuit_on_single_phase_panel_is_rejected():
    c = ctx()
    bad = with_circuit(plan(c), "c-P-03", phases=["L1", "L2", "L3"])
    issues = run(bad, c)
    assert any(i.entity_id == "c-P-03" and i.data.get("check") == "phase_mismatch" for i in issues)
    three = panel("P", phases=3).model_copy(update={"location": located(c)})
    issues = run(plan(c, panels=[three], feeders=[feeder("P", phases=3)]), c)
    assert any(i.entity_type == "panel" and i.data.get("check") == "phase_mismatch" for i in issues)


def test_phase_unbalance_warning_and_missing_threshold():
    c = ctx(phases=3)
    three = panel("P", phases=3).model_copy(update={"location": located(c)})
    unbalanced = plan(c, panels=[three], feeders=[feeder("P", phases=3)])  # mọi mạch ở L1
    issues = run(unbalanced, c)
    warn = [i for i in issues if i.code == ErrorCode.PHASE_UNBALANCED.value]
    assert len(warn) == 1 and warn[0].severity == Severity.WARNING
    assert warn[0].data["limit_pct"] == 15
    assert not has_errors(issues)

    no_limit = ctx(phases=3, drop=("LECH_PHA_MAX_PCT",))
    issues = run(unbalanced, no_limit)
    assert [i.entity_id for i in issues if i.code == ErrorCode.PLAYBOOK_MISSING_DATA.value] == [
        "LECH_PHA_MAX_PCT"
    ]


# --- RCD ---------------------------------------------------------------------------------------


def test_rcd_required_missing_wrong_panel_and_too_many_circuits():
    c = ctx()
    base = plan(c)
    group = base.rcd_groups[0]
    assert group.circuit_ids == ["c-P-01"]

    stripped = with_circuit(base, "c-P-01", rcd_group_id=None).model_copy(update={"rcd_groups": []})
    assert "rcd_required" in checks(run(stripped, c), ErrorCode.PANEL_PLAN_INVALID)

    wrong = base.model_copy(update={"rcd_groups": [group.model_copy(update={"panel_id": "Q"})]})
    assert "rcd_panel_mismatch" in checks(run(wrong, c), ErrorCode.PANEL_PLAN_INVALID)

    tight = ctx(drop=("SO_MACH_TOI_DA_MOI_RCCB",), extra=(param("SO_MACH_TOI_DA_MOI_RCCB", 0),))
    assert "rccb_too_many_circuits" in checks(run(base, tight), ErrorCode.PANEL_PLAN_INVALID)

    rcbo = base.model_copy(
        update={
            "rcd_groups": [
                group.model_copy(
                    update={
                        "implementation": "per_circuit_rcbo",
                        "circuit_ids": ["c-P-01", "c-P-02"],
                    }
                )
            ]
        }
    )
    assert {"rcbo_shared", "rcd_reference"} <= checks(run(rcbo, c), ErrorCode.PANEL_PLAN_INVALID)


# --- Dòng --------------------------------------------------------------------------------------


def test_currents_incomplete_and_supply_exceeded():
    c = ctx()
    missing_ib = with_circuit(plan(c), "c-P-02", ib_a=None)
    issues = run(missing_ib, c)
    assert [i.entity_id for i in issues if i.data.get("check") == "currents_incomplete"] == [
        "c-P-02"
    ]

    small = ctx(max_kw=1.0)
    issues = run(plan(small), small)
    exceeded = [i for i in issues if i.data.get("check") == "supply_exceeded"]
    assert exceeded and exceeded[0].data["max_demand_kw"] == 1.0
    big = ctx(max_kw=100.0)
    assert not has_errors(run(plan(big), big))


# --- Hình học ----------------------------------------------------------------------------------


def test_geometry_location_missing_forbidden_room_and_no_geometry():
    c = ctx()
    base = plan(c)
    unplaced = base.model_copy(
        update={"panels": [base.panels[0].model_copy(update={"location": None})]}
    )
    assert "location_missing" in checks(run(unplaced, c), ErrorCode.PANEL_LOCATION_INVALID)

    loc = base.panels[0].location
    assert loc is not None and loc.host_id == SOUTH_LIV
    in_wc = loc.model_copy(update={"space_id": WC})
    moved = base.model_copy(
        update={"panels": [base.panels[0].model_copy(update={"location": in_wc})]}
    )
    assert checks(run(moved, c), ErrorCode.PANEL_LOCATION_INVALID) == {"forbidden_space"}

    issues = run(base, c, geo=False)
    assert "storey_geometry_missing" in checks(issues, ErrorCode.GEOMETRY_MISSING)
    assert not has_errors(issues)


def test_geometry_rechecks_collision_with_current_working_model():
    from contracts.panels import PanelLocation
    from tests.unit.engines.test_panel_location import door

    c = ctx()
    base = plan(c)
    loc: PanelLocation = base.panels[0].location  # type: ignore[assignment]
    x = loc.position_m.x
    # Working model đổi: thêm cửa ngay trên tường đặt tủ
    geo = geometry(openings={"L" * 22: [door("G" * 22, SOUTH_LIV, x - 0.3, x + 0.3, -0.25, 0)]})
    issues = validate_panel_plan(base, c, {T1: geo})
    assert checks(issues, ErrorCode.PANEL_LOCATION_INVALID) == {"door_collision"}

    off_wall = loc.model_copy(update={"position_m": p(10.0, loc.position_m.y, 1.75)})
    moved = base.model_copy(
        update={"panels": [base.panels[0].model_copy(update={"location": off_wall})]}
    )
    assert checks(run(moved, c), ErrorCode.PANEL_LOCATION_INVALID) == {"outside_wall"}


def test_geometry_recessed_needs_plaster_parameter():
    c = ctx()
    base = plan(c)
    no_plaster = ctx(drop=("LOP_TRAT_TOI_THIEU_M",))
    issues = run(base, no_plaster)
    assert [i.entity_id for i in issues if i.code == ErrorCode.PLAYBOOK_MISSING_DATA.value] == [
        "LOP_TRAT_TOI_THIEU_M"
    ]


# --- Khóa --------------------------------------------------------------------------------------


@pytest.mark.parametrize("remove", [False, True])
def test_lock_conflict_against_previous_revision(remove: bool):
    c = ctx()
    base = plan(c)
    locked = with_circuit(
        base,
        "c-P-01",
        meta=base.circuits[0].meta.model_copy(update={"locked_fields": ["name"]}),
    )
    if remove:
        current = base.model_copy(
            update={"circuits": [x for x in base.circuits if x.circuit_id != "c-P-01"]}
        )
    else:
        current = with_circuit(base, "c-P-01", name="C1 – đổi tên")
    issues = run(current, c, previous=locked)
    conflicts = [i for i in issues if i.code == ErrorCode.LOCK_CONFLICT.value]
    assert [i.entity_id for i in conflicts] == ["c-P-01"]
    assert conflicts[0].severity == Severity.ERROR
    assert not [i for i in run(base, c, previous=locked) if i.code == ErrorCode.LOCK_CONFLICT.value]
