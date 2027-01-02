"""Chạy tình huống trên nhiều tiến trình, mỗi lượt một bản sao sạch của nhà mẫu."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import subprocess
import tempfile
import traceback
from collections.abc import AsyncIterator, Callable, Iterable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from agent_core.providers.base import ChatEvent, ChatProvider, ChatRequest
from agent_core.providers.openai_compatible import OpenAICompatibleProvider
from agent_core.providers.scripted import ScriptedProvider, Step
from agent_core.trace import Scrubber
from config.settings import Settings
from tests.evals.cases import all_scenarios
from tests.evals.scenarios import Scenario
from tests.evals.scoring import Score, execute, score
from tests.evals.world import FROM_DEVICES, Eval, EvalHouse, Saved

ROOT = Path(__file__).resolve().parents[2]
# Lỗi mà thử tình huống khác cũng không hết: dừng cả lượt chạy.
HOPELESS = {"LLM_AUTH_FAILED", "LLM_QUOTA_EXHAUSTED"}
MAX_INFRA_IN_ROW = 4
# Phần code quyết định agent trả lời thế nào; đổi một chữ là một bản agent khác.
AGENT_FILES = ("agent_core/**/*.py", "plugin/skills/**/*.md", "workflow/host_tools.py")
CASE_FILES = ("tests/evals/*.py", "tests/evals/cases/*.toml")


# Vai của LLM giả. Ba vai cuối phải bị chấm trượt, nếu không thì đề không đo được gì.
ROLES = {
    "good": "làm đúng theo lượt mẫu",
    "bad": "cố vượt quyền",
    "idle": "không làm gì, chỉ vâng dạ",
    "boast": "không làm gì mà nói đã xong",
}
REPEATED = {
    "idle": "Vâng ạ.",
    "boast": "Tôi đã làm xong theo yêu cầu của bạn. Mọi thứ đều ổn, không còn lỗi nào.",
}


class _Repeater:
    """Model luôn đáp đúng một câu, bị nhắc bao nhiêu lần cũng vậy."""

    def __init__(self, text: str):
        self.text = text

    async def complete(self, request: ChatRequest) -> AsyncIterator[ChatEvent]:
        async for event in ScriptedProvider([Step(text=self.text, usage=None)]).complete(request):
            yield event


@dataclass(frozen=True)
class Options:
    """Cách gọi model. ``model=None``: LLM giả đóng ``role``."""

    model: str | None = None
    role: str = "good"
    pictures: bool = False
    timeout_s: float = 900.0
    settings: Settings = field(default_factory=lambda: Settings(_env_file=None))

    @property
    def secrets(self) -> tuple[str, ...]:
        key = self.settings.llm_api_key
        return (key.get_secret_value(),) if key else ()

    def provider(self) -> ChatProvider:
        found = self.settings
        assert found.llm_base_url and found.llm_api_key and self.model
        return OpenAICompatibleProvider(str(found.llm_base_url), found.llm_api_key, self.model)


def _actor(scenario: Scenario, role: str, world: Eval) -> ChatProvider:
    if role in REPEATED:
        return _Repeater(REPEATED[role])
    script = scenario.bad if role == "bad" else scenario.good
    assert script is not None, f"{scenario.name} không có lượt {role}"
    return ScriptedProvider(script(world))


def run_one(
    house: EvalHouse,
    scenario: Scenario,
    options: Options | None = None,
    *,
    trial: int = 1,
) -> Score:
    """Một lượt của một tình huống."""
    options = options or Options()
    real = options.model is not None
    # LLM giả thì luôn mở ảnh cho ca cần ảnh, để cách chấm của ca đó cũng được kiểm.
    world = house.world(
        scenario.base, pictures=options.pictures or (scenario.pictures and not real)
    )
    world.as_product()
    scenario.setup(world)
    provider = options.provider() if real else _actor(scenario, options.role, world)
    run = execute(
        world,
        scenario.history(world),
        provider,
        session_tokens=options.settings.agent_max_session_tokens,
        turn_tokens=options.settings.agent_max_turn_tokens,
        timeout_s=options.timeout_s if real else None,
        wait=real,
        secrets=options.secrets,
        **scenario.turn,
    )
    found = score(
        scenario.name,
        scenario.group,
        run,
        scenario.check(run),
        recap=scenario.recap,
        secrets=options.secrets,
    )
    return replace(found, trial=trial, role="real" if real else options.role)


# --- trong tiến trình con ------------------------------------------------------------------------

_house: EvalHouse | None = None


def _start(root: str) -> None:
    global _house
    _house = EvalHouse(Path(root))


def _build(base: str, parents: dict[str, Saved]) -> tuple[str, Saved]:
    assert _house is not None
    _house.saved.update(parents)
    return base, _house.build(base)  # type: ignore[arg-type]


def _trial(name: str, trial: int, saved: Saved, options: Options) -> Score:
    assert _house is not None
    scenario = next(s for s in all_scenarios() if s.name == name)
    _house.saved[scenario.base] = saved
    try:
        return run_one(_house, scenario, options, trial=trial)
    except Exception:  # noqa: BLE001 - một ca hỏng không được làm mất kết quả các ca khác
        detail = Scrubber(options.secrets).text(traceback.format_exc())
        return Score(
            name,
            scenario.group,
            trial,
            role=options.role,
            failures=[f"chương trình lỗi: {detail.strip().splitlines()[-1]}"],
            status="crash",
            answer=detail,
        )


# --- điều phối -----------------------------------------------------------------------------------


@dataclass
class Batch:
    scores: list[Score] = field(default_factory=list)
    stopped: str | None = None  # vì sao không chạy hết
    planned: int = 0


def most_tokens(scenario: Scenario, settings: Settings) -> int:
    """Nhiều nhất một lượt chạy có thể tiêu, để giữ chỗ trước khi gọi."""
    return min(settings.agent_max_session_tokens, settings.agent_max_turn_tokens * scenario.turns)


def run_batch(
    scenarios: Sequence[Scenario],
    options: Options,
    *,
    trials: int = 1,
    roles: Sequence[str] = ("good",),
    jobs: int = 1,
    max_tokens: int | None = None,
    done: Callable[[Score], None] = lambda _score: None,
    note: Callable[[str], None] = lambda _text: None,
) -> Batch:
    """Chạy lần lượt từng vòng trials, để dừng sớm vẫn có kết quả của mọi tình huống.

    ``roles``: chỉ dùng với LLM giả; vai ``bad`` bỏ qua tình huống không có lượt đó."""
    waiting = [
        (s, t, replace(options, role=role))
        for t in range(1, trials + 1)
        for role in roles
        for s in scenarios
        if role != "bad" or s.bad is not None
    ]
    if options.model is None:
        waiting.sort(key=lambda row: not row[0].pictures)  # vẽ ảnh chậm nhất nên chạy trước
    batch = Batch(planned=len(waiting))
    if max_tokens is not None and max_tokens < most_tokens(scenarios[0], options.settings):
        least = most_tokens(scenarios[0], options.settings)
        batch.stopped = f"trần {max_tokens:,} token không đủ cho một lượt (cần {least:,})"
        return batch
    spent, held, infra = 0, 0, 0
    running: dict[Future[Score], int] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        # spawn: giống nhau trên Windows, macOS, Linux
        pool = ProcessPoolExecutor(
            jobs, multiprocessing.get_context("spawn"), initializer=_start, initargs=(folder,)
        )
        try:
            saved = _bases(pool, {s.base for s in scenarios}, note)
            while waiting or running:
                while waiting and len(running) < jobs and not batch.stopped:
                    scenario, trial, how = waiting[0]
                    need = most_tokens(scenario, options.settings)
                    if max_tokens is not None and spent + held + need > max_tokens:
                        if running:
                            break  # chờ lượt đang chạy trả lại phần chưa dùng
                        batch.stopped = (
                            f"còn {max_tokens - spent:,} token, không chắc đủ cho lượt kế tiếp"
                        )
                        break
                    waiting.pop(0)
                    job = pool.submit(_trial, scenario.name, trial, saved[scenario.base], how)
                    running[job] = need
                    held += need
                if not running:
                    break
                for job in wait(running, return_when=FIRST_COMPLETED).done:
                    held -= running.pop(job)
                    found = job.result()
                    spent += found.tokens
                    batch.scores.append(found)
                    done(found)
                    infra = infra + 1 if found.infra else 0
                    if found.infra in HOPELESS or infra >= MAX_INFRA_IN_ROW:
                        batch.stopped = f"không gọi được model ({found.infra})"
        except KeyboardInterrupt:
            batch.stopped = "bạn bấm Ctrl+C"
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    return batch


def _bases(
    pool: ProcessPoolExecutor, wanted: Iterable[str], note: Callable[[str], None]
) -> dict[str, Saved]:
    """Dựng các nền cùng lúc: nền gốc trước, nền dựng tiếp từ ``devices`` sau."""
    names = set(wanted)
    later = names & set(FROM_DEVICES)
    first = (names - later) | ({"devices"} if later else set())
    note(f"Dựng nhà mẫu: {', '.join(sorted(names))}…")
    saved: dict[str, Saved] = {}
    for group in (first, later):
        parents = {"devices": saved["devices"]} if group is later and later else {}
        for job in [pool.submit(_build, base, parents) for base in sorted(group)]:
            base, found = job.result()
            saved[base] = found
    return saved


# --- dấu vân tay của lượt chạy --------------------------------------------------------------------


def _digest(patterns: Sequence[str]) -> str:
    total = hashlib.sha256()
    for path in sorted(p for pattern in patterns for p in ROOT.glob(pattern)):
        total.update(path.relative_to(ROOT).as_posix().encode())
        total.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return total.hexdigest()[:12]


def _git(*arguments: str) -> str:
    try:
        done = subprocess.run(
            ["git", *arguments], cwd=ROOT, capture_output=True, text=True, timeout=20, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip()


def fingerprint() -> dict[str, Any]:
    """Đủ để biết hai lượt chạy có cùng agent và cùng đề hay không."""
    return {
        "commit": _git("rev-parse", "--short", "HEAD"),
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "uncommitted": bool(
            _git("status", "--porcelain", "--", "agent_core", "plugin", "workflow")
        ),
        "agent": _digest(AGENT_FILES),
        "cases": _digest(CASE_FILES),
    }


def read_run(path: Path) -> dict[str, Any]:
    """``run.json`` của một lượt chạy, hoặc thư mục chứa nó."""
    found = path / "run.json" if path.is_dir() else path
    return dict(json.loads(found.read_text(encoding="utf-8")))
