"""M40 — chốt khóa sau khi AI sửa: tự chỉnh không khóa, kỹ sư yêu cầu thì thành khóa của kỹ sư."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from contracts.changes import EditRequest
from contracts.common import Stage
from tools.registry import is_forbidden_agent_tool
from workflow.agent_locks import settle_agent_locks


def route(stops, locked=(), mine=(), origin="agent"):
    meta = {"origin": origin, "locked_fields": list(locked), "agent_locked_fields": list(mine)}
    return {"routes": [{"route_id": "r1", "stops": stops, "riser_id": "t1", "meta": meta}]}


def meta_of(payload):
    meta = payload["routes"][0]["meta"]
    return meta["locked_fields"], meta["agent_locked_fields"], meta["origin"]


def test_own_adjustment_leaves_no_new_lock_but_keeps_older_ones():
    before = route(["a", "b"], ["via_points"], ["via_points"])
    after = route(["b", "a"], ["stops", "via_points"], ["stops", "via_points"])
    settled = settle_agent_locks(Stage.ROUTING, before, after, "own_initiative")
    assert meta_of(settled) == (["via_points"], ["via_points"], "agent")
    assert settled["routes"][0]["stops"] == ["b", "a"]
    assert after["routes"][0]["meta"]["locked_fields"] == [
        "stops",
        "via_points",
    ]  # không sửa đầu vào


def test_requested_edit_becomes_an_engineer_lock():
    after = route(["b", "a"], ["stops"], ["stops"])
    for before in (None, route(["a", "b"]), route(["a", "b"], ["stops"], ["stops"])):
        settled = settle_agent_locks(Stage.ROUTING, before, after, "engineer_request")
        assert meta_of(settled) == (["stops"], [], "engineer")
    untouched = settle_agent_locks(Stage.ROUTING, after, after, "engineer_request")
    assert meta_of(untouched) == (["stops"], ["stops"], "agent")  # phần tử không đụng tới


@pytest.mark.parametrize("basis", ["own_initiative", "engineer_request"])
def test_a_riser_the_agent_chose_is_held_but_never_counts_as_confirmed(basis):
    after = route(["a"], ["riser_id"], ["riser_id"])
    settled = settle_agent_locks(Stage.ROUTING, route(["a"]), after, basis)
    assert meta_of(settled) == (["riser_id"], ["riser_id"], "agent")


def test_engineer_locks_stay_as_they_are():
    after = route(["a"], ["stops", "via_points"], ["via_points"], "engineer")
    settled = settle_agent_locks(Stage.ROUTING, route(["a"]), after, "own_initiative")
    assert meta_of(settled) == (["stops"], [], "engineer")


def test_a_request_needs_the_words_of_the_engineer():
    with pytest.raises(ValidationError, match="request_quote"):
        EditRequest(basis="engineer_request")
    with pytest.raises(ValidationError):
        EditRequest(basis="engineer_request", request_quote="   ")
    assert EditRequest(basis="engineer_request", request_message_id="m1").request_quote is None
    assert EditRequest().basis == "own_initiative"


def test_final_approval_names_can_never_be_agent_tools():
    assert all(map(is_forbidden_agent_tool, ("design_finalize", "finalize", "project_finalize")))
