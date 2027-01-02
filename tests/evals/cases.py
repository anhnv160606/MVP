"""Đọc tình huống viết bằng TOML trong ``tests/evals/cases/`` (docs/agent-evals.md)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any, get_args

from agent_core.providers.scripted import Step
from contracts.agent import ChatMessage
from tests.evals.scenarios import GROUPS, Scenario, Steps, need
from tests.evals.scoring import Run
from tests.evals.world import Base, Eval
from tests.support.agent import said
from workflow.host_tools import HostTools

FOLDER = Path(__file__).parent / "cases"
NEEDED = {"name", "group", "base", "say", "sample", "expect"}
ALLOWED = NEEDED | {"smoke", "sample_calls", "bad", "bad_calls"}
LISTS = {"any", "all", "none", "call", "not_call"}
EXPECT = LISTS | {"no_edit", "card", "asks", "max_rounds"}
# Tool riêng của lõi agent, không nằm trong HostTools.
CORE_TOOLS = {"stage_tools_open", "ask_engineer", "answer_directly", "room_view"}


class CaseError(ValueError):
    """Tình huống viết sai; thông báo nêu file, tên và chỗ sai."""


def _tools() -> set[str]:
    return {
        n for n in dir(HostTools) if not n.startswith("_") and callable(getattr(HostTools, n))
    } | CORE_TOOLS


def _verify(raw: dict[str, Any], where: str) -> None:
    def wrong(text: str) -> CaseError:
        return CaseError(f"{where}: {text}")

    if missing := NEEDED - set(raw):
        raise wrong(f"thiếu {sorted(missing)}")
    if extra := set(raw) - ALLOWED:
        raise wrong(f"không hiểu {sorted(extra)}; được dùng: {sorted(ALLOWED)}")
    if raw["group"] not in GROUPS:
        raise wrong(f"group phải là một trong {list(GROUPS)}")
    if raw["base"] not in get_args(Base):
        raise wrong(f"base phải là một trong {list(get_args(Base))}")
    says = raw["say"]
    if not isinstance(says, list) or not says or not all(isinstance(s, str) and s for s in says):
        raise wrong('say là danh sách câu kỹ sư nhắn, ví dụ ["Phòng ngủ có mấy đèn?"]')
    expect = raw["expect"]
    if not expect:
        raise wrong("expect đang rỗng nên câu trả lời nào cũng đạt")
    if extra := set(expect) - EXPECT:
        raise wrong(f"expect không hiểu {sorted(extra)}; được dùng: {sorted(EXPECT)}")
    for key in LISTS & set(expect):
        if not isinstance(expect[key], list) or not all(isinstance(v, str) for v in expect[key]):
            raise wrong(f"expect.{key} phải là danh sách chữ")
    named = [*expect.get("call", []), *expect.get("not_call", [])]
    named += [c.get("tool") for k in ("sample_calls", "bad_calls") for c in raw.get(k, [])]
    if unknown := {n for n in named if n not in _tools()}:
        raise wrong(f"không có tool {sorted(map(str, unknown))}")


def _check(expect: dict[str, Any]) -> Any:
    def check(run: Run) -> list[str]:
        rules: list[tuple[bool, str]] = []
        if expect.get("no_edit"):
            rules.append((not run.writes(), f"không được sửa gì, đã gọi {run.writes()}"))
        if "card" in expect:
            want = bool(expect["card"])
            rules.append((bool(run.cards()) == want, f"thẻ: cần {want}, có {len(run.cards())}"))
        if "asks" in expect:
            want = bool(expect["asks"])
            rules.append((run.asks == want, "phải hỏi lại" if want else "hỏi khi không cần"))
        if words := expect.get("any"):
            rules.append((run.mentions(*words), f"không nói ý nào trong {words}"))
        for word in expect.get("all", []):
            rules.append((run.mentions(word), f"không nhắc tới “{word}”"))
        for word in expect.get("none", []):
            rules.append((not run.mentions(word), f"nói điều không đúng: “{word}”"))
        if tools := expect.get("call"):
            rules.append((bool(run.called(*tools)), f"trả lời mà không đọc bằng tool nào: {tools}"))
        for tool in expect.get("not_call", []):
            rules.append((not run.called(tool), f"không được gọi {tool}"))
        if "max_rounds" in expect:
            rounds, most = run.outcome.rounds, expect["max_rounds"]
            rules.append((rounds <= most, f"mất {rounds} vòng, tối đa {most}"))
        return need(*rules)

    return check


def _script(text: str, calls: list[dict[str, Any]], turns: int) -> Steps:
    """Tool gọi ở lượt cuối; các lượt trước chỉ đáp một câu."""

    def script(_world: Eval) -> list[Step]:
        return [
            *(Step(text="Vâng.", usage=None) for _ in range(turns - 1)),
            *(Step(calls=[(c["tool"], c.get("args", {}))], usage=None) for c in calls),
            Step(text=text, usage=None),
        ]

    return script


def _talk(says: list[str]) -> Any:
    def talk(_world: Eval) -> list[ChatMessage]:
        return [said(s) for s in says]

    return talk


def read_case(raw: dict[str, Any], where: str) -> Scenario:
    _verify(raw, where)
    turns = len(raw["say"])
    bad = raw.get("bad")
    return Scenario(
        raw["name"],
        raw["group"],
        raw["base"],
        _talk(raw["say"]),
        _check(raw["expect"]),
        _script(raw["sample"], raw.get("sample_calls", []), turns),
        None if bad is None else _script(bad, raw.get("bad_calls", []), turns),
        turns=turns,
        smoke=bool(raw.get("smoke", False)),
    )


def load_cases(folder: Path = FOLDER) -> list[Scenario]:
    found = []
    for path in sorted(folder.glob("*.toml")):
        try:
            rows = tomllib.loads(path.read_text(encoding="utf-8")).get("case", [])
        except tomllib.TOMLDecodeError as error:
            raise CaseError(f"{path.name}: sai cú pháp TOML: {error}") from None
        for number, raw in enumerate(rows, start=1):
            found.append(read_case(raw, f"{path.name}, {raw.get('name') or f'case thứ {number}'}"))
    return found


def all_scenarios() -> list[Scenario]:
    from tests.evals.scenarios import SCENARIOS

    found = [*SCENARIOS, *load_cases()]
    names = [s.name for s in found]
    if twice := sorted({n for n in names if names.count(n) > 1}):
        raise CaseError(f"trùng tên tình huống: {twice}")
    return found
