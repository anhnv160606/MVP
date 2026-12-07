"""Khớp từ khóa playbook với tên phần tử/phòng IFC: bỏ dấu, chữ thường, khớp theo **từ** liền nhau.

"BẾP + ĂN" → tokens ['bep', 'an']; từ khóa "an" khớp, nhưng không khớp "BAN CÔNG" (token 'ban').
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable


def normalize(text: str | None) -> str:
    """Bỏ dấu tiếng Việt (kể cả đ), chữ thường, mọi ký tự không phải chữ/số thành khoảng trắng."""
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    plain = "".join(
        c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn"
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.casefold()).split())


def tokens(text: str | None) -> list[str]:
    return normalize(text).split()


def phrase_in(phrase: str, words: list[str]) -> bool:
    """Các từ của ``phrase`` xuất hiện liền nhau trong ``words``."""
    needle = tokens(phrase)
    if not needle:
        return False
    size = len(needle)
    return any(words[i : i + size] == needle for i in range(len(words) - size + 1))


def matches_any(keywords: Iterable[str], *texts: str | None) -> bool:
    words = tokens(" | ".join(t for t in texts if t))
    return any(phrase_in(keyword, words) for keyword in keywords)
