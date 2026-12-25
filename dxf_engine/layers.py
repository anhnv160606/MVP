"""Đoán vai trò của layer theo tên (tiếng Việt không dấu hoặc tiếng Anh); kỹ sư sửa được."""

from __future__ import annotations

import re
import unicodedata
from typing import get_args

from contracts.building_draft import LayerRole

# Thứ tự có ý nghĩa: luật cụ thể đứng trước ("TUONG THAP" trước "TUONG").
_RULES: tuple[tuple[LayerRole, str], ...] = (
    ("ignore", "HATCH|KICH THUOC|DIM|DIMS|HOAN THIEN|DEFPOINTS|CAY XANH|MAI KHUAT"),
    ("room_boundary", "RANH PHONG|ROOM BOUNDARY|ROOM SEPARATION"),
    ("room_name", "TEN PHONG|ROOM NAME|ROOM|ROOMS"),
    ("low_wall", "TUONG THAP|TUONG LUNG|LOW WALL"),
    ("wall", "TUONG|WALL|WALLS"),
    ("column", "COT|COLUMN|COLUMNS|COLS"),
    ("door", "CUA DI|DOOR|DOORS"),
    ("window", "CUA SO|WINDOW|WINDOWS|GLAZ"),
    ("void", "THONG TANG|VOID"),
    ("stair_hidden", "THANG KHUAT"),
    ("stair", "THANG|CAU THANG|STAIR|STAIRS|STRS"),
    ("railing", "LAN CAN|RAILING|HRAL"),
    ("beam", "DAM|BEAM|BEAMS"),
    ("sanitary", "VE SINH|SANITARY|PFIX"),
    ("furniture", "NOI THAT|FURNITURE|FURN"),
    ("axis", "TRUC|AXIS|GRID"),
    ("title", "KHUNG TEN|TITLE|TTLB"),
    ("slab", "SAN|SLAB|FLOOR|FLOR"),
    ("note", "GHI CHU|NOTE|NOTES|TEXT|ANNO"),
)
_COMPILED = [(role, re.compile(rf"\b(?:{words})\b")) for role, words in _RULES]
ROLES: tuple[str, ...] = get_args(LayerRole)


def plain(text: str) -> str:
    """Bỏ dấu, viết hoa, gộp khoảng trắng: "MẶT BẰNG" → "MAT BANG"."""
    folded = unicodedata.normalize("NFD", text.replace("Đ", "D").replace("đ", "d"))
    kept = "".join(c for c in folded if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", kept).strip().upper()


def guess_role(layer: str) -> LayerRole:
    words = re.sub(r"[^A-Z0-9]+", " ", plain(layer)).strip()
    return next((role for role, pattern in _COMPILED if pattern.search(words)), "ignore")
