"""Nhà nhiều tầng dùng một tủ: mạch có thiết bị khác tầng với tủ đi qua trục đứng (§12.4).

Mô hình 2 tầng và service giả lập dùng chung với ``test_routing_run``; tham số chỉ là giá trị test.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from contracts.common import ErrorCode
from contracts.routing import PlaceRiserInput
from engines.routing.risers import list_riser_candidates
from engines.routing.run import assign_circuit_risers, crossing_circuits
from tests.unit.engines.test_routing_graph import RULES, T1, T2, D, p
from tests.unit.workflow.test_routing_run import (
    BASE,
    BEST,
    FEEDERS,
    MAIN,
    OTHER,
    PARAMS,
    circuit,
    codes,
    latest,
    place,
    service,
)
from tools.phase1.placement_drafts import LockConflict
from tools.phase3.routing_form import RoutingForms

LIGHT = next(d for d in BASE.devices if d.device_id == "dev-light")
UP = [
    LIGHT.model_copy(
        update={
            "device_id": f"dev-up-{i}",
            "space_id": D,
            "storey_id": T2,
            "position_m": p(1.0 + i, 2.5, 5.6),
        }
    )
    for i in range(2)
]
DEVICES = [*BASE.devices, *UP]
HOME = circuit("c-home", ["dev-light", "dev-outlet"])
CROSS = circuit("c-up", ["dev-up-0", "dev-up-1"])


def one_panel(candidates=(BEST, OTHER), circuits=(HOME, CROSS)):
    svc = service(panels=(MAIN,), feeders=FEEDERS[:1], candidates=candidates)
    svc.tools.devices = list(DEVICES)
    svc.tools.circuits = list(circuits)
    svc.tools.model = replace(svc.tools.model, devices=list(DEVICES))
    return svc


def route_of(svc, owner_id: str):
    return next(r for r in latest(svc).routes if r.owner_id == owner_id)


def set_op(owner_id: str, path: str, value) -> dict:
    return {
        "op": "set",
        "entity_type": "route",
        "entity_id": owner_id,
        "path": path,
        "value": value,
        "reason": "test",
    }


def test_crossing_circuits_and_default_riser():
    assert crossing_circuits([HOME, CROSS], [MAIN], DEVICES) == {"c-up": {T2}}
    assert assign_circuit_risers({"c-up"}, [BEST, OTHER]) == {"c-up": "riser-best"}
    assert assign_circuit_risers({"c-up"}, [BEST], placed=OTHER) == {"c-up": "riser-other"}
    assert assign_circuit_risers({"c-up"}, []) == {}


def test_one_panel_house_routes_upper_floor_through_the_first_candidate():
    svc = one_panel()
    result = svc.routing_run()
    up, home = route_of(svc, "c-up"), route_of(svc, "c-home")
    assert result.data.validation.valid
    assert up.riser_id == "riser-best" and home.riser_id is None
    climb = [s for s in up.segments if s.start.z < 3.0 < s.end.z or s.end.z < 3.0 < s.start.z]
    assert climb and {(s.start.x, s.start.y) for s in climb} == {(3.5, 5.5)}
    assert [r.riser_id for r in latest(svc).risers] == ["riser-best"]
    assert (ErrorCode.RISER_UNCONFIRMED.value, "riser-best") in codes(svc)
    assert not svc.routing_run().data.saved  # chạy lại: không đổi


def test_no_candidate_leaves_only_the_crossing_circuit_unrouted():
    svc = one_panel(candidates=())
    result = svc.routing_run()
    assert {r.owner_id for r in latest(svc).routes} == {"c-home"}
    [issue] = [i for i in result.data.validation.issues if i.entity_id == "c-up"]
    assert issue.code == ErrorCode.NO_ROUTE.value and issue.severity == "error"


def test_engineer_changes_and_locks_the_circuit_riser():
    svc = one_panel()
    svc.routing_run()
    svc.modify(1, [set_op("c-up", "riser_id", "riser-other")], "engineer")
    route = route_of(svc, "c-up")
    assert route.riser_id == "riser-other" and route.meta.locked_fields == ["riser_id"]
    assert [r.riser_id for r in latest(svc).risers] == ["riser-other"]
    assert ErrorCode.RISER_UNCONFIRMED.value not in [c for c, _ in codes(svc)]
    svc.routing_run()
    assert route_of(svc, "c-up").riser_id == "riser-other"  # khóa sống qua lượt chạy lại
    # sửa thứ tự thiết bị không làm mất trục
    version = int(svc.latest()["version"])
    svc.modify(version, [set_op("c-up", "stops", ["dev-up-1", "dev-up-0"])], "engineer")
    route = route_of(svc, "c-up")
    assert route.riser_id == "riser-other" and route.stops == ["dev-up-1", "dev-up-0"]
    with pytest.raises(ValueError, match="khác tầng"):
        svc.modify(version + 1, [set_op("c-home", "riser_id", "riser-best")], "engineer")
    with pytest.raises(LockConflict):
        svc.modify(version + 1, [set_op("c-up", "riser_id", "riser-best")], "agent")


def test_two_circuits_keep_their_own_risers():
    svc = one_panel(circuits=(HOME, circuit("c-a", ["dev-up-0"]), circuit("c-b", ["dev-up-1"])))
    svc.routing_run()
    svc.modify(1, [set_op("c-a", "riser_id", "riser-other")], "engineer")
    assert {o: route_of(svc, o).riser_id for o in ("c-home", "c-a", "c-b")} == {
        "c-home": None,
        "c-a": "riser-other",
        "c-b": "riser-best",
    }
    assert svc.latest()["validation"]["valid"]


@pytest.mark.parametrize("candidates", [(BEST, OTHER), ()])
def test_place_riser_moves_crossing_circuits(candidates):
    svc = one_panel(candidates=candidates)
    svc.routing_run()
    tried = place(svc, 1.0, 5.0, dry_run=True)
    assert tried.check.fits and (tried.check.current_feeder_length_m is None) == (not candidates)
    assert place(svc, 1.0, 5.0).saved
    [placed] = latest(svc).risers
    route = route_of(svc, "c-up")
    assert placed.kind == "engineer" and route.riser_id == placed.riser_id
    assert route.meta.locked_fields == ["riser_id"]
    assert route.length_total_m == tried.check.feeder_length_m
    assert not route_of(svc, "c-home").meta.locked_fields
    assert svc.latest()["validation"]["valid"]
    svc.routing_run()
    assert route_of(svc, "c-up").riser_id == placed.riser_id
    with pytest.raises(LockConflict):
        version = int(svc.latest()["version"])
        svc.place_riser(PlaceRiserInput(x_m=1.0, y_m=5.0, expected_version=version), "agent")


def test_place_riser_keeps_locked_stops():
    svc = one_panel()
    svc.routing_run()
    stops = list(reversed(route_of(svc, "c-home").stops))
    svc.modify(1, [set_op("c-home", "stops", stops)], "engineer")
    place(svc, 1.0, 5.0)
    home = route_of(svc, "c-home")
    assert home.stops == stops and home.meta.locked_fields == ["stops"]
    assert home.meta.origin == "engineer"


def test_candidates_must_reach_storeys_supplied_from_another_storey():
    base = replace(BASE, panels=[MAIN])
    plain, _ = list_riser_candidates(base, PARAMS, RULES, None)
    reach, _ = list_riser_candidates(base, PARAMS, RULES, None, {T1, T2, "T9"})
    key = "uncovered_panel_storeys"
    assert {c.score_breakdown[key] for c in plain} <= {0.0}
    assert {c.score_breakdown[key] for c in reach} <= {1.0}  # T9: không trục nào tới
    assert len(plain) == len(reach)


def test_form_offers_riser_only_for_crossing_circuits():
    svc = one_panel()
    svc.routing_run()

    class Plan:
        circuits, feeders, panels = [HOME, CROSS], FEEDERS[:1], [MAIN]

    forms = RoutingForms(latest(svc), 1, Plan(), DEVICES)  # type: ignore[arg-type]
    up, home = (forms.form("route", c, {}) for c in ("c-up", "c-home"))
    assert [f.key for f in up.fields] == ["riser_id", "stops", "via_points"]
    assert up.values["riser_id"] == "riser-best"
    assert [f.key for f in home.fields] == ["stops", "via_points"]
