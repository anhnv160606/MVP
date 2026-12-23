"""M20 — dựng cả phương án tủ bằng engine (engines/panels/*)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from contracts.common import Dimensions, EntityMeta, ErrorCode, Point3, Severity
from contracts.panels import PanelPlanPayload
from contracts.playbook import PanelLocationRule, RcdRule
from engines.circuits.common import PlaybookBlocked
from engines.location.panel_location import Furniture
from engines.panels.locate import modules_needed
from engines.panels.main_panel import NoWallHere, check_main_panel
from engines.panels.plan import build_panel_plan
from engines.validation.panels import validate_panel_plan
from tests.unit.engines.panel_context import T1, T2, T3, device
from tests.unit.engines.plan_fixture import (
    FLOOR,
    NORTH,
    ROOM,
    SOUTH,
    breakers,
    cabinet,
    geometry_of,
    house,
    main_draft,
    wall,
    with_riser,
)

CATALOG = [
    *breakers(),
    *(
        cabinet(n, role, mounting, 100 + 20 * n)
        for role in ("main", "storey")
        for mounting in ("recessed", "surface")
        for n in (12, 24)
    ),
]


def build(ctx, previous=None, mode="auto", geometry=geometry_of, catalog=CATALOG):
    return build_panel_plan(ctx, previous or main_draft(ctx), mode, geometry, catalog)


def numbers(plan: PanelPlanPayload, panel_id: str):
    return [(c.number, c.kind) for c in plan.circuits if c.panel_id == panel_id]


def lock(entity, *fields, **update):
    meta = EntityMeta(
        origin="engineer",
        locked_fields=list(fields),
        inputs_fingerprint="b" * 64,
        updated_in_version=2,
    )
    return entity.model_copy(update={**update, "meta": meta})


# --- tủ tổng ----------------------------------------------------------------------------------


def test_main_panel_sits_exactly_where_the_engineer_tapped():
    check = check_main_panel(house({T1: 1}), T1, 4.2, 0.3, "recessed", geometry_of(T1))
    assert check.fits and check.problem is None
    assert check.location.host_id == SOUTH[T1]
    assert check.location.position_m.x == pytest.approx(4.2)
    assert check.location.position_m.z == pytest.approx(1.5 + 0.25)  # đáy 1,5 m + nửa chiều cao
    north = check_main_panel(house({T1: 1}), T1, 4.2, 2.9, "surface", geometry_of(T1))
    assert north.location.host_id == NORTH[T1]


def test_main_panel_not_fitting_is_kept_and_reports_the_shortfall():
    ctx = house({T1: 1})
    thin = check_main_panel(ctx, T1, 4.2, 0.1, "recessed", geometry_of(T1, thickness=0.1))
    assert not thin.fits and thin.problem is not None
    assert thin.problem.shortfall_m == pytest.approx(0.05)  # sâu 0,12 + trát 0,03 − tường 0,10
    assert "thiếu 5 cm" in thin.problem.message
    edge = check_main_panel(ctx, T1, 0.1, 0.1, "recessed", geometry_of(T1))
    assert edge.location.position_m.x == pytest.approx(0.1)  # không dịch vào trong
    assert not edge.fits and edge.problem.shortfall_m == pytest.approx(0.1)


def test_main_panel_needs_a_wall_playbook_and_free_space():
    ctx = house({T1: 1})
    with pytest.raises(NoWallHere):
        check_main_panel(ctx, T1, 4.0, 1.5, "recessed", geometry_of(T1))
    with pytest.raises(PlaybookBlocked):
        check_main_panel(
            house({T1: 1}, drop=("CAO_DO_DAY_TU_M",)), T1, 4.0, 0.1, "recessed", geometry_of(T1)
        )
    wardrobe = Furniture("F" * 22, "Tủ áo", ((3, 0.02), (5, 0.02), (5, 0.6), (3, 0.6)), 0.0, 2.2)
    blocked = replace(geometry_of(T1), furniture=[wardrobe])
    check = check_main_panel(ctx, T1, 4.0, 0.1, "surface", blocked)
    assert not check.fits and check.problem.reason == "furniture_collision"


# --- cây tủ và gán mạch -------------------------------------------------------------------------


def test_one_panel_at_18_circuits_two_panels_at_19():
    one = build(house({T1: 10, T2: 8})).payload
    assert [p.role for p in one.panels] == ["main"] and one.topology_mode == "centralized"
    assert one.panels[0].served_storey_ids == [T1, T2]
    two = build(house({T1: 10, T2: 9})).payload
    assert [(p.role, p.storey_id) for p in two.panels] == [("main", T1), ("storey", T2)]
    assert two.topology_mode == "per_storey"
    assert [f.upstream_panel_id for f in two.feeders] == [None, "main"]
    assert all(
        c.panel_id == two.panels[1].panel_id
        for c in two.circuits
        if set(c.device_ids) & {f"dev-{n:03d}" for n in range(11, 20)}
    )


def test_roof_circuits_go_to_the_storey_below():
    plan = build(house({T1: 6, T2: 5, T3: 2})).payload
    storey = next(p for p in plan.panels if p.role == "storey")
    assert len(plan.panels) == 2 and storey.served_storey_ids == [T2, T3]
    assert "T3 có 2 mạch, dưới ngưỡng 4, gộp vào tủ T2." in plan.rationale


def test_numbering_order_spares_and_switches():
    lamp = device(50, T1, 1.0, 1.0, group="Chiếu sáng", p_w=20.0)
    switch = device(51, T1, 1.0, 0.0, supply_=False).model_copy(
        update={"controls_device_ids": ["dev-050"]}
    )
    heavy = device(52, T1, 2.0, 1.0).model_copy(update={"dedicated_circuit": True})
    plan = build(house({T1: 2}, extra=(lamp, switch, heavy))).payload
    assert numbers(plan, "main") == [
        (1, "lighting"),
        (2, "socket"),
        (3, "socket"),
        (4, "dedicated"),
        (5, "spare"),
    ]
    assert plan.circuits[0].device_ids == ["dev-050", "dev-051"]
    assert plan.circuits[0].name == "C1 – Chiếu sáng T1"


def test_missing_parameters_block():
    for code in ("TU_DON_SO_MACH_TOI_DA", "SO_MACH_DU_PHONG_MOI_TU"):
        ctx = house({T1: 1}, drop=(code,))
        with pytest.raises(PlaybookBlocked) as error:
            build(ctx)
        assert [m.entity_id for m in error.value.missing] == [code]


def test_device_without_group_is_reported_and_left_unassigned():
    stray = device(50, T1, 1.0, 1.0).model_copy(update={"circuit_group": None})
    plan = build(house({T1: 1}, extra=(stray,))).payload
    assert plan.unassigned_device_ids == ["dev-050"]
    note = next(n for n in plan.engine_notes if n.entity_id == "dev-050")
    assert note.severity == Severity.ERROR and note.code == ErrorCode.PLAYBOOK_MISSING_DATA


# --- vị trí ----------------------------------------------------------------------------------


NO_SHAFT = PanelLocationRule(
    rule_id="VTT-HKT",
    panel_role="all",
    space_type="hop_ky_thuat",
    allowed=False,
    penalty=0.0,
    min_door_clearance_m=None,
    verification_status="Cần xác minh",
)


def test_storey_panel_sits_on_shaft_wall_even_when_only_surface_mounting_fits():
    """Tường hộp mỏng không lắp âm được: lắp nổi sát hộp vẫn hơn lắp âm ở tường khác."""

    def with_shaft(s):
        base = with_riser(s, 5.0, 3.35)
        shape = base.geometries[ROOM[s]]
        thin = wall(NORTH[s], 3.05, FLOOR[s], 0.1)
        shape = shape.model_copy(update={"walls": [shape.walls[0], thin]})
        room = base.spaces[0]
        shaft = room.model_copy(update={"space_id": "S" * 22, "space_type": "hop_ky_thuat"})
        ring = [
            Point3(x=x, y=y, z=FLOOR[s])
            for x, y in ((4.7, 3.1), (5.3, 3.1), (5.3, 3.6), (4.7, 3.6))
        ]
        inner = shape.model_copy(update={"space_id": "S" * 22, "footprint": ring, "walls": [thin]})
        return replace(
            base,
            spaces=[room, shaft],
            geometries={ROOM[s]: shape, "S" * 22: inner},
            shaft_wall_ids=frozenset({NORTH[s]}),
            inferred_space_ids=frozenset({ROOM[s]}),
        )

    ctx = house({T1: 20, T2: 12}, panel_location_rules=[NO_SHAFT])
    plan = build(ctx, geometry=with_shaft).payload
    storey = next(p for p in plan.panels if p.role == "storey")
    assert storey.location.host_id == NORTH[T2]
    assert storey.location.mounting == "surface"
    assert abs(storey.location.position_m.x - 5.0) < 0.2


def test_recessed_beside_shaft_beats_surface_nearer_to_it():
    """Tường dày ngay cạnh hộp: lắp âm ở đó; tường dày ở xa thì vẫn lắp nổi trên mặt hộp."""

    def with_shaft(thick_from):
        def load(s):
            base = with_riser(s, 5.0, 3.35)
            room, shape = base.spaces[0], base.geometries[ROOM[s]]
            thin = wall(NORTH[s], 3.05, FLOOR[s], 0.1)
            thick = wall("K" * 22, 3.125, FLOOR[s], 0.25)
            thin = thin.model_copy(update={"end": Point3(x=5.3, y=3.05, z=FLOOR[s])})
            thick = thick.model_copy(update={"start": Point3(x=thick_from, y=3.125, z=FLOOR[s])})
            shaft = room.model_copy(update={"space_id": "S" * 22, "space_type": "hop_ky_thuat"})
            corners = ((4.7, 3.1), (5.3, 3.1), (5.3, 3.6), (4.7, 3.6))
            ring = [Point3(x=x, y=y, z=FLOOR[s]) for x, y in corners]
            return replace(
                base,
                spaces=[room, shaft],
                geometries={
                    ROOM[s]: shape.model_copy(update={"walls": [shape.walls[0], thin, thick]}),
                    "S" * 22: shape.model_copy(update={"space_id": "S" * 22, "footprint": ring}),
                },
                shaft_wall_ids=frozenset({NORTH[s], "K" * 22}),
                inferred_space_ids=frozenset({ROOM[s]}),
            )

        return load

    ctx = house({T1: 20, T2: 12}, panel_location_rules=[NO_SHAFT])
    near = build(ctx, geometry=with_shaft(5.3)).payload.panels[1].location
    assert (near.host_id, near.mounting) == ("K" * 22, "recessed")
    far = build(ctx, geometry=with_shaft(7.5)).payload.panels[1].location
    assert (far.host_id, far.mounting) == (NORTH[T2], "surface")


def test_storey_panel_lines_up_with_the_riser_or_the_main_panel():
    ctx = house({T1: 4, T2: 4, T3: 4})
    plan = build(ctx).payload
    for p in plan.panels[1:]:
        assert p.location.position_m.x == pytest.approx(5.0, abs=0.06)
        assert p.location.mounting == "recessed"
    moved = build(ctx, geometry=lambda s: with_riser(s, 8.0, 0.0)).payload
    assert moved.panels[0].location.position_m.x == pytest.approx(5.0)  # tủ tổng đứng yên
    assert moved.panels[1].location.position_m.x == pytest.approx(8.0, abs=0.06)


def test_thin_walls_fall_back_to_surface_and_no_place_is_an_error():
    ctx = house({T1: 10, T2: 9})
    surface = build(ctx, geometry=lambda s: geometry_of(s, thickness=0.1)).payload
    assert surface.panels[1].location.mounting == "surface"
    none = build(ctx, geometry=lambda s: replace(geometry_of(s), spaces=[])).payload
    assert none.panels[1].location is None
    assert [n.code for n in none.engine_notes if n.severity == Severity.ERROR] == [
        ErrorCode.PANEL_LOCATION_INVALID
    ]


def test_main_panel_grows_with_the_real_circuit_count_but_never_moves():
    ctx = house({T1: 10, T2: 8})
    draft = main_draft(ctx, x=0.2)  # sát góc: cỡ tạm 0,4 m vừa khít
    plan = build(ctx, draft).payload
    main = plan.panels[0]
    assert main.location == draft.panels[0].location
    assert main.envelope_m.width_m == pytest.approx(0.58)  # 24 mô đun
    issues = validate_panel_plan(plan, ctx, {T1: replace(geometry_of(T1), panels=plan.panels)})
    bad = [i for i in issues if i.code == ErrorCode.PANEL_LOCATION_INVALID]
    assert bad and "thiếu" in bad[0].message


def test_module_estimate_counts_every_breaker_and_spare():
    ctx = house({T1: 3})
    plan = build(ctx).payload
    need = modules_needed(
        CATALOG, 20.0, plan.panels[0], plan.circuits, plan.rcd_groups, plan.feeders
    )
    assert need == 6  # (CB tổng 1 + 3 mạch + 1 dự phòng) × 1,2
    assert modules_needed([], 20.0, plan.panels[0], plan.circuits, [], []) is None


# --- chạy lại --------------------------------------------------------------------------------


def test_running_twice_gives_the_same_plan():
    ctx = house({T1: 6, T2: 5, T3: 2}, phases=3)
    first = build(ctx).payload
    again = build(ctx).payload
    rerun = build(ctx, first).payload
    assert first == again == rerun


def test_rerun_keeps_locked_circuit_and_its_panel():
    ctx = house({T1: 6, T2: 5})
    first = build(ctx, mode="per_storey").payload
    target = next(c for c in first.circuits if "dev-007" in c.device_ids)  # mạch tầng 2
    locked = lock(
        target, "name", "device_ids", name="Mạch kỹ sư", device_ids=["dev-007", "dev-001"]
    )
    others = [c for c in first.circuits if c.circuit_id != target.circuit_id]
    edited = first.model_copy(update={"circuits": [*others, locked]})
    built = build(ctx, edited, mode="single")
    plan = built.payload
    kept = next(c for c in plan.circuits if c.circuit_id == target.circuit_id)
    assert (kept.name, kept.number, kept.device_ids) == (
        "Mạch kỹ sư",
        target.number,
        ["dev-007", "dev-001"],
    )
    assert kept.panel_id in {p.panel_id for p in plan.panels}  # tủ chứa mạch khóa được giữ
    owners = [c for c in plan.circuits if {"dev-001", "dev-007"} & set(c.device_ids)]
    assert owners == [kept] and plan.unassigned_device_ids == []
    per_panel = [(c.panel_id, c.number) for c in plan.circuits]
    assert len(per_panel) == len(set(per_panel))
    geometries = {s: geometry_of(s) for s in (T1, T2)}
    codes = {i.code for i in validate_panel_plan(plan, ctx, geometries, built.baseline)}
    assert ErrorCode.LOCK_CONFLICT not in codes


def test_rerun_keeps_locked_phase_and_prunes_deleted_devices():
    ctx = house({T1: 3}, phases=3)
    first = build(ctx).payload
    target = next(c for c in first.circuits if "dev-003" in c.device_ids)
    locked = lock(target, "phases", "device_ids", phases=["L3"])
    others = [c for c in first.circuits if c.circuit_id != target.circuit_id]
    edited = first.model_copy(update={"circuits": [*others, locked]})
    plan = build(ctx, edited).payload
    assert next(c for c in plan.circuits if c.circuit_id == target.circuit_id).phases == ["L3"]

    smaller = house({T1: 2}, phases=3)
    built = build(smaller, edited)
    kept = next(c for c in built.payload.circuits if c.circuit_id == target.circuit_id)
    assert kept.device_ids == []
    assert any(n.entity_id == target.circuit_id for n in built.payload.engine_notes)
    issues = validate_panel_plan(built.payload, smaller, {T1: geometry_of(T1)}, built.baseline)
    assert ErrorCode.LOCK_CONFLICT not in {i.code for i in issues}


# --- RCD ---------------------------------------------------------------------------------------


def test_rcd_groups_split_seven_circuits_into_four_and_three():
    rule = RcdRule(
        rule_id="RCD-OC",
        circuit_group="Ổ cắm",
        space_type=None,
        requirement="bat_buoc",
        idn_ma=30,
        rcd_type="A",
        implementation="shared_rccb",
        priority=10,
        verification_status="Cần xác minh",
    )
    plan = build(house({T1: 7}, rcd_rules=[rule])).payload
    assert sorted(len(g.circuit_ids) for g in plan.rcd_groups) == [3, 4]
    storeys = build(house({T1: 5, T2: 2}, rcd_rules=[rule])).payload
    assert sorted(len(g.circuit_ids) for g in storeys.rcd_groups) == [2, 5]  # không trộn tầng
    phases = build(house({T1: 6}, rcd_rules=[rule], phases=3)).payload
    by_id = {c.circuit_id: c for c in phases.circuits}
    assert all(len({tuple(by_id[i].phases) for i in g.circuit_ids}) == 1 for g in phases.rcd_groups)


def test_envelope_locked_by_the_engineer_is_not_resized():
    ctx = house({T1: 10, T2: 8})
    draft = main_draft(ctx)
    size = Dimensions(width_m=0.3, height_m=0.3, depth_m=0.1)
    main = lock(draft.panels[0], "location", "envelope_m", envelope_m=size)
    plan = build(ctx, draft.model_copy(update={"panels": [main]})).payload
    assert plan.panels[0].envelope_m == size
    assert ROOM[T1] == plan.panels[0].location.space_id
