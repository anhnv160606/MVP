"""Hướng dẫn xử lý theo mã lỗi (docs/agent-flow.md §6.10, M57).

Nội dung chỉ nằm ở ``plugin/skills/*/references/errors.md``, mỗi mã một mục ``## MÃ_LỖI``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "plugin" / "skills"
SECTION = re.compile(r"^## ([A-Z][A-Z0-9_]*)\n(.*?)(?=^## |\Z)", re.DOTALL | re.MULTILINE)


def read_guides(folder: Path = SKILLS) -> dict[str, str]:
    """Mã → nội dung mục. Một mã có hai mục là lỗi soạn thảo: không biết theo mục nào."""
    found: dict[str, str] = {}
    for path in sorted(folder.glob("*/references/errors.md")):
        for code, text in SECTION.findall(path.read_text(encoding="utf-8")):
            if code in found:
                raise ValueError(f"Mã {code} có hai mục hướng dẫn")
            found[code] = text.strip()
    return found


def guides_of(skills: Iterable[str]) -> dict[str, str]:
    """Mọi mục của các skill này (tab Dev, M60)."""
    found: dict[str, str] = {}
    for skill in skills:
        path = SKILLS / skill / "references" / "errors.md"
        found |= {
            code: text.strip() for code, text in SECTION.findall(path.read_text(encoding="utf-8"))
        }
    return found


@lru_cache(maxsize=1)
def _guides() -> dict[str, str]:
    return read_guides()


def guides_for(codes: Iterable[str]) -> dict[str, str]:
    """Các mục có hướng dẫn, theo thứ tự được hỏi. Mã chưa có hướng dẫn thì không có mặt."""
    known = _guides()
    return {code: known[code] for code in dict.fromkeys(codes) if code in known}
