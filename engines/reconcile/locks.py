"""Trường khóa làm kết quả tính lại không đạt → ``LOCK_CONFLICT`` (docs/agent-flow.md §4.2)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from contracts.common import EntityMeta, ErrorCode, Issue, Severity
from contracts.locks import overlaps


def lock_violations(
    entities: Iterable[tuple[str, str, str, EntityMeta]],
    issues: Iterable[Issue],
    relevant: Mapping[str, tuple[str, ...]],
) -> list[Issue]:
    """``entities``: (loại, id trong issue, tên hiển thị, meta). Thực thể còn lỗi mà có khóa ở một trường
    trong ``relevant[loại]`` → một issue nêu trường nào và vì sao. Hệ thống không tự mở khóa."""
    errors: dict[str, list[Issue]] = {}
    already: set[str] = set()
    for issue in issues:
        if issue.severity != Severity.ERROR or issue.entity_id is None:
            continue
        if issue.code == ErrorCode.LOCK_CONFLICT:
            already.add(issue.entity_id)
        else:
            errors.setdefault(issue.entity_id, []).append(issue)
    found = []
    for entity_type, entity_id, name, meta in entities:
        fields = [
            f for f in meta.locked_fields if any(overlaps(f, p) for p in relevant[entity_type])
        ]
        causes = errors.get(entity_id)
        if not fields or not causes or entity_id in already:
            continue
        found.append(
            Issue(
                code=ErrorCode.LOCK_CONFLICT,
                severity=Severity.ERROR,
                message=f"{name}: trường đã khóa ({', '.join(fields)}) không còn đạt sau khi tính lại. "
                + "; ".join(dict.fromkeys(c.message for c in causes)),
                entity_type=entity_type,
                entity_id=entity_id,
                data={
                    "locked_fields": list(fields),
                    "causes": sorted({str(c.code) for c in causes}),
                },
            )
        )
    return found
