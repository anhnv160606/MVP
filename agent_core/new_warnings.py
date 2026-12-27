"""Cảnh báo mới sinh ra trong lượt (docs/agent-flow.md §6.10, M56).

Chỉ để báo kỹ sư một lần khi lượt kết thúc: không gửi model sửa, không tính vào số lần sửa của M55.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence

from agent_core.repairs import NewErrors, Row
from contracts.agent import ChatMessage

SHOWN = 3
FIND_TEXT = " Bạn có muốn tôi tìm phương án tốt hơn không?"

Warnings = Mapping[str, Mapping[str, Sequence[Row]]]  # HostTools.draft_warnings
Named = set[tuple[str, str | None]]  # (mã, id)


class NewWarnings:
    """Nhận diện, mốc so và cách đếm ống/máng dùng chung với lỗi mới của M55."""

    def __init__(self) -> None:
        self._stored, self._measured = NewErrors(), NewErrors()

    def check(self, found: Warnings) -> None:
        self._stored.check(found["stored"])
        # lúc mở lượt chưa đo được thì lần đo được đầu tiên là mốc: không báo nhầm cảnh báo cũ
        self._measured.check(found["measured"])

    def for_engineer(self, named: Named, labels: Mapping[str, str]) -> str:
        """Rỗng khi không có gì mới. ``named``: vấn đề model đã thấy trong danh sách tự rà của lượt."""
        texts: list[str] = []
        total = 0
        # số đo trước: đó là loại engine tìm được phương án
        for watched in (self._measured, self._stored):
            watched.labels = labels
            for found in watched.found.values():
                rows = [
                    row
                    for row in found.rows
                    if not row.get("settled") and (row["code"], row.get("entity_id")) not in named
                ]
                total += len(rows)
                texts += [watched.line(row) for row in rows]
                for rise in found.rises:
                    if any(code == rise.code for code, _ in named):
                        continue
                    total += rise.after - rise.before
                    texts.append(
                        f"cảnh báo ống/máng tăng từ {rise.before} lên {rise.after} ({rise.code})"
                    )
            if watched is self._measured:
                findable = bool(texts)
        if not texts:
            return ""
        if len(texts) > SHOWN:
            texts = [*texts[:SHOWN], f"và {len(texts) - SHOWN} mục nữa"]
        return (
            f"Có {total} cảnh báo mới so với lúc mở lượt: "
            + "; ".join(texts)
            + "."
            + FIND_TEXT * findable
        )


def named_in_reviews(messages: Iterable[ChatMessage]) -> Named:
    """Vấn đề có trong kết quả ``design_review``; id ống/máng đổi theo tuyến nên chỉ so mã."""
    named: Named = set()
    for message in messages:
        if message.tool_name != "design_review" or not message.ok:
            continue
        try:
            items = json.loads(message.content)["data"]["items"]
            for issue in [i for item in items for i in item.get("issues") or []]:
                if isinstance(issue, dict) and issue.get("code"):
                    named.add((str(issue["code"]), issue.get("entity_id")))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return named
