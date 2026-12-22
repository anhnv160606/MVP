"""M04 — bảng hỏi qua chat: ``questionnaire_get_template``, ``questionnaire_save_draft`` qua client MCP.

Fake Supabase, phiếu khảo sát thật của migration, nhà mẫu ``Ifc4_SampleHouse.ifc``. Host chỉ lưu nháp
(``questionnaire_drafts``); kỹ sư nộp ở Workbench (``POST /questionnaire/submit``).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from contracts.questionnaire import Prefill
from mcp_server.server import build_adapter, create_server
from tests.support.mcp_harness import (
    BEDROOM,
    LIVING,
    M04_TOOLS,
    SURVEY_ANSWERS,
    create_project,
    full_playbook_backend,
    run_client,
)
from tools.phase0.questionnaire_drafts import answer_map, host_view
from workflow.host_tools import HostTools

COUNT = "P.dieu_hoa_so_luong"  # integer 0..6, theo phòng
CAPACITY = "P.dieu_hoa_cong_suat"  # choice, chỉ hiện khi COUNT > 0 cùng phòng


@pytest.fixture
def world(tmp_path):
    settings, client, backend = full_playbook_backend(tmp_path)
    api = TestClient(create_app(settings, backend=backend))
    api.__enter__()
    pid = create_project(settings, backend, name="mcp-m04")
    tools = HostTools(backend, settings)
    yield SimpleNamespace(
        api=api,
        client=client,
        pid=pid,
        tools=tools,
        server=create_server(build_adapter(settings, tools=tools)),
    )
    api.__exit__(None, None, None)


def call(world, *steps):
    async def scenario(client):
        results = []
        for name, arguments in steps:
            result = await client.call_tool(name, arguments)
            results.append((result.structured_content, result.is_error))
        return results

    return run_client(world.server, scenario)


def template(world, **kwargs):
    ((result, error),) = call(
        world, ("questionnaire_get_template", {"project_id": world.pid, **kwargs})
    )
    assert not error, result
    return result


def save(world, answers):
    ((result, error),) = call(
        world, ("questionnaire_save_draft", {"project_id": world.pid, "answers": answers})
    )
    return result, error


def keys(result):
    return {(e["question_id"], e["scope_id"]) for e in result["data"]["entries"]}


def test_template_pages_pending_items_with_question_definitions(world):
    first = template(world, limit=10)
    data, page = first["data"], first["page"]
    assert page["offset"] == 0 and page["limit"] == 10 and page["next_offset"] == 10
    assert page["total"] == data["counts"]["pending"] > 10
    assert len(data["entries"]) == 10
    # Định nghĩa câu hỏi chỉ của các dòng trên trang, mỗi câu một lần.
    assert {q["question_id"] for q in data["questions"]} == {
        e["question_id"] for e in data["entries"]
    }
    phases = next(q for q in data["questions"] if q["question_id"] == "supply.phases")
    assert phases["answer_type"] == "choice" and [c["value"] for c in phases["choices"]] == [
        "1",
        "3",
    ]
    rest = template(world, offset=10, limit=200)
    assert not keys(first) & keys(rest)
    assert len(keys(first) | keys(rest)) == page["total"]
    assert rest["page"]["next_offset"] is None
    room = next(e for e in rest["data"]["entries"] if e["scope_id"] == BEDROOM)
    assert room["room"]  # nhãn "<tầng> · <phòng>" để host hỏi kỹ sư


def test_items_filled_from_ifc_are_hidden_and_inferred_ones_are_suggestions(world):
    survey = world.tools._survey(world.pid)
    base = survey["template"]
    inferred = [p for p in base.prefill if p.source == "inferred"]
    assert inferred  # nhà mẫu: tên công trình, số tầng… suy ra từ IFC, cần kỹ sư xác nhận
    filled = Prefill(
        question_id="supply.phases",
        scope_id=None,
        value="1",
        source="ifc",
        evidence=[],
        rule_ids=["R-test"],
        notes=[],
    )
    with_ifc = base.model_copy(update={"prefill": [*base.prefill, filled]})
    view, _page = host_view(
        with_ifc, survey["snapshot"], draft={}, submitted={}, draft_version=None, limit=200
    )
    found = {(e.question_id, e.scope_id): e for e in view.entries}
    assert ("supply.phases", None) not in found
    assert view.counts["prefilled_from_ifc"] == 1
    for p in inferred:
        entry = found[(p.question_id, p.scope_id)]
        assert entry.suggested_value == p.value
    assert view.counts["suggested"] == len(inferred)


def test_show_if_follows_draft_answers(world):
    assert (CAPACITY, BEDROOM) not in keys(template(world, limit=200))
    result, error = save(world, [{"question_id": COUNT, "scope_id": BEDROOM, "value": 1}])
    assert not error and result["data"]["saved"] == 1
    after = template(world, limit=200)
    assert (CAPACITY, BEDROOM) in keys(after)  # câu công suất hiện khi phòng có điều hòa
    assert (COUNT, BEDROOM) not in keys(after)  # đã trả lời → không hỏi lại
    answered = template(world, limit=200, include_answered=True)
    entry = next(
        e
        for e in answered["data"]["entries"]
        if (e["question_id"], e["scope_id"]) == (COUNT, BEDROOM)
    )
    assert entry["answered_value"] == 1 and entry["answered_from"] == "draft"
    assert after["data"]["draft_version"] == 1


def test_wrong_answers_are_rejected_one_by_one_and_valid_ones_saved(world):
    result, error = save(
        world,
        [
            {"question_id": "supply.phases", "scope_id": None, "value": "3"},
            {"question_id": "supply.earthing_system", "scope_id": None, "value": "IT"},
            {"question_id": COUNT, "scope_id": BEDROOM, "value": 99},
            {"question_id": COUNT, "scope_id": LIVING, "value": "hai"},
            {"question_id": COUNT, "scope_id": None, "value": 1},
            {"question_id": "supply.phases", "scope_id": BEDROOM, "value": "1"},
            {"question_id": "P.thiet_bi_khac", "scope_id": LIVING, "value": {"tu_lanh": 1}},
            {"question_id": "P.thiet_bi_khac", "scope_id": BEDROOM, "value": {"phi_thuyen": 1}},
            {"question_id": "status.1.1", "scope_id": None, "value": "Đã chốt"},
            {"question_id": "khong.co", "scope_id": None, "value": 1},
        ],
    )
    assert not error and result["status"] == "partial"
    data = result["data"]
    assert (data["saved"], data["rejected"], data["answers_in_draft"]) == (2, 8, 2)
    rejected = {(i["entity_id"], i["data"]["scope_id"]) for i in result["issues"]}
    assert rejected == {
        ("supply.earthing_system", None),
        (COUNT, BEDROOM),
        (COUNT, LIVING),
        (COUNT, None),
        ("supply.phases", BEDROOM),
        ("P.thiet_bi_khac", BEDROOM),
        ("status.1.1", None),
        ("khong.co", None),
    }
    assert all(i["code"] == "INVALID_TOOL_CALL" for i in result["issues"])
    draft = world.client.tables["questionnaire_drafts"][0]
    assert answer_map(draft["answers"]) == {
        ("supply.phases", None): "3",
        ("P.thiet_bi_khac", LIVING): {"tu_lanh": 1},
    }
    assert {a["source"] for a in draft["answers"]} == {"agent"}
    assert data["review_url"].endswith(f"?project={world.pid}&stage=questionnaire")


def test_all_wrong_answers_save_nothing(world):
    result, error = save(world, [{"question_id": COUNT, "scope_id": BEDROOM, "value": -1}])
    assert error and result["status"] == "error"
    assert not world.client.tables.get("questionnaire_drafts")


def test_null_value_removes_an_answer_and_merge_keeps_the_rest(world):
    save(
        world,
        [
            {"question_id": "supply.phases", "value": "1"},
            {"question_id": COUNT, "scope_id": BEDROOM, "value": 2},
        ],
    )
    result, _ = save(world, [{"question_id": COUNT, "scope_id": BEDROOM, "value": None}])
    assert (result["data"]["removed"], result["data"]["answers_in_draft"]) == (1, 1)
    assert result["data"]["draft_version"] == 2
    draft = world.client.tables["questionnaire_drafts"][0]
    assert answer_map(draft["answers"]) == {("supply.phases", None): "1"}


def test_host_cannot_submit_and_engineer_submission_makes_the_draft_old(world):
    async def listing(client):
        return {tool.name for tool in (await client.list_tools()).tools}

    names = run_client(world.server, listing)
    assert M04_TOOLS <= names
    assert not any("submit" in name and name != "stage_submit" for name in names)
    save(world, [{"question_id": "supply.phases", "value": "3"}])
    assert not world.client.tables.get("questionnaire_revisions")  # nháp không phải bài nộp
    status = call(world, ("pipeline_get_status", {"project_id": world.pid}))[0][0]
    questionnaire = next(s for s in status["data"]["stages"] if s["stage"] == "questionnaire")
    assert questionnaire["status"] == "not_started"

    model_revision = template(world)["data"]["model_revision"]
    shown = world.api.get(
        f"/projects/{world.pid}/questionnaire/draft", params={"model_revision": model_revision}
    ).json()
    assert shown["current"] and answer_map(shown["data"]["answers"]) == {
        ("supply.phases", None): "3"
    }
    other_model = world.api.get(
        f"/projects/{world.pid}/questionnaire/draft", params={"model_revision": "khac"}
    ).json()
    assert other_model["current"] is False

    submitted = world.api.post(
        f"/projects/{world.pid}/questionnaire/submit",
        json={
            "model_revision": model_revision,
            "expected_revision": None,
            "answers": SURVEY_ANSWERS,
        },
    )
    assert submitted.status_code == 200, submitted.text
    after = world.api.get(
        f"/projects/{world.pid}/questionnaire/draft", params={"model_revision": model_revision}
    ).json()
    assert after["current"] is False  # đã nộp: Workbench không nạp nháp cũ
    view = template(world, limit=200, include_answered=True)["data"]
    assert view["current_revision"] == 1 and view["draft_version"] is None
    phases = next(e for e in view["entries"] if e["question_id"] == "supply.phases")
    assert (phases["answered_value"], phases["answered_from"]) == ("1", "submitted")
    # Lần lưu sau khi nộp bắt đầu nháp mới (không mang câu của nháp cũ).
    result, _ = save(world, [{"question_id": COUNT, "scope_id": BEDROOM, "value": 2}])
    assert result["data"]["answers_in_draft"] == 1
    assert "stale" in result["data"]["next_step"]


def test_unknown_project_is_an_error_with_next_step(world):
    ((result, error),) = call(
        world,
        ("questionnaire_get_template", {"project_id": "00000000-0000-0000-0000-000000000000"}),
    )
    assert error and result["issues"][0]["code"] == "INVALID_TOOL_CALL"
    assert "project_list" in result["issues"][0]["message"]
