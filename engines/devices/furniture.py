"""Phân loại nội thất IFC theo ``nhan_dien_noi_that`` (F045, docs/architecture.md §10.10). Thuần.

Khớp từ khóa (không dấu, theo từ) trên Name / ObjectType / tên kiểu và bản tách chữ hoa - số
("TuLanh2Canh" → "Tu Lanh 2 Canh") vì họ Revit hay đặt tên dính liền. Xét quy tắc theo ``priority``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from contracts.placement import FurnitureItem
from contracts.playbook import FurnitureRule
from engines.textmatch import matches_any

_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])")


def split_camel(text: str | None) -> str | None:
    return _CAMEL.sub(" ", text) if text else None


def _texts(*texts: str | None) -> list[str | None]:
    return [*texts, *(split_camel(t) for t in texts)]


def furniture_rule(
    texts: Sequence[str | None], rules: Sequence[FurnitureRule]
) -> FurnitureRule | None:
    """Quy tắc đầu tiên (theo ``priority``, mã) khớp một trong các chuỗi."""
    expanded = _texts(*texts)
    for rule in sorted(rules, key=lambda r: (r.priority, r.rule_id)):
        if matches_any(rule.keywords, *expanded):
            return rule
    return None


# Nội thất rời (IFC4: IfcFurniture, IfcSystemFurnitureElement ⊂ IfcFurnishingElement) luôn được đọc để
# ổ bổ sung không rơi sau tủ/giường; lớp khác (thiết bị vệ sinh, proxy) chỉ đọc khi khớp quy tắc.
FURNISHING_CLASSES = ("IfcFurniture", "IfcFurnishingElement", "IfcSystemFurnitureElement")


def accepts(
    rules: Sequence[FurnitureRule],
) -> Callable[[str, str | None, str | None, str | None], bool]:
    """Bộ lọc (lớp IFC, name, object_type, type_name) dùng khi đọc nội thất từ IFC."""

    def accept(
        ifc_class: str, name: str | None, object_type: str | None, type_name: str | None
    ) -> bool:
        if ifc_class in FURNISHING_CLASSES:
            return True
        return furniture_rule((name, object_type, type_name), rules) is not None

    return accept


def classify(
    items: Sequence[FurnitureItem], rules: Sequence[FurnitureRule]
) -> dict[str, FurnitureRule]:
    """GlobalId → quy tắc nhận diện; phần tử không khớp quy tắc nào bị bỏ."""
    found: dict[str, FurnitureRule] = {}
    for item in sorted(items, key=lambda i: i.element_id):
        rule = furniture_rule((item.name, item.object_type, item.type_name), rules)
        if rule is not None:
            found[item.element_id] = rule
    return found
