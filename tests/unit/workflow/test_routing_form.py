"""M11 — form sửa tuyến và ống/máng (``tools/phase3/routing_form.py``), mô hình giả lập của M22."""

from __future__ import annotations

import pytest

from contracts.common import ErrorCode
from tests.unit.workflow.test_routing_run import CIRCUITS, FEEDERS, MAIN, UPPER, latest, service
from tools.phase3.routing_form import RoutingForms
from workflow.draft_history import draft_history


class Plan:
    circuits, feeders, panels = CIRCUITS, FEEDERS, [MAIN, UPPER]


@pytest.fixture
def svc():
    s = service()
    s.routing_run()
    return s


def forms(s) -> RoutingForms:
    return RoutingForms(latest(s), int(s.latest()["version"]), Plan(), s.tools.devices)  # type: ignore[arg-type]


def save(s, entity_id, value, entity_type="route"):
    op = {
        "op": "set",
        "entity_type": entity_type,
        "entity_id": entity_id,
        "path": "form",
        "value": value,
        "reason": "kỹ sư",
    }
    return s.modify(int(s.latest()["version"]), forms(s).operations([op]), "engineer")[0]


def route(s, owner):
    return next(r for r in latest(s).routes if r.owner_id == owner)


def test_feeder_form_offers_every_riser_candidate_and_can_change_twice(svc):
    form = forms(svc).form("route", "f-t2", {})
    assert [o.value for o in form.fields[0].options] == ["riser-other", "riser-best"]
    assert form.values == {"riser_id": "riser-other"}
    save(svc, "f-t2", {"riser_id": "riser-best"})
    output = save(svc, "f-t2", {"riser_id": "riser-other"})  # đổi lại trường chính mình đã khóa
    assert route(svc, "f-t2").riser_id == "riser-other"
    assert "riser_id" in route(svc, "f-t2").meta.locked_fields
    assert draft_history(svc.revisions.rows).undo_count == 2  # hoàn tác được từng lần sửa
    assert ErrorCode.LOCK_CONFLICT.value not in {i.code for i in output.validation.issues}
    with pytest.raises(ValueError):
        save(svc, "f-t2", {"riser_id": "khong-co"})


def test_reorder_stops_and_reject_missing_device(svc):
    order = list(reversed(route(svc, "c-mix").stops))
    save(svc, "c-mix", {"stops": order})
    assert route(svc, "c-mix").stops == order
    assert "stops" in route(svc, "c-mix").meta.locked_fields
    with pytest.raises(ValueError, match="giữ đủ"):
        save(svc, "c-mix", {"stops": order[:1]})


def test_via_point_without_z_takes_route_height_and_can_be_cleared(svc):
    before = route(svc, "c-mix")
    level = [s for s in before.segments if s.start.z == s.end.z]
    target = max(level, key=lambda s: s.length_m)
    point = {
        "x": (target.start.x + target.end.x) / 2,
        "y": (target.start.y + target.end.y) / 2,
        "z": None,
        "storey_id": target.storey_id,
    }
    save(svc, "c-mix", {"via_points": [point]})
    assert len(route(svc, "c-mix").via_points) == 1
    assert route(svc, "c-mix").via_points[0].z == pytest.approx(target.start.z, abs=0.5)
    output = save(svc, "c-mix", {"via_points": []})
    assert route(svc, "c-mix").via_points == []
    assert ErrorCode.LOCK_CONFLICT.value not in {i.code for i in output.validation.issues}
    with pytest.raises(ValueError, match="thiếu Y"):
        save(svc, "c-mix", {"via_points": [{"x": 1.0}]})


def test_containment_kind_and_no_adding_routes(svc):
    run = latest(svc).containments[0]
    save(svc, run.containment_id, {"kind": "trunking"}, "containment")
    after = {c.containment_id: c for c in latest(svc).containments}[run.containment_id]
    assert after.kind == "trunking" and after.meta.locked_fields == ["kind"]
    with pytest.raises(ValueError, match="mạch"):
        forms(svc).form("route", None, {})
