"""F012 — ``engines/topology/suggest.py`` và tool ``panel_suggest_topology``."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from contracts.panels import ServiceGroupSpec, SuggestTopologyInput
from contracts.project import Storey
from engines.topology.suggest import TopologyBlocked, suggest_topology
from tests.unit.engines.panel_context import T1, T2, context, envelope, rule
from tools.phase2.load_summary import PanelTopologyTools

PUMPS = [ServiceGroupSpec(name="Bơm", circuit_groups=["Bơm nước"])]


def run(ctx, mode, groups=()):
    return suggest_topology(ctx, SuggestTopologyInput(mode=mode, service_groups=list(groups)))


def roles(option):
    return [p.role for p in option.panels]


def test_centralized_single_main_panel():
    output, missing = run(context(), "centralized")
    option = output.option
    assert missing == []
    assert roles(option) == ["main"]
    main = option.panels[0]
    assert main.storey_id == T1 and main.location is None
    assert main.served_storey_ids == [T1, T2]  # T3 không có tải
    assert option.storey_to_panel == {T1: main.panel_id, T2: main.panel_id}
    assert len(option.feeders) == 1 and option.feeders[0].upstream_panel_id is None
    assert option.feeders[0].p_demand_w == pytest.approx(1800.0)
    assert option.feeders[0].p_installed_w == pytest.approx(2950.0)
    assert len(output.alternatives_hint) == 2


def test_per_storey_exactly_one_main_combined():
    option = run(context(params=("true",)), "per_storey")[0].option
    assert roles(option).count("main") == 1
    assert roles(option) == ["main", "storey"]
    main, t2 = option.panels
    assert t2.storey_id == T2 and t2.name == "TĐ-T2"
    assert option.storey_to_panel == {T1: main.panel_id, T2: t2.panel_id}
    assert main.served_storey_ids == [T1]
    feeder = next(f for f in option.feeders if f.downstream_panel_id == t2.panel_id)
    assert feeder.upstream_panel_id == main.panel_id
    assert feeder.p_demand_w == pytest.approx(1100.0)
    assert option.metrics["panel_count"] == 2.0
    assert "total_length_est_m" in option.metrics


def test_per_storey_exactly_one_main_not_combined():
    option = run(context(params=("false",)), "per_storey")[0].option
    assert roles(option) == ["main", "storey", "storey"]
    main = option.panels[0]
    assert main.served_storey_ids == []
    assert option.storey_to_panel[T1] != main.panel_id
    assert len(option.feeders) == 3


def test_per_storey_missing_parameter_blocks():
    with pytest.raises(TopologyBlocked) as caught:
        run(context(params=()), "per_storey")
    assert caught.value.missing[0].entity_id == "TU_TONG_KIEM_TU_TANG"
    result = PanelTopologyTools(context(params=())).panel_suggest_topology("per_storey")
    assert result.status == "blocked" and result.data is None
    assert result.issues[0].code == ErrorCode.PLAYBOOK_MISSING_DATA.value
    # centralized không cần tham số này
    tools = PanelTopologyTools(context(params=()))
    assert tools.panel_suggest_topology("centralized").status == "ok"


def test_service_groups_adds_sub_panel():
    option = run(context(), "service_groups", PUMPS)[0].option
    assert roles(option) == ["main", "storey", "sub"]
    sub = option.panels[2]
    assert sub.name == "TĐ-Bơm" and sub.storey_id == T2
    feeder = next(f for f in option.feeders if f.downstream_panel_id == sub.panel_id)
    assert feeder.p_demand_w == pytest.approx(600.0)
    assert feeder.power_factor == pytest.approx(0.8)
    t2_id = option.panels[1].panel_id
    t2_feeder = next(f for f in option.feeders if f.downstream_panel_id == t2_id)
    assert t2_feeder.p_demand_w == pytest.approx(500.0)


def test_service_group_input_errors():
    with pytest.raises(ValueError):
        run(context(), "service_groups")
    with pytest.raises(ValueError):
        run(context(), "per_storey", PUMPS)
    dup = [
        ServiceGroupSpec(name="A", circuit_groups=["Bơm nước"]),
        ServiceGroupSpec(name="B", circuit_groups=["Bơm nước"]),
    ]
    with pytest.raises(ValueError):
        run(context(), "service_groups", dup)


def test_missing_envelope_blocks():
    ctx = context(envelopes=[envelope("main")])
    run(ctx, "centralized")  # chỉ cần envelope main
    with pytest.raises(TopologyBlocked) as caught:
        run(ctx, "per_storey")
    assert caught.value.missing[0].entity_id == "storey/1P"


def test_envelope_prefers_largest_and_matches_phases():
    envelopes = [
        envelope("main", 3, "recessed", 0.4),
        envelope("main", 3, "surface", 0.6),
        envelope("main", 1, w=0.9),
    ]
    main = run(context(phases=3, envelopes=envelopes), "centralized")[0].option.panels[0]
    assert main.envelope_m.width_m == 0.6
    assert main.phases == ["L1", "L2", "L3"]


def test_missing_demand_factor_partial_in_feeders():
    ctx = context(rules=[rule("Ổ cắm", None), rule("Chiếu sáng", 1.0), rule("Bơm nước", 0.8)])
    output, missing = run(ctx, "centralized")
    assert output.option.feeders[0].p_demand_w is None
    assert output.option.feeders[0].ib_a is None
    assert {m.field for m in missing} == {"demand_factor"}
    assert PanelTopologyTools(ctx).panel_suggest_topology("centralized").status == "partial"


def test_deterministic_ids_stable_across_modes():
    a = run(context(), "per_storey")[0]
    b = run(context(), "per_storey")[0]
    assert a == b
    central = run(context(), "centralized")[0].option.panels[0]
    assert central.panel_id == a.option.panels[0].panel_id


def test_main_storey_is_ground_not_basement():
    ctx = context()
    basement = Storey(storey_id="B" * 22, name="Hầm", elevation_m=-3.0, height_m=3.0)
    ctx = ctx.model_copy(update={"storeys": [*ctx.storeys, basement]})
    main = run(ctx, "centralized")[0].option.panels[0]
    assert main.storey_id == T1
