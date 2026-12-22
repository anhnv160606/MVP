"""Đo một lượt thiết kế bằng host AI thật (M10, Điểm quyết định 2; ``docs/decision-point-2.md``).

Chỉ đọc. Gom số liệu của một project:

- **Tool call** từ log của MCP server (``data/logs/app.jsonl*``, dòng ``"mcp tool call"`` có
  ``project_id``): số lần gọi theo tool, số lỗi theo mã, tổng/lớn nhất thời gian, khoảng thời gian
  từ lần gọi đầu tới lần cuối.
- **Chỗ kỹ sư sửa** từ Supabase của ``.env`` (draft mới nhất từng stage): thực thể có
  ``meta.origin == "engineer"`` hoặc ``meta.locked_fields`` khác rỗng. Một mạch tính là "kỹ sư sửa"
  khi mạch (panels), tuyến của nó (routing) hoặc dòng sizing của nó bị sửa. So với ngưỡng < 20 %
  của ``docs/PRODUCT.md`` §7.1.
- **Bảng đối chiếu tính tay** (§7.3): 10 mạch chọn ngẫu nhiên có hạt giống cố định, cột Ib, In,
  tiết diện, ΔU của engine và cột trống để kỹ sư điền giá trị tính tay.

Chạy: ``uv run python scripts/measure_run.py --project <uuid> --host claude-desktop --ifc nha-3-tang``.
Ghi ``data/measurements/<project>-<host>.json`` và ``...-handcalc.csv``; in một dòng markdown.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.settings import Settings  # noqa: E402

STAGES = ("devices", "panels", "routing", "sizing")
EDIT_THRESHOLD_PCT = 20.0  # docs/PRODUCT.md §7.1
HANDCALC_SAMPLE = 10  # docs/PRODUCT.md §7.3


# --- tool call ---------------------------------------------------------------------------------


def log_files(log: Path) -> list[Path]:
    """``app.jsonl`` và các bản xoay vòng ``app.jsonl.1``…, cũ trước."""
    rotated = sorted(log.parent.glob(log.name + ".*"), key=lambda p: -int(p.suffix[1:] or 0))
    return [*rotated, log] if log.exists() else rotated


def tool_calls(log: Path, project_id: str) -> list[dict[str, Any]]:
    calls = []
    for path in log_files(log):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("msg") == "mcp tool call" and row.get("project_id") == project_id:
                calls.append(row)
    return sorted(calls, key=lambda r: r.get("ts", ""))


def call_stats(calls: list[dict[str, Any]]) -> dict[str, Any]:
    durations = [int(c.get("duration_ms") or 0) for c in calls]
    errors = [c for c in calls if c.get("status") == "error"]
    span_s = None
    if len(calls) > 1:
        first, last = (datetime.fromisoformat(calls[i]["ts"]) for i in (0, -1))
        span_s = round((last - first).total_seconds())
    return {
        "calls": len(calls),
        "calls_by_tool": dict(Counter(c.get("tool") for c in calls).most_common()),
        "errors": len(errors),
        "errors_by_code": dict(Counter(c.get("error_code") or "?" for c in errors).most_common()),
        "tool_time_s": round(sum(durations) / 1000, 1),
        "slowest_call_s": round(max(durations, default=0) / 1000, 1),
        "median_call_ms": round(statistics.median(durations)) if durations else None,
        "first_to_last_call_s": span_s,
    }


# --- chỗ kỹ sư sửa -----------------------------------------------------------------------------


def edited(entity: dict[str, Any]) -> bool:
    meta = entity.get("meta") or {}
    return meta.get("origin") == "engineer" or bool(meta.get("locked_fields"))


def engineer_edits(drafts: dict[str, dict[str, Any] | None]) -> dict[str, Any]:
    payload = {s: ((drafts.get(s) or {}).get("payload") or {}) for s in STAGES}
    circuits = [c for c in payload["panels"].get("circuits") or [] if c.get("kind") != "spare"]
    circuit_ids = {str(c["circuit_id"]) for c in circuits}
    touched: set[str] = {str(c["circuit_id"]) for c in circuits if edited(c)}
    touched |= {
        str(r["owner_id"])
        for r in payload["routing"].get("routes") or []
        if r.get("owner_type") == "circuit" and edited(r)
    }
    touched |= {
        str(line["owner_id"])
        for line in payload["sizing"].get("lines") or []
        if line.get("owner_type") == "circuit" and edited(line)
    }
    touched &= circuit_ids
    devices = payload["devices"].get("devices") or []
    pct = round(100 * len(touched) / len(circuit_ids), 1) if circuit_ids else None
    return {
        "circuits": len(circuit_ids),
        "circuits_edited_by_engineer": len(touched),
        "circuits_edited_pct": pct,
        "meets_edit_threshold": pct is not None and pct < EDIT_THRESHOLD_PCT,
        "devices": len(devices),
        "devices_edited_by_engineer": sum(1 for d in devices if edited(d)),
        "panels_edited_by_engineer": sum(
            1 for p in payload["panels"].get("panels") or [] if edited(p)
        ),
    }


def revision_actors(history: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, int]]:
    """Số revision theo người tạo, từng stage (``created_by``)."""
    return {
        stage: dict(Counter(str(r.get("created_by") or "?") for r in rows).most_common())
        for stage, rows in history.items()
    }


def handcalc_rows(
    sizing: dict[str, Any] | None, panels: dict[str, Any] | None, seed: int
) -> list[dict[str, Any]]:
    lines = [
        ln
        for ln in ((sizing or {}).get("payload") or {}).get("lines") or []
        if ln.get("owner_type") == "circuit"
    ]
    names = {
        str(c["circuit_id"]): c.get("name")
        for c in ((panels or {}).get("payload") or {}).get("circuits") or []
    }
    sample = sorted(
        random.Random(seed).sample(lines, min(HANDCALC_SAMPLE, len(lines))),
        key=lambda ln: names.get(str(ln["owner_id"])) or "",
    )
    rows = []
    for line in sample:
        rows.append(
            {
                "circuit_id": line["owner_id"],
                "circuit_name": names.get(str(line["owner_id"])) or "",
                "length_m": line.get("length_m"),
                "ib_a_engine": line.get("ib_a"),
                "in_a_engine": (line.get("protection") or {}).get("in_a"),
                "phase_mm2_engine": (line.get("cable") or {}).get("phase_mm2"),
                "du_total_pct_engine": (line.get("voltage_drop") or {}).get("du_total_pct"),
                "ib_a_hand": "",
                "in_a_hand": "",
                "phase_mm2_hand": "",
                "du_total_pct_hand": "",
            }
        )
    return rows


def handcalc_check(path: Path) -> dict[str, Any] | None:
    """Đọc lại bảng đã điền: sai lệch lớn nhất (%) của từng đại lượng so với tính tay."""
    if not path.exists():
        return None
    worst: dict[str, float] = {}
    filled = 0
    with path.open(encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            for key in ("ib_a", "in_a", "phase_mm2", "du_total_pct"):
                hand, engine = row.get(f"{key}_hand"), row.get(f"{key}_engine")
                if not hand or not engine or float(hand) == 0:
                    continue
                filled += 1
                worst[key] = max(
                    worst.get(key, 0.0), abs(float(engine) - float(hand)) / abs(float(hand)) * 100
                )
    if not filled:
        return None
    return {
        "max_deviation_pct": {k: round(v, 2) for k, v in worst.items()},
        "meets_2pct": all(v < 2 for v in worst.values()),
    }


# --- chạy ---------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", required=True)
    parser.add_argument("--host", required=True, help="claude-desktop, claude-code, chatgpt…")
    parser.add_argument("--ifc", default="", help="nhãn file IFC, ví dụ nha-3-tang")
    parser.add_argument("--log", type=Path, default=ROOT / "data" / "logs" / "app.jsonl")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "measurements")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)

    settings = Settings()
    from database.revision_store import RevisionStore
    from database.supabase_client import get_supabase_client

    revisions = RevisionStore(get_supabase_client(settings))
    drafts = {s: revisions.latest(args.project, s) for s in STAGES}
    statuses = {s: str(revisions.stage_state(args.project, s).status) for s in (*STAGES, "export")}
    history = {s: revisions.history(args.project, s) for s in STAGES}

    result = {
        "project_id": args.project,
        "host": args.host,
        "ifc": args.ifc,
        "measured_at": datetime.now().isoformat(timespec="seconds"),
        "stages": statuses,
        "completed": statuses.get("export") == "approved",
        "tool_calls": call_stats(tool_calls(args.log, args.project)),
        "engineer_edits": engineer_edits(drafts),
        "revisions_by_actor": revision_actors(history),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    stem = args.out / f"{args.project}-{args.host}"
    handcalc = stem.with_name(stem.name + "-handcalc.csv")
    if not handcalc.exists():
        rows = handcalc_rows(drafts["sizing"], drafts["panels"], args.seed)
        if rows:
            with handcalc.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    result["handcalc_file"] = str(handcalc) if handcalc.exists() else None
    result["handcalc"] = handcalc_check(handcalc)
    stem.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    calls, edits = result["tool_calls"], result["engineer_edits"]
    hand = result["handcalc"]
    print(f"Đã ghi {stem.with_suffix('.json')}")
    print(
        "| IFC | Host | Xong luồng | Tool call | Lỗi tool | Thời gian tool (s) | Từ đầu tới cuối (s) | Mạch kỹ sư sửa | Lệch tính tay lớn nhất |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    print(
        f"| {args.ifc} | {args.host} | {'có' if result['completed'] else 'chưa'} | {calls['calls']} | "
        f"{calls['errors']} {calls['errors_by_code'] or ''} | {calls['tool_time_s']} | {calls['first_to_last_call_s']} | "
        f"{edits['circuits_edited_by_engineer']}/{edits['circuits']} ({edits['circuits_edited_pct']} %) | "
        f"{(hand or {}).get('max_deviation_pct') or 'chưa điền'} |"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
