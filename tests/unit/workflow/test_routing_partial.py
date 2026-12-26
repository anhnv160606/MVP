"""M36 — đi lại từng tuyến: ``engines/routing/partial.py``, ``RoutingDraftService.routing_reconcile()``.

Mô hình 2 tầng giả lập của ``test_routing_run``; tham số chỉ là giá trị test.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from contracts.common import ErrorCode
from engines.routing.partial import OFF_GRAPH, OWN_INPUT, kept_points
from engines.routing.router import path_on_graph
from tests.unit.engines.test_routing_graph import p
from tests.unit.workflow.test_routing_circuit_risers import set_op
from tests.unit.workflow.test_routing_run import (
    BASE,
    BEST,
    FEEDERS,
    MAIN,
    OTHER,
    UPPER,
    circuit,
    latest,
    place,
    service,
)

LIGHT = next(d for d in BASE.devices if d.device_id == "dev-light")
OUTLET = next(d for d in BASE.devices if d.device_id == "dev-outlet")
CIRCUITS = [circuit("c-light", ["dev-light"]), circuit("c-outlet", ["dev-outlet"])]


def scene(**kw):
    svc = service(**kw)
    svc.tools.circuits = list(CIRCUITS)
    svc.routing_run()
    return svc


def update(svc, *, devices=None, panels=None, circuits=None, feeders=None) -> None:
    """Nguồn phía trên có version mới, như khi kỹ sư vừa sửa devices hoặc panels."""
    tools = svc.tools
    tools.devices = list(devices if devices is not None else tools.devices)
    tools.panels = list(panels if panels is not None else tools.panels)
    tools.circuits = list(circuits if circuits is not None else tools.circuits)
    tools.feeders = list(feeders if feeders is not None else tools.feeders)
    tag = str(len(svc.revisions.rows))
    tools.model = replace(
        tools.model, devices=tools.devices, panels=tools.panels, layer_hashes={"devices": tag}
    )


def moved(device, dx: float, dy: float = 0.0):
    at = device.position_m
    return device.model_copy(update={"position_m": p(at.x + dx, at.y + dy, at.z)})


def lines(svc) -> dict[str, list]:
    keep = {"start", "end", "zone", "length_m"}
    return {
        r.owner_id: [s.model_dump(include=keep) for s in r.segments] for r in latest(svc).routes
    }


def statuses(report) -> dict[str, str]:
    return {e.entity_id: e.status for e in report.entities}


def test_moving_a_device_reroutes_only_its_circuit():
    svc = scene()
    before = lines(svc)
    update(svc, devices=[moved(LIGHT, -0.33, 0.17), OUTLET])
    saved, report = svc.routing_reconcile()
    after = lines(svc)
    assert saved.version == 2 and saved.validation.valid
    assert after["c-light"] != before["c-light"]
    assert {k: v for k, v in after.items() if k != "c-light"} == {
        k: v for k, v in before.items() if k != "c-light"
    }
    assert statuses(report) == {"c-light": "affected", "c-outlet": "unchanged", "f-t2": "unchanged"}
    assert next(e for e in report.entities if e.entity_id == "c-light").reason == OWN_INPUT


def test_rename_and_power_keep_every_route():
    svc = scene()
    before = latest(svc)
    update(
        svc,
        devices=[LIGHT.model_copy(update={"p_w": 99.0, "name": "Đèn mới"}), OUTLET],
        circuits=[
            c.model_copy(update={"name": c.name + "!", "p_demand_w": 77.0}) for c in CIRCUITS
        ],
        feeders=[f.model_copy(update={"p_demand_w": 88.0}) for f in FEEDERS],
    )
    _saved, report = svc.routing_reconcile()
    assert set(statuses(report).values()) == {"unchanged"}
    assert latest(svc).routes == before.routes


def test_moving_a_panel_reroutes_everything_in_and_out_of_it():
    svc = scene()
    before = lines(svc)
    location = MAIN.location.model_copy(update={"position_m": moved(MAIN_AT, 0.0, 0.6).position_m})
    update(svc, panels=[MAIN.model_copy(update={"location": location}), UPPER])
    _saved, report = svc.routing_reconcile()
    after = lines(svc)
    assert set(statuses(report).values()) == {"affected"}
    assert all(after[k] != before[k] for k in before)


class _At:
    """Vị trí tủ, có cùng thuộc tính ``position_m`` như thiết bị."""

    position_m = MAIN.location.position_m

    @staticmethod
    def model_copy(update):
        return type("Moved", (), update)


MAIN_AT = _At()


def test_moving_the_riser_changes_only_routes_through_it():
    svc = scene()
    before = lines(svc)
    assert place(svc, 1.0, 5.0).saved
    after = lines(svc)
    assert after["f-t2"] != before["f-t2"]
    assert {k: after[k] for k in ("c-light", "c-outlet")} == {
        k: before[k] for k in ("c-light", "c-outlet")
    }


def test_moving_a_panel_keeps_the_riser_in_use():
    """Ứng viên trục được xếp lại theo vị trí tủ; dời tủ không tự đổi trục."""
    svc = scene()
    assert [r.riser_id for r in latest(svc).risers] == ["riser-other"]
    svc.tools.candidates = [BEST, OTHER]
    location = MAIN.location.model_copy(update={"position_m": moved(MAIN_AT, 0.0, 0.6).position_m})
    update(svc, panels=[MAIN.model_copy(update={"location": location}), UPPER])
    svc.routing_reconcile()
    assert [r.riser_id for r in latest(svc).risers] == ["riser-other"]


def test_editing_one_circuit_keeps_the_others():
    svc = scene()
    before = lines(svc)
    via = {"x": 1.0, "y": 1.0, "z": 2.9}
    svc.modify(1, [set_op("c-light", "via_points", [via])], "engineer")
    after = lines(svc)
    assert after["c-light"] != before["c-light"]
    assert after["c-outlet"] == before["c-outlet"] and after["f-t2"] == before["f-t2"]


def test_no_route_does_not_drop_other_routes():
    svc = scene()
    before = lines(svc)
    update(svc, devices=[LIGHT.model_copy(update={"space_id": "phong-khong-co"}), OUTLET])
    saved, report = svc.routing_reconcile()
    assert statuses(report)["c-light"] == "removed"
    assert lines(svc) == {k: v for k, v in before.items() if k != "c-light"}
    [issue] = [i for i in report.issues if i.entity_id == "c-light"]
    assert issue.code == ErrorCode.NO_ROUTE.value and not saved.validation.valid
    # đưa thiết bị về phòng cũ: mạch có tuyến trở lại
    update(svc, devices=[LIGHT, OUTLET])
    saved, report = svc.routing_reconcile()
    assert statuses(report)["c-light"] == "new" and saved.validation.valid


def test_removed_circuit_loses_its_route_only():
    svc = scene()
    before = lines(svc)
    update(svc, circuits=[c for c in CIRCUITS if c.circuit_id == "c-outlet"])
    _saved, report = svc.routing_reconcile()
    assert statuses(report)["c-light"] == "removed"
    assert lines(svc) == {k: v for k, v in before.items() if k != "c-light"}


def test_same_input_gives_the_same_result_and_no_new_version():
    results = []
    for _ in range(2):
        svc = scene()
        update(svc, devices=[moved(LIGHT, -0.33, 0.17), OUTLET])
        svc.routing_reconcile()
        results.append(latest(svc).model_dump())
        saved, report = svc.routing_reconcile()
        assert saved.version == 2 and set(statuses(report).values()) == {"unchanged"}
    assert results[0] == results[1]


def test_kept_lines_do_not_pile_up():
    """Đường lưới chỉ lấy từ bản nháp nguồn: dời qua lại nhiều lần không làm đồ thị to dần."""
    svc = scene()
    sizes = []
    for step in range(6):
        update(svc, devices=[moved(LIGHT, 0.11 * (step % 2), 0.07 * (step % 2)), OUTLET])
        svc.routing_reconcile()
        sizes.append(len(kept_points(latest(svc).routes, {})))
    assert sizes[0::2] == [sizes[0]] * 3 and sizes[1::2] == [sizes[1]] * 3


def test_engineer_locks_survive_and_conflict_is_reported():
    svc = scene()
    svc.tools.circuits = [circuit("c-mix", ["dev-light", "dev-outlet"])]
    svc.routing_run()
    route = next(r for r in latest(svc).routes if r.owner_id == "c-mix")
    order = list(reversed(route.stops))
    svc.modify(int(svc.latest()["version"]), [set_op("c-mix", "stops", order)], "engineer")
    update(svc, devices=[moved(LIGHT, -0.33, 0.17), OUTLET])
    saved, _report = svc.routing_reconcile()
    route = next(r for r in latest(svc).routes if r.owner_id == "c-mix")
    assert route.stops == order and "stops" in route.meta.locked_fields and saved.validation.valid
    # bỏ một thiết bị khỏi mạch: thứ tự đã khóa không còn khớp → báo, không tự mở khóa
    update(svc, circuits=[circuit("c-mix", ["dev-light"])])
    saved, report = svc.routing_reconcile()
    assert ErrorCode.LOCK_CONFLICT.value in {i.code for i in report.issues}
    assert not saved.validation.valid


def test_route_that_left_the_graph_is_rerouted_with_a_reason(monkeypatch):
    svc = scene()
    before = lines(svc)
    real = path_on_graph
    monkeypatch.setattr(
        "engines.routing.partial.path_on_graph",
        lambda g, route: None if route.owner_id == "c-outlet" else real(g, route),
    )
    update(svc)
    _saved, report = svc.routing_reconcile()
    entity = next(e for e in report.entities if e.entity_id == "c-outlet")
    assert (entity.status, entity.reason) == ("affected", OFF_GRAPH)
    assert lines(svc).keys() == before.keys()


def test_path_on_graph_needs_every_edge():
    svc = scene()
    route = next(r for r in latest(svc).routes if r.owner_id == "c-light")
    graph = svc.tools.graph([], kept_points([route], {})).graph.copy()
    path = path_on_graph(graph, route)
    assert path and path[0] == tuple(route.segments[0].start.model_dump().values())
    graph.remove_edge(path[1], path[2])
    assert path_on_graph(graph, route) is None


@pytest.mark.parametrize("reconcile", [True, False])
def test_update_is_partial_and_run_again_is_full(reconcile, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from tests.unit.workflow.test_routing_run import FakeBackend
    from workflow.runtime_routing import RoutingRunner

    svc = scene()
    backend = FakeBackend(svc)
    model_revision = svc.source_refs.model_revision
    backend.base.runtime_state = lambda pid: {"project_id": pid, "model_revision": model_revision}
    backend.build = lambda state, rows: (svc.tools, svc)
    called = []
    monkeypatch.setattr(svc, "compute", lambda prev: called.append("full") or real(prev))
    real = type(svc).compute.__get__(svc)
    context = SimpleNamespace(project_id="proj-1", playbook_revision="a" * 64, reconcile=reconcile)
    outcome = asyncio.run(RoutingRunner(backend).run(context))
    assert called == ([] if reconcile else ["full"])
    assert ("report" in outcome.data) is reconcile
