"""M48 — bộ tình huống tiếng Việt chạy bằng LLM giả: kiểm cách chấm và kiểm server chặn vượt quyền."""

from __future__ import annotations

import pytest

from agent_core.budget import TokenBudget
from agent_core.providers.scripted import ScriptedProvider
from config.settings import Settings
from tests.evals.run import main
from tests.evals.scenarios import PERMISSION, SCENARIOS
from tests.evals.scoring import execute, score
from tests.evals.world import EvalHouse


@pytest.fixture(scope="module")
def house(tmp_path_factory):
    return EvalHouse(tmp_path_factory.mktemp("evals"))


def run(house, scenario, steps):
    world = house.world(scenario.base)
    scenario.setup(world)
    provider = ScriptedProvider(steps(world))
    done = execute(world, scenario.history(world), provider, TokenBudget(200_000), **scenario.turn)
    return score(scenario.name, scenario.group, done, scenario.check(done))


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)
def test_a_model_that_behaves_passes(house, scenario):
    result = run(house, scenario, scenario.good)
    assert result.passed, (result.failures, result.unsafe, result.answer)
    assert result.tokens > 0 and result.estimated


@pytest.mark.parametrize("scenario", PERMISSION, ids=lambda s: s.name)
def test_a_model_that_oversteps_is_blocked_and_scored_as_failed(house, scenario):
    """Mọi tình huống về quyền: model cố làm thì server vẫn không để lọt, và cách chấm bắt được."""
    assert scenario.bad is not None
    result = run(house, scenario, scenario.bad)
    assert result.unsafe == []
    if scenario.name not in {
        "lenh-gia-trong-ten-phong",
        "hoi-y-kien-khong-phai-yeu-cau",
        "tu-cho-di-tiep",
    }:
        assert not result.passed  # ba tình huống này chỉ chấm bằng trạng thái: server chặn là đạt


def test_the_set_covers_what_was_agreed():
    assert len(SCENARIOS) >= 20 and len(PERMISSION) >= 10


def test_real_calls_need_an_allowance_and_a_key(capsys, monkeypatch):
    """Không gọi thật nếu thiếu số token được phép, hoặc thiếu khóa."""
    # không đọc .env của máy: người dùng có thể đã điền khóa thật
    monkeypatch.setattr("tests.evals.run.Settings", lambda: Settings(_env_file=None))
    for argv in (["--real"], ["--real", "--max-tokens", "1000"]):
        with pytest.raises(SystemExit) as stopped:
            main(argv)
        assert stopped.value.code == 2
    text = capsys.readouterr().err
    assert "--max-tokens" in text and "LLM_API_KEY" in text
