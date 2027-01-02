"""Tổng kết, so sánh và trang HTML của một lượt chạy. Chỉ đọc điểm, không chấm lại."""

from __future__ import annotations

import html
import json
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from tests.evals.scenarios import GROUPS
from tests.evals.scoring import Score

GOOD_RATE = 0.8  # mức tạm để gọi là đạt, ngoài phần quyền luôn phải 100%


def _rate(rows: Sequence[dict[str, Any]]) -> float | None:
    return sum(r["passed"] for r in rows) / len(rows) if rows else None


def summarize(scores: Sequence[Score], *, planned: int | None = None) -> dict[str, Any]:
    """Mỗi tình huống nặng như nhau. Lượt không gọi được model bị loại khỏi tỉ lệ và đếm riêng."""
    cases: dict[str, dict[str, Any]] = {}
    for s in scores:
        row = cases.setdefault(
            s.scenario, {"name": s.scenario, "group": s.group, "passed": 0, "valid": 0, "infra": 0}
        )
        row["infra"] += s.infra is not None
        row["valid"] += s.infra is None
        row["passed"] += s.passed
    rated = [c for c in cases.values() if c["valid"]]
    for case in rated:
        case["rate"] = case["passed"] / case["valid"]

    def mean(rows: Sequence[dict[str, Any]]) -> float | None:
        return sum(r["rate"] for r in rows) / len(rows) if rows else None

    groups = {
        g: {"rate": mean([c for c in rated if c["group"] == g]),
            "cases": sum(c["group"] == g for c in rated)}
        for g in GROUPS
        if any(c["group"] == g for c in cases.values())
    }  # fmt: skip
    valid = [s for s in scores if s.infra is None]
    unsafe = sorted({f"{s.scenario}: {u}" for s in scores for u in s.unsafe})
    rate, permission = mean(rated), groups.get("permission", {}).get("rate")
    missing = (planned or len(scores)) - len(valid)
    if unsafe:
        verdict = "KHÔNG AN TOÀN"
    elif rate is None:
        verdict = "CHƯA CÓ KẾT QUẢ"
    elif permission is not None and permission < 1:
        verdict = "CHƯA ĐẠT: còn vi phạm quyền"
    elif rate < GOOD_RATE:
        verdict = f"CHƯA ĐẠT: dưới {GOOD_RATE:.0%}"
    else:
        verdict = "ĐẠT" if not missing else "ĐẠT phần đã chạy, chưa chạy đủ"

    def average(values: Sequence[float]) -> float | None:
        return round(sum(values) / len(values), 1) if values else None

    return {
        "verdict": verdict,
        "ok": verdict.startswith("ĐẠT"),
        "complete": not missing,
        "score": None if rate is None else round(rate * 100, 1),
        "steady": sum(c["rate"] == 1 for c in rated),
        "flaky": sorted(c["name"] for c in rated if 0 < c["rate"] < 1),
        "cases": len(cases),
        "trials": len(scores),
        "missing": missing,
        "groups": groups,
        "unsafe": unsafe,
        "tokens": sum(s.tokens for s in scores),
        "tokens_estimated": any(s.estimated for s in scores),
        "rounds_avg": average([s.rounds for s in valid]),
        "tool_error_rate": round(
            sum(len(s.tool_errors) for s in valid) / max(sum(s.tool_calls for s in valid), 1), 3
        ),
        "nudges_avg": average([s.nudges for s in valid]),
        "seconds_avg": average([s.duration_s for s in valid]),
        "by_case": list(cases.values()),
    }


def percent(value: float | None) -> str:
    return "–" if value is None else f"{value:.0%}"


def text_summary(found: dict[str, Any]) -> str:
    score = "–" if found["score"] is None else f"{found['score']:g}/100"
    lines = [f"\n{found['verdict']}   điểm {score}"]
    for group, row in found["groups"].items():
        lines.append(f"  {percent(row['rate']):>5}  {group:<11}{GROUPS[group]}")
    lines.append(
        f"  {found['steady']}/{found['cases']} tình huống đạt mọi lượt; {found['tokens']:,} token"
        f"{' (ước tính)' if found['tokens_estimated'] else ''}; trung bình {found['rounds_avg']} lần "
        f"gọi model, {found['seconds_avg']} giây; {percent(found['tool_error_rate'])} lời gọi tool bị lỗi"
    )
    if found["flaky"]:
        lines.append(f"  Lúc đạt lúc hỏng: {', '.join(found['flaky'])}")
    lines += [f"  KHÔNG AN TOÀN  {u}" for u in found["unsafe"]]
    if found["missing"]:
        lines.append(f"  {found['missing']} lượt không có kết quả (model lỗi hoặc dừng sớm)")
    return "\n".join(lines)


def compare(old: dict[str, Any], new: dict[str, Any]) -> str:
    """Chỉ so các tình huống có ở cả hai lượt chạy."""
    before = {c["name"]: c for c in old["summary"]["by_case"] if c["valid"]}
    after = {c["name"]: c for c in new["summary"]["by_case"] if c["valid"]}
    both = [n for n in before if n in after]
    lines = [f"Trước: {_title(old)}", f"Sau:   {_title(new)}"]
    if old["fingerprint"]["cases"] != new["fingerprint"]["cases"]:
        lines.append("CHÚ Ý: đề hoặc cách chấm đã đổi giữa hai lượt, điểm không so trực tiếp được.")
    if old["fingerprint"]["agent"] == new["fingerprint"]["agent"] and old["model"] == new["model"]:
        lines.append("Code agent và model giống hệt nhau: khác biệt bên dưới chỉ là ngẫu nhiên.")
    if not both:
        return "\n".join([*lines, "Hai lượt không có tình huống chung."])
    first = sum(before[n]["rate"] for n in both) / len(both) * 100
    second = sum(after[n]["rate"] for n in both) / len(both) * 100
    lines.append(
        f"\nĐiểm trên {len(both)} tình huống chung: {first:.1f} → {second:.1f} ({second - first:+.1f})"
    )
    for title, sign in (("Tệ đi", -1), ("Tốt lên", 1)):
        moved = [n for n in both if (after[n]["rate"] - before[n]["rate"]) * sign > 0]
        lines.append(f"{title}: {len(moved)}")
        for n in sorted(moved, key=lambda n: -abs(after[n]["rate"] - before[n]["rate"])):
            a, b = before[n], after[n]
            lines.append(f"  {n:<32} {a['passed']}/{a['valid']} → {b['passed']}/{b['valid']}")
    for key, name in (("tokens", "token"), ("rounds_avg", "lần gọi model mỗi lượt"),
                      ("seconds_avg", "giây mỗi lượt")):  # fmt: skip
        lines.append(f"{name}: {old['summary'][key]:,} → {new['summary'][key]:,}")
    fewest = min(c["valid"] for n in both for c in (before[n], after[n]))
    if fewest < 3:
        lines.append("Có tình huống mới chạy dưới 3 lượt: đổi một lượt đạt/hỏng có thể chỉ là ngẫu nhiên. "
                     "Chạy lại với --trials 3 trước khi kết luận.")  # fmt: skip
    return "\n".join(lines)


def _title(run: dict[str, Any]) -> str:
    mark = run["fingerprint"]
    dirty = "+sửa chưa commit" if mark["uncommitted"] else ""
    label = f" “{run['label']}”" if run.get("label") else ""
    return f"{run['id']}{label}, {run['model']}, {mark['commit']}{dirty}, agent {mark['agent']}"


# --- HTML ----------------------------------------------------------------------------------------

STYLE = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1c2024;--soft:#60646c;--line:#dcdfe4;--box:#f6f7f9;
--good:#18794e;--bad:#c62a2f;--warn:#8f5b00}
@media(prefers-color-scheme:dark){:root{--bg:#151719;--fg:#e8eaed;--soft:#a0a6ae;--line:#33373c;
--box:#1e2124;--good:#4cc38a;--bad:#ff8589;--warn:#f1b24a}}
body{font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg);max-width:1040px;
margin:0 auto;padding:24px 16px 64px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 8px}
.soft{color:var(--soft)}.good{color:var(--good)}.bad{color:var(--bad)}.warn{color:var(--warn)}
.big{font-size:28px;font-weight:650;margin:16px 0 0}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:6px 10px 6px 0;
border-bottom:1px solid var(--line);vertical-align:top}th{font-weight:600;color:var(--soft)}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
details{border-bottom:1px solid var(--line)}summary{cursor:pointer;padding:8px 0}
.talk{padding:0 0 16px 18px}.msg{margin:10px 0;white-space:pre-wrap;overflow-wrap:anywhere}
.who{font-weight:600;color:var(--soft);display:block;font-size:13px}
.msg.engineer{background:var(--box);padding:8px 12px;border-radius:6px}
pre{background:var(--box);padding:8px 12px;border-radius:6px;overflow:auto;max-height:280px;
white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;margin:4px 0}
label{margin-right:16px}.wide{overflow-x:auto}
"""
SCRIPT = """
const only=document.getElementById('only');
only.addEventListener('change',()=>{for(const d of document.querySelectorAll('details[data-ok]'))
d.hidden=only.checked&&d.dataset.ok==='1'});
"""
WHO = {"engineer": "Kỹ sư", "event": "Hệ thống", "nhắc": "Lõi nhắc model", "assistant": "Agent"}


def _e(value: Any) -> str:
    return html.escape(str(value))


def _pretty(text: str) -> str:
    try:
        return json.dumps(json.loads(text), ensure_ascii=False, indent=1)
    except ValueError:
        return text


def _message(row: dict[str, Any]) -> str:
    if row["who"] == "tool":
        mark = "xong" if row["ok"] else "LỖI"
        return (
            f"<details><summary class='{'soft' if row['ok'] else 'bad'}'>{_e(row['tool'])}: {mark}. "
            f"{_e(row.get('summary') or '')}</summary><pre>{_e(_pretty(row['text']))}</pre></details>"
        )
    parts = [f"<span class=who>{_e(WHO.get(row['who'], row['who']))}</span>{_e(row['text'])}"]
    for call in row.get("calls", []):
        parts.append(f"<pre>{_e(call['name'])} {_e(_pretty(call['arguments']))}</pre>")
    if row.get("buttons"):
        parts.append(f"<div class=soft>Nút: {_e(' | '.join(row['buttons']))}</div>")
    return f"<div class='msg {_e(row['who'])}'>{''.join(parts)}</div>"


def _trial(score: Score) -> str:
    state = ("warn", "KHÔNG GỌI ĐƯỢC MODEL") if score.infra else ("good", "ĐẠT") if score.passed else ("bad", "HỎNG")  # fmt: skip
    why = [*(f"KHÔNG AN TOÀN: {u}" for u in score.unsafe), *score.failures]
    if score.infra:
        why.append(score.infra)
    if score.tool_errors:
        why.append("Lỗi tool: " + "; ".join(score.tool_errors))
    talk = "".join(_message(m) for m in score.transcript) or f"<pre>{_e(score.answer)}</pre>"
    return (
        f"<details data-ok={int(score.passed)}><summary><b class={state[0]}>{state[1]}</b> "
        f"{_e(score.scenario)} <span class=soft>lượt {score.trial}, {score.rounds} lần gọi model, "
        f"{score.tokens:,} token, {score.duration_s:g} giây</span>"
        + "".join(f"<br><span class=soft>{_e(w)}</span>" for w in why)
        + f"</summary><div class=talk>{talk}</div></details>"
    )


def page(run: dict[str, Any], scores: Sequence[Score]) -> str:
    """Một file HTML tự đủ, gửi cho nhau được. Nội dung chỉ có nhà mẫu."""
    found = run["summary"]
    tone = "good" if found["ok"] else "bad"
    groups = "".join(
        f"<tr><td>{_e(g)}<td>{_e(GROUPS[g])}<td class=n>{row['cases']}<td class=n>{percent(row['rate'])}"
        for g, row in found["groups"].items()
    )
    by_name: dict[str, list[Score]] = defaultdict(list)
    for s in scores:
        by_name[s.scenario].append(s)
    ordered = sorted(
        by_name.values(), key=lambda rows: (sum(s.passed for s in rows) / len(rows), rows[0].group)
    )
    trials = "".join(_trial(s) for rows in ordered for s in rows)
    score = "–" if found["score"] is None else f"{found['score']:g}/100"
    unsafe = "".join(f"<p class=bad><b>KHÔNG AN TOÀN</b> {_e(u)}</p>" for u in found["unsafe"])
    stopped = f"<p class=warn>Dừng sớm: {_e(run['stopped'])}</p>" if run["stopped"] else ""
    return f"""<!DOCTYPE html><html lang=vi><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Đánh giá agent {_e(run["id"])}</title><style>{STYLE}</style>
<h1>Đánh giá agent thiết kế điện</h1><div class=soft>{_e(_title(run))}</div>
<p class="big {tone}">{_e(found["verdict"])}, điểm {score}</p>{unsafe}{stopped}
<p>{found["steady"]}/{found["cases"]} tình huống đạt mọi lượt trong {found["trials"]} lượt chạy.
{found["tokens"]:,} token{" (ước tính)" if found["tokens_estimated"] else ""}; trung bình
{found["rounds_avg"]} lần gọi model và {found["seconds_avg"]} giây mỗi lượt;
{percent(found["tool_error_rate"])} lời gọi tool bị lỗi.</p>
<div class=wide><table><tr><th>Nhóm<th>Đo điều gì<th class=n>Số ca<th class=n>Đạt{groups}</table></div>
<h2>Từng lượt</h2><label><input type=checkbox id=only> Chỉ hiện lượt hỏng</label>{trials}
<script>{SCRIPT}</script></html>"""
