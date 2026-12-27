"""M56 — cảnh báo mới sinh ra trong lượt được báo kỹ sư một lần, không gửi model sửa."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from agent_core.context import NUDGE
from agent_core.new_warnings import FIND_TEXT, SHOWN, NewWarnings, named_in_reviews
from agent_core.providers.scripted import Step
from contracts.agent import ChatMessage
from contracts.common import Severity, Stage
from tests.evals.world import EvalHouse
from tests.support.agent import Heard, said
from tests.unit.agent_core.test_loop import rename_outlet
from workflow.proposals import design_of
from workflow.review import MEASURED, measure

MARK = "cảnh báo mới so với lúc mở lượt"


def warn(code="ROUTE_DETOUR", entity="c1", message=None, kind="circuit", settled=False):
    text = message or f"Tuyến {entity} đi vòng"
    return {
        "code": code,
        "entity_type": kind,
        "entity_id": entity,
        "message": text,
        "settled": settled,
    }


def seen(measured=(), stored=()):
    return {"stored": {"routing": list(stored)}, "measured": {"routing": list(measured)}}


def told(before, now, named=frozenset(), labels=None):
    found = NewWarnings()
    found.check(before)
    found.check(now)
    return found.for_engineer(set(named), labels or {})


def test_only_what_was_not_there_before():
    old = warn(entity="cũ")
    text = told(seen([old]), seen([warn(entity="cũ", message="Tuyến cũ dài hơn"), warn()]))
    assert text == f"Có 1 {MARK}: Tuyến c1 đi vòng." + FIND_TEXT
    assert told(seen([old]), seen([old])) == ""


def test_stored_warnings_do_not_offer_a_search():
    row = warn("SELECTIVITY_NOT_MET", "t1", "CB tổng chưa chọn lọc", "panel")
    assert told(seen(), seen((), [row]), labels={"t1": "Tủ T1"}) == (
        f"Có 1 {MARK}: Tủ T1: CB tổng chưa chọn lọc."
    )


def test_long_lists_are_cut_and_counted():
    text = told(seen(), seen([warn(entity=f"c{n}") for n in range(SHOWN + 2)]))
    assert text.startswith(f"Có {SHOWN + 2} ") and "và 2 mục nữa" in text
    assert text.count("đi vòng") == SHOWN


def test_kept_waiting_and_reviewed_are_left_out():
    assert told(seen(), seen([warn(settled=True)])) == ""
    assert told(seen(), seen([warn()]), {("ROUTE_DETOUR", "c1")}) == ""
    assert "c2" in told(seen(), seen([warn(), warn(entity="c2")]), {("ROUTE_DETOUR", "c1")})


def test_containments_are_only_counted():
    def ducts(*names):
        return seen((), [warn("CONTAINMENT_OVERFILL", n, kind="containment") for n in names])

    assert told(ducts("a"), ducts("b")) == ""
    assert "tăng từ 1 lên 3" in told(ducts("a"), ducts("b", "c", "d"))
    assert told(ducts("a"), ducts("b", "c"), {("CONTAINMENT_OVERFILL", "z")}) == ""


def test_a_failed_first_measure_does_not_blame_the_turn():
    assert told({"stored": {}, "measured": {}}, seen([warn()], [warn("X")])) == ""


def test_review_results_name_what_they_showed():
    body = {"data": {"items": [{"issues": [{"code": "A", "entity_id": "1"}, "chuỗi cũ"]}, {}]}}

    def result(content, ok=True, name="design_review"):
        return ChatMessage(role="tool", content=content, tool_name=name, ok=ok)

    good = json.dumps(body)
    assert named_in_reviews([result(good)]) == {("A", "1")}
    for other in (result(good, ok=False), result(good, name="x"), result("hỏng"), result("[]")):
        assert named_in_reviews([other]) == set()


# --- trong một lượt thật ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def house(tmp_path_factory):
    return EvalHouse(tmp_path_factory.mktemp("warnings"))


@pytest.fixture
def world(house):
    return house.world("designed")


def warnings_by_edit(world, monkeypatch, before, after):
    """Cảnh báo đọc được trước và sau khi thiết bị bị sửa."""
    start, reads = world.draft()["version"], []

    def read(_project_id):
        reads.append(world.draft()["version"])
        return before if reads[-1] == start else after

    monkeypatch.setattr(world.host, "draft_warnings", read)
    return reads


def warned(heard):
    return [m.content for m in heard.messages if m.role == "assistant" and MARK in m.content]


def test_a_new_warning_is_told_once_and_never_sent_to_the_model(world, monkeypatch):
    warnings_by_edit(world, monkeypatch, seen(), seen([warn()]))
    ask, steps = rename_outlet(world)
    outcome, heard, provider = world.run(steps, world.turn(said(ask)))
    assert provider.finished and outcome.status == "done"
    assert warned(heard) == [heard.messages[-1].content] and outcome.text.count(MARK) == 1
    assert not any(m.content.startswith(NUDGE) for m in heard.messages)


def test_nothing_new_adds_no_sentence(world, monkeypatch):
    warnings_by_edit(world, monkeypatch, seen([warn()]), seen([warn()]))
    ask, steps = rename_outlet(world)
    outcome, heard, _ = world.run(steps, world.turn(said(ask)))
    assert warned(heard) == [] and outcome.text == steps[-1].text


def test_a_turn_that_only_reads_measures_nothing(world, monkeypatch):
    reads = warnings_by_edit(world, monkeypatch, seen(), seen([warn()]))
    steps = [Step(calls=[("design_changes", {})]), Step(text="Chưa ai sửa gì.")]
    world.run(steps, world.turn(said("Có gì đổi không?")))
    assert reads == []


def test_stop_button_reports_nothing(world, monkeypatch):
    warnings_by_edit(world, monkeypatch, seen(), seen([warn()]))
    ask, steps = rename_outlet(world)
    turn = world.turn(said(ask))

    class Press(Heard):
        async def message(self, message):
            await super().message(message)
            if message.tool_name == "placement_modify_draft":
                turn.cancel.set()

    outcome, heard, _ = world.run(steps[:2], turn, Press())
    assert outcome.status == "cancelled" and MARK not in outcome.text and warned(heard) == []


def test_a_turn_cut_short_still_reports(world, monkeypatch):
    warnings_by_edit(world, monkeypatch, seen(), seen([warn()]))
    ask, steps = rename_outlet(world)
    outcome, heard, _ = world.run(steps[:2], world.turn(said(ask)), max_rounds=2)
    assert outcome.status == "limit" and warned(heard) == [outcome.text]


def test_a_broken_read_does_not_break_the_turn(world, monkeypatch):
    def broken(_project_id):
        raise RuntimeError("mất kết nối")

    monkeypatch.setattr(world.host, "draft_warnings", broken)
    ask, steps = rename_outlet(world)
    outcome, heard, _ = world.run(steps, world.turn(said(ask)))
    assert outcome.status == "done" and outcome.text == steps[-1].text and warned(heard) == []


def test_what_the_review_of_this_turn_showed_is_not_repeated(world, monkeypatch):
    warnings_by_edit(world, monkeypatch, seen(), seen([warn()]))
    monkeypatch.setattr(
        "agent_core.loop.named_in_reviews", lambda messages: {("ROUTE_DETOUR", "c1")}
    )
    ask, steps = rename_outlet(world)
    _outcome, heard, _ = world.run(steps, world.turn(said(ask)))
    assert warned(heard) == []


# --- đọc từ bản nháp thật --------------------------------------------------------------------------


def test_host_reads_both_sources_of_every_stage(world):
    found = world.host.draft_warnings(world.project_id)
    assert set(found["stored"]) == {"devices", "panels", "routing", "sizing"}
    assert set(found["measured"]) == {str(s) for s in MEASURED}
    for stage, rows in found["stored"].items():
        issues = world.draft(stage)["validation"]["issues"]
        assert len(rows) == sum(i["severity"] == Severity.WARNING for i in issues)
    assert {r["code"] for rows in found["measured"].values() for r in rows} <= set(
        map(str, MEASURED.values())
    )


def test_a_situation_the_engineer_kept_is_settled(world, monkeypatch):
    advisor = world.host.orchestrator.advisor
    real = advisor.limits
    # ngưỡng thấp tới mức tuyến nào cũng "đi vòng"
    monkeypatch.setattr(
        advisor, "limits", lambda rows: replace(real(rows), detour_ratio=0.0, min_cable_m=-1e6)
    )
    rows = world.host.draft_warnings(world.project_id)["measured"]["routing"]
    assert rows and not any(r["settled"] for r in rows)

    drafts = {s: world.draft(str(s)) for s in (Stage.DEVICES, Stage.PANELS, Stage.ROUTING)}
    problem = next(
        p
        for p in measure(design_of(drafts), advisor.limits(drafts))
        if p.issue.code == "ROUTE_DETOUR"
    )

    class Card:
        situation_hash, status = problem.situation_hash, "kept"

    monkeypatch.setattr(advisor.store, "proposals", lambda *_a: [Card()])
    rows = world.host.draft_warnings(world.project_id)["measured"]["routing"]
    assert [r["entity_id"] for r in rows if r["settled"]] == [problem.circuit_id]


def test_missing_thresholds_leave_the_stored_warnings(world, monkeypatch):
    def missing(_rows):
        raise RuntimeError("playbook thiếu ngưỡng")

    monkeypatch.setattr(world.host.orchestrator.advisor, "limits", missing)
    found = world.host.draft_warnings(world.project_id)
    assert found["measured"] == {} and found["stored"]


def test_a_lone_main_panel_is_not_a_designed_stage(house):
    world = house.world("devices")
    world.place_main()
    found = world.host.draft_warnings(world.project_id)
    assert set(found["stored"]) == {"devices"} and found["measured"] == {}
