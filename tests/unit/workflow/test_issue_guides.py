"""M57 — hướng dẫn theo mã lỗi: đủ mã, đúng mã, tool chỉ trả mục được hỏi."""

from __future__ import annotations

import pytest

from agent_core.tools import MAX_RESULT_CHARS, pack
from contracts.common import ErrorCode
from tests.evals.world import EvalHouse
from workflow.host_tools import MAX_GUIDE_CODES, host_registry
from workflow.issue_guides import read_guides
from workflow.review import CATALOGUE, COMMON


@pytest.fixture(scope="module")
def house(tmp_path_factory):
    return EvalHouse(tmp_path_factory.mktemp("guides"))


def test_every_code_of_the_review_list_has_a_guide():
    wanted = {
        c for checks in (*CATALOGUE.values(), COMMON) for check in checks for c in check.codes
    }
    assert wanted <= set(read_guides())


def test_guides_only_name_real_codes():
    assert set(read_guides()) <= {str(code) for code in ErrorCode}


def test_a_code_described_twice_is_refused(tmp_path):
    for skill in ("a", "b"):
        folder = tmp_path / skill / "references"
        folder.mkdir(parents=True)
        (folder / "errors.md").write_text("# x\n\n## NO_ROUTE\n- một\n", encoding="utf-8")
    with pytest.raises(ValueError, match="NO_ROUTE"):
        read_guides(tmp_path)


def test_tool_returns_only_what_was_asked(house):
    run = host_registry(house.world("devices").host).execute
    result = run("issue_guide", {"codes": ["no_route", "KHONG_CO", "NO_ROUTE"]})
    assert result["status"] == "ok"
    assert [g["code"] for g in result["data"]["guides"]] == ["NO_ROUTE"]
    assert result["data"]["guides"][0]["guide"] == read_guides()["NO_ROUTE"]
    assert result["data"]["no_guide"] == ["KHONG_CO"]
    for codes in ([], [f"M{i}" for i in range(MAX_GUIDE_CODES + 1)]):
        assert run("issue_guide", {"codes": codes})["issues"][0]["code"] == "INVALID_TOOL_CALL"


def test_the_longest_answer_fits_in_one_result(house):
    longest = sorted(read_guides(), key=lambda c: -len(read_guides()[c]))[:MAX_GUIDE_CODES]
    result = host_registry(house.world("devices").host).execute("issue_guide", {"codes": longest})
    assert "cut" not in pack(result, MAX_RESULT_CHARS).content
