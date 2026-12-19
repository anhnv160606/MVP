"""Đọc dữ liệu phiếu khảo sát từ migration (chỉ dùng cho test, không mạng, không Excel).

Migration ``20261208000000_questionnaire_survey.sql`` ghi mỗi dòng ``values`` trên một dòng với
literal đơn giản (chuỗi, số, null, true/false, ``array[...]::text[]``, ``'{}'::text[]``,
``'...'::jsonb``), nên test đọc thẳng dữ liệu thật thay vì chép lại.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
MIGRATION = MIGRATIONS / "20261208000000_questionnaire_survey.sql"
ONE_RUN_MIGRATION = MIGRATIONS / "20261217000000_one_run_engines.sql"  # M12–M15
SURVEY_TABLES = ("muc_khao_sat", "cau_hoi_khao_sat", "lua_chon_khao_sat", "quy_tac_dien_san")
_INSERT = re.compile(r"insert into (\w+) \(([^)]*)\) values\n(.*?)\non conflict", re.S)
_NUMBER = re.compile(r"-?\d+(\.\d+)?")


def _string(text: str, i: int) -> tuple[str, int]:
    assert text[i] == "'"
    out, i = [], i + 1
    while True:
        if text[i] == "'":
            if i + 1 < len(text) and text[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), i + 1
        out.append(text[i])
        i += 1


def _value(text: str, i: int) -> tuple[Any, int]:
    if text.startswith("array[", i):
        items, i = [], i + len("array[")
        while text[i] != "]":
            if text[i] in ", ":
                i += 1
                continue
            item, i = _string(text, i)
            items.append(item)
        i += 1
        assert text.startswith("::text[]", i)
        return items, i + len("::text[]")
    if text[i] == "'":
        raw, i = _string(text, i)
        if text.startswith("::jsonb", i):
            return json.loads(raw), i + len("::jsonb")
        if text.startswith("::text[]", i):
            assert raw == "{}"
            return [], i + len("::text[]")
        return raw, i
    for word, value in (("null", None), ("true", True), ("false", False)):
        if text.startswith(word, i):
            return value, i + len(word)
    match = _NUMBER.match(text, i)
    assert match, text[i : i + 40]
    number = match.group(0)
    return (float(number) if "." in number else int(number)), match.end()


def _row(line: str) -> list[Any]:
    line = line.strip().rstrip(",")
    assert line.startswith("(") and line.endswith(")"), line[:60]
    body, values, i = line[1:-1], [], 0
    while i < len(body):
        if body[i] in ", ":
            i += 1
            continue
        value, i = _value(body, i)
        values.append(value)
    return values


@cache
def migration_rows(path: Path = MIGRATION) -> dict[str, tuple[dict[str, Any], ...]]:
    """Mọi khối ``insert`` của migration → {bảng: các dòng}."""
    text = path.read_text(encoding="utf-8")
    tables: dict[str, list[dict[str, Any]]] = {}
    for table, columns, body in _INSERT.findall(text):
        names = [c.strip() for c in columns.split(",")]
        for line in body.splitlines():
            if line.strip():
                values = _row(line)
                assert len(values) == len(names), (table, line[:80])
                tables.setdefault(table, []).append(dict(zip(names, values, strict=True)))
    return {name: tuple(rows) for name, rows in tables.items()}
