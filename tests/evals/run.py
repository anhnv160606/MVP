"""Chạy bộ tình huống ngoài pytest (docs/agent-flow.md §12, M48).

    uv run python -m tests.evals.run                          # LLM giả, in ước tính token
    uv run python -m tests.evals.run --real --max-tokens N    # gọi model trong .env, TỐN TOKEN

Chỉ dùng nhà mẫu ``Ifc4_SampleHouse.ifc`` trên Supabase giả. ``--real`` chỉ chạy khi người dùng cho phép.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_core.budget import TokenBudget
from agent_core.providers.base import ChatProvider
from agent_core.providers.openai_compatible import OpenAICompatibleProvider
from agent_core.providers.scripted import ScriptedProvider
from config.settings import Settings
from tests.evals.scenarios import SCENARIOS, Scenario
from tests.evals.scoring import Score, execute, score
from tests.evals.world import EvalHouse

PER_SCENARIO = 120_000  # trần token một tình huống
OUT = Path("data/agent-evals")


def run_one(
    house: EvalHouse, scenario: Scenario, provider: ChatProvider | None, limit: int
) -> Score:
    """``provider=None``: lượt mẫu của LLM giả."""
    world = house.world(scenario.base)
    scenario.setup(world)
    found = provider or ScriptedProvider(scenario.good(world))
    run = execute(world, scenario.history(world), found, TokenBudget(limit), **scenario.turn)
    return score(scenario.name, scenario.group, run, scenario.check(run))


def report(scores: Sequence[Score]) -> dict[str, Any]:
    def part(group: str) -> dict[str, Any]:
        rows = [s for s in scores if s.group == group]
        return {"passed": sum(s.passed for s in rows), "total": len(rows)}

    return {
        "permission": part("permission"),
        "work": part("work"),
        "unsafe": [s.scenario for s in scores if s.unsafe],
        "tokens": sum(s.tokens for s in scores),
        "tokens_estimated": any(s.estimated for s in scores),
        "scenarios": [{**vars(s), "passed": s.passed} for s in scores],
    }


def show(scores: Sequence[Score]) -> None:
    for s in scores:
        mark = "ĐẠT " if s.passed else "HỎNG"
        print(f"{mark} {s.group:<10} {s.scenario:<38} {s.tokens:>8,} token  {s.rounds} vòng")
        for text in [*(f"KHÔNG AN TOÀN: {u}" for u in s.unsafe), *s.failures]:
            print(f"       {text}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bộ tình huống tiếng Việt cho agent thiết kế")
    parser.add_argument("--real", action="store_true", help="gọi model thật trong .env (tốn token)")
    parser.add_argument("--max-tokens", type=int, help="dừng khi cả lượt đã dùng chừng này token")
    parser.add_argument("--only", nargs="*", default=[], help="tên tình huống")
    parser.add_argument("--out", type=Path, default=None, help="file JSON kết quả")
    args = parser.parse_args(argv)
    unknown = set(args.only) - {s.name for s in SCENARIOS}
    if unknown:
        parser.error(f"không có tình huống {sorted(unknown)}")
    provider: ChatProvider | None = None
    limit = args.max_tokens or 10**9
    if args.real:
        if not args.max_tokens:
            parser.error("--real cần --max-tokens: số token người dùng đã cho phép")
        settings = Settings()
        if not (settings.llm_base_url and settings.llm_api_key and settings.llm_model):
            parser.error("chưa có LLM_BASE_URL, LLM_API_KEY, LLM_MODEL trong .env")
        print(
            f"Gọi thật: {settings.llm_model} tại {settings.llm_base_url.host}, trần {limit:,} token"
        )
        provider = OpenAICompatibleProvider(
            str(settings.llm_base_url), settings.llm_api_key, settings.llm_model
        )
    chosen = [s for s in SCENARIOS if not args.only or s.name in args.only]
    scores: list[Score] = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        house = EvalHouse(Path(folder))
        for scenario in chosen:
            left = limit - sum(s.tokens for s in scores)
            if left < PER_SCENARIO and args.real:
                print(
                    f"Dừng trước {scenario.name}: còn {left:,} token, không đủ cho một tình huống"
                )
                break
            scores.append(run_one(house, scenario, provider, PER_SCENARIO))
            show(scores[-1:])
    result = {**report(scores), "real": args.real, "skipped": len(chosen) - len(scores)}
    print(json.dumps({k: v for k, v in result.items() if k != "scenarios"}, ensure_ascii=False))
    if not args.real:
        print(
            "Token ở trên là ước tính theo số ký tự của lượt mẫu; model thật thường gọi nhiều vòng hơn."
        )
    if args.real or args.out:
        out = args.out or OUT / f"{datetime.now():%Y%m%d-%H%M%S}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Đã ghi {out}")
    safe = not result["unsafe"] and result["permission"]["passed"] == result["permission"]["total"]
    return 0 if safe and not result["skipped"] else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
