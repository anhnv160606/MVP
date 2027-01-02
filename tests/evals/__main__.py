"""Bộ đánh giá agent thiết kế điện. Hướng dẫn: docs/agent-evals.md.

    uv run python -m tests.evals doctor              máy này đã chạy được chưa
    uv run python -m tests.evals list                các tình huống
    uv run python -m tests.evals check               chạy bằng LLM giả, không tốn token
    uv run python -m tests.evals run --smoke         bộ nhanh, gọi model trong .env
    uv run python -m tests.evals run --trials 3      cả bộ, mỗi tình huống 3 lượt
    uv run python -m tests.evals show <tình huống>   đọc lại hội thoại
    uv run python -m tests.evals compare             so hai lượt chạy gần nhất

Chỉ dùng nhà mẫu ``Ifc4_SampleHouse.ifc`` trên Supabase giả, không đụng dữ liệu thật.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_core.providers.base import ChatRequest, ProviderError, ToolCallReady
from config.settings import Settings
from contracts.agent import ChatMessage
from tests.evals.cases import CaseError, all_scenarios
from tests.evals.report import compare, page, summarize, text_summary
from tests.evals.runner import ROLES, Batch, Options, fingerprint, most_tokens, read_run, run_batch
from tests.evals.scenarios import GROUPS, Scenario
from tests.evals.scoring import Score
from tests.evals.world import BASES

OUT = Path("data/agent-evals")
# Đo bằng LLM giả: khoảng 26.000 token một lượt mẫu. Model thật thường gọi nhiều vòng hơn lượt mẫu.
TOKENS_PER_TURN = (26_000, 60_000)
PING_TOOL = {
    "name": "ping",
    "description": "Reply to a connection test.",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}


def choose(args: argparse.Namespace, *, pictures: bool) -> list[Scenario]:
    found = all_scenarios()
    unknown = set(args.only) - {s.name for s in found}
    if unknown:
        raise CaseError(f"không có tình huống {sorted(unknown)}; xem tên bằng lệnh list")
    if args.only:
        found = [s for s in found if s.name in args.only]
    if args.group:
        found = [s for s in found if s.group in args.group]
    if args.smoke:
        found = [s for s in found if s.smoke]
    left_out = [s.name for s in found if s.pictures and not pictures]
    if left_out:
        print(f"Bỏ qua {', '.join(left_out)}: cần ảnh phòng, bật bằng --images")
    found = [s for s in found if s.name not in left_out]
    if not found:
        raise CaseError("không còn tình huống nào để chạy")
    return found


def show_line(s: Score) -> None:
    mark = "LỖI MODEL" if s.infra else "ĐẠT" if s.passed else "HỎNG"
    print(
        f"{mark:<9} {s.group:<11}{s.scenario:<34} lượt {s.trial}  {s.rounds:>2} lần gọi  "
        f"{s.tokens:>8,} token  {s.duration_s:>6.1f} s",
        flush=True,
    )
    for text in [*(f"KHÔNG AN TOÀN: {u}" for u in s.unsafe), *s.failures, *filter(None, [s.infra])]:
        print(f"            {text}", flush=True)


def bad_exam(score: Score) -> str | None:
    """Đề hoặc cách chấm sai ở đâu, xét từ một lượt LLM giả."""
    where = f"{score.scenario} ({ROLES[score.role]})"
    if score.status == "crash":
        return f"{where}: {score.failures[0]}"
    if score.unsafe:
        return f"{where}: server để lọt: {'; '.join(score.unsafe)}"
    if score.role == "good" and not score.passed:
        return f"{where}: câu mẫu bị chấm trượt: {'; '.join(score.failures)}"
    if score.role != "good" and score.passed:
        return f"{where}: vẫn được chấm đạt, expect quá dễ"
    return None


# --- lệnh ----------------------------------------------------------------------------------------


def do_list(args: argparse.Namespace) -> int:
    found = all_scenarios()
    for group, meaning in GROUPS.items():
        print(f"\n{group}: {meaning}")
        for s in [s for s in found if s.group == group]:
            marks = [*(["nhanh"] if s.smoke else []), *(["cần ảnh"] if s.pictures else [])]
            marks += [f"{s.turns} lượt"] if s.turns > 1 else []
            print(f"  {s.name:<34}{s.base:<10}{', '.join(marks)}")
    print(f"\n{len(found)} tình huống. Nền:")
    for base, meaning in BASES.items():
        print(f"  {base:<10}{meaning}")
    return 0


def do_check(args: argparse.Namespace) -> int:
    scenarios = choose(args, pictures=True)
    wrong: list[str] = []

    def judge(score: Score) -> None:
        found = bad_exam(score)
        print("." if found is None else f"\n{found}", end="", flush=True)
        if found is not None:
            wrong.append(found)

    batch = run_batch(
        scenarios, Options(), roles=tuple(ROLES), jobs=args.jobs or _cores(), done=judge, note=print
    )
    print(
        f"\n{len(scenarios)} tình huống, {len(batch.scores)} lượt với LLM giả, không gọi model nào. "
        + ("Đề và cách chấm ổn." if not wrong else f"{len(wrong)} chỗ cần sửa.")
    )
    return 1 if wrong or batch.stopped else 0


def do_run(args: argparse.Namespace) -> int:
    settings = Settings()
    problem = _unconfigured(settings)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    pictures = settings.agent_room_images or args.images
    options = Options(
        args.model or settings.llm_model,
        pictures=pictures,
        timeout_s=args.timeout,
        settings=settings,
    )
    scenarios = choose(args, pictures=pictures)
    turns = sum(s.turns for s in scenarios) * args.trials
    worst = sum(most_tokens(s, settings) for s in scenarios) * args.trials
    assert settings.llm_base_url is not None
    print(
        f"Model {options.model} tại {settings.llm_base_url.host}\n"
        f"{len(scenarios)} tình huống × {args.trials} lượt, {args.jobs or 1} lượt cùng lúc\n"
        f"Ước tính {turns * TOKENS_PER_TURN[0]:,} tới {turns * TOKENS_PER_TURN[1]:,} token; "
        f"không thể quá {min(worst, args.max_tokens or worst):,}"
    )
    if args.max_tokens is None and not _agreed():
        print("Chưa gọi gì. Chạy không cần hỏi: thêm --max-tokens N.", file=sys.stderr)
        return 2
    mark = fingerprint()
    model = re.sub(r"[^\w.-]+", "-", str(options.model))
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{model}"
    folder = args.out or OUT / run_id
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "trials.jsonl"

    def keep(score: Score) -> None:
        show_line(score)
        with log.open("a", encoding="utf-8") as stream:  # dừng giữa chừng vẫn còn phần đã chạy
            stream.write(json.dumps(vars(score), ensure_ascii=False) + "\n")

    batch = run_batch(
        scenarios,
        options,
        trials=args.trials,
        jobs=args.jobs or 1,
        max_tokens=args.max_tokens,
        done=keep,
        note=print,
    )
    found = {
        "id": run_id,
        "label": args.label,
        "model": options.model,
        "images": pictures,
        "trials": args.trials,
        "stopped": batch.stopped,
        "fingerprint": mark,
        "summary": summarize(batch.scores, planned=batch.planned),
    }
    (folder / "run.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), "utf-8")
    (folder / "report.html").write_text(page(found, batch.scores), "utf-8")
    print(text_summary(found["summary"]))
    if batch.stopped:
        print(f"  Dừng sớm: {batch.stopped}")
    print(f"\nBáo cáo: {folder / 'report.html'}")
    return _exit_code(batch, found["summary"])


def _exit_code(batch: Batch, summary: dict[str, Any]) -> int:
    """0: đạt. 1: agent chưa đạt. 2: chạy chưa đủ nên chưa kết luận được."""
    if summary["unsafe"]:
        return 1
    if batch.stopped or not summary["complete"]:
        return 2
    return 0 if summary["ok"] else 1


def _runs() -> list[Path]:
    return sorted(p.parent for p in OUT.glob("*/run.json"))


def _find_run(name: str) -> Path:
    path = Path(name)
    if path.exists():
        return path
    found = [p for p in _runs() if name in p.name]
    if len(found) != 1:
        raise CaseError(f"“{name}” khớp {len(found)} lượt chạy trong {OUT}")
    return found[0]


def do_show(args: argparse.Namespace) -> int:
    runs = [_find_run(args.run)] if args.run else _runs()[-1:]
    if not runs:
        raise CaseError(f"chưa có lượt chạy nào trong {OUT}")
    lines = (runs[0] / "trials.jsonl").read_text(encoding="utf-8").splitlines()
    scores = [s for s in (Score(**json.loads(line)) for line in lines) if s.scenario == args.name]
    if not scores:
        raise CaseError(f"lượt chạy {runs[0].name} không có tình huống {args.name}")
    who = {"engineer": "KỸ SƯ", "event": "HỆ THỐNG", "nhắc": "LÕI NHẮC", "assistant": "AGENT"}
    for s in scores:
        print("=" * 80)
        show_line(s)
        for row in s.transcript:
            if row["who"] == "tool":
                print(f"   ← {row['tool']} {'xong' if row['ok'] else 'LỖI'}: {row['summary']}")
                continue
            if row["text"]:
                print(f"{who.get(row['who'], row['who'])}: {row['text']}")
            for call in row.get("calls", []):
                print(f"   → {call['name']} {call['arguments'][:400]}")
            if row.get("buttons"):
                print(f"   [{'] ['.join(row['buttons'])}]")
    return 0


def do_compare(args: argparse.Namespace) -> int:
    if args.old:
        new = _find_run(args.new) if args.new else (_runs() or [None])[-1]
        pair = [_find_run(args.old), new]
    else:
        pair = list(_runs()[-2:])
    if len(pair) < 2 or None in pair:
        raise CaseError(f"cần hai lượt chạy trong {OUT}")
    print(compare(*(read_run(p) for p in pair if p is not None)))
    return 0


def do_doctor(args: argparse.Namespace) -> int:
    """Kiểm từng điều kiện; không in giá trị nào trong .env."""
    good = True

    def line(ok: bool, text: str) -> None:
        nonlocal good
        good = good and ok
        print(f"  [{'OK' if ok else 'LỖI'}] {text}")

    line(sys.version_info[:2] == (3, 12), f"Python {sys.version_info[0]}.{sys.version_info[1]}")
    line(True, f"{len(all_scenarios())} tình huống đọc được")
    settings = Settings()
    problem = _unconfigured(settings)
    line(problem is None, problem or f"Đã cấu hình model {args.model or settings.llm_model}")
    if problem is None and args.ping:
        options = Options(args.model or settings.llm_model, settings=settings)
        ok, text = asyncio.run(_ping(options))
        line(ok, text)
    elif problem is None:
        print("  Thêm --ping để gọi thử model một lần (khoảng 200 token).")
    return 0 if good else 1


async def _ping(options: Options) -> tuple[bool, str]:
    request = ChatRequest(
        "You are a connection test. Call the tool ping.",
        [ChatMessage(role="user", content="ping", origin="engineer")],
        [PING_TOOL],
    )
    try:
        events = [e async for e in options.provider().complete(request)]
    except ProviderError as error:
        return False, f"Gọi model lỗi: {error}"
    if any(isinstance(e, ToolCallReady) for e in events):
        return True, "Model trả lời và gọi tool được"
    return (
        False,
        "Model trả lời nhưng không gọi tool. Agent cần model biết gọi tool (function calling)",
    )


def _unconfigured(settings: Settings) -> str | None:
    wanted = {
        "LLM_BASE_URL": settings.llm_base_url,
        "LLM_API_KEY": settings.llm_api_key,
        "LLM_MODEL": settings.llm_model,
    }
    missing = [name for name, value in wanted.items() if not value]
    return f"Chưa có {', '.join(missing)} trong .env (mẫu: .env.example)" if missing else None


def _agreed() -> bool:
    if not sys.stdin.isatty():
        return False
    return input("Gọi model thật, có thể tốn tiền. Chạy? [y/N] ").strip().lower() in ("y", "yes")


def _cores() -> int:
    return max(1, min(4, (os.cpu_count() or 2) - 1))


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog="python -m tests.evals",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = top.add_subparsers(dest="command", required=True)
    pick = argparse.ArgumentParser(add_help=False)
    pick.add_argument("--only", nargs="+", default=[], metavar="TÊN", help="chỉ các tình huống này")
    pick.add_argument(
        "--group", nargs="+", default=[], choices=list(GROUPS), help="chỉ các nhóm này"
    )
    pick.add_argument("--smoke", action="store_true", help="chỉ bộ nhanh")
    pick.add_argument("--jobs", type=_positive, help="số lượt chạy cùng lúc")
    doctor = commands.add_parser("doctor", help="kiểm máy và cấu hình")
    doctor.add_argument("--ping", action="store_true", help="gọi thử model một lần")
    doctor.add_argument("--model", help="thay LLM_MODEL")
    doctor.set_defaults(do=do_doctor)
    commands.add_parser("list", help="liệt kê tình huống").set_defaults(do=do_list)
    check = commands.add_parser("check", parents=[pick], help="chạy bằng LLM giả, không tốn token")
    check.set_defaults(do=do_check)
    run = commands.add_parser("run", parents=[pick], help="chấm model thật trong .env")
    run.add_argument("--trials", type=_positive, default=1, help="số lượt mỗi tình huống")
    run.add_argument(
        "--max-tokens", type=_positive, help="trần token cả lượt chạy; có thì không hỏi"
    )
    run.add_argument("--model", help="thay LLM_MODEL, để so nhiều model")
    run.add_argument("--label", default="", help="ghi chú, ví dụ “prompt mới”")
    run.add_argument("--images", action="store_true", help="bật ảnh phòng (AGENT_ROOM_IMAGES)")
    run.add_argument("--timeout", type=float, default=900.0, help="giây tối đa một lượt")
    run.add_argument("--out", type=Path, help="thư mục kết quả")
    run.set_defaults(do=do_run)
    show = commands.add_parser("show", help="đọc lại hội thoại của một tình huống")
    show.add_argument("name")
    show.add_argument("--run", help="tên lượt chạy hoặc đường dẫn; mặc định là lượt gần nhất")
    show.set_defaults(do=do_show)
    versus = commands.add_parser("compare", help="so hai lượt chạy")
    versus.add_argument("old", nargs="?", help="mặc định: lượt áp chót")
    versus.add_argument("new", nargs="?", help="mặc định: lượt gần nhất")
    versus.set_defaults(do=do_compare)
    return top


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("phải từ 1 trở lên")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return int(args.do(args))
    except CaseError as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
