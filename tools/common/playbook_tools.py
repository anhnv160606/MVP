"""Tool dùng chung đọc playbook đã ghim (docs/architecture.md §8.6).

Mọi tool đọc từ ``PlaybookSnapshot`` đã ghim cho lượt chạy (bind ``snapshot`` lúc đăng ký), không
đọc Supabase trực tiếp → kết quả tái lập được. Giá trị chưa ``'Đã phê duyệt'`` sinh issue
``PLAYBOOK_UNVERIFIED`` (warning); mã tham số không có sinh ``PLAYBOOK_MISSING_DATA``.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from pydantic import JsonValue

from contracts.common import ErrorCode, Issue, MissingData, Page, Severity, ToolResult
from contracts.playbook import (
    APPROVED_STATUS,
    CatalogItem,
    DesignParameter,
    GetParametersOutput,
    PlaybookSnapshot,
    QueryCatalogOutput,
)


def unverified_issues(
    entries: Iterable[tuple[str, str, str, str | None]],
) -> list[Issue]:
    """``(entity_type, entity_id, verification_status, assumption_note)`` → issue cảnh báo."""
    issues: list[Issue] = []
    for entity_type, entity_id, status, note in entries:
        if status == APPROVED_STATUS:
            continue
        data: dict[str, JsonValue] = {"verification_status": status}
        if note:
            data["assumption_note"] = note
        issues.append(
            Issue(
                code=ErrorCode.PLAYBOOK_UNVERIFIED,
                severity=Severity.WARNING,
                message=f"Giá trị playbook {entity_id} chưa được phê duyệt ({status}).",
                entity_type=entity_type,
                entity_id=entity_id,
                rule_id=entity_id,
                data=data,
            )
        )
    return issues


def playbook_get_parameters(
    snapshot: PlaybookSnapshot, group: str | None = None, codes: list[str] | None = None
) -> ToolResult[GetParametersOutput]:
    """Read pinned design parameters (table tham_so_thiet_ke) of this run's playbook snapshot. Filter by group (sut_ap, ngan_mach, phan_mach, tuyen_day, du_phong, vi_tri_tu, lap_day, vong_lap) and/or exact codes. Unapproved values carry PLAYBOOK_UNVERIFIED; unknown codes carry PLAYBOOK_MISSING_DATA. Never assume a missing value."""
    selected: list[DesignParameter] = [
        parameter
        for code, parameter in sorted(snapshot.parameters.items())
        if (group is None or parameter.group == group) and (codes is None or code in codes)
    ]
    missing_codes = sorted(set(codes or ()) - set(snapshot.parameters))
    if group is not None and codes is None and not selected:
        missing = [
            MissingData(
                field=f"group:{group}",
                source="playbook",
                reason="Playbook không có tham số thuộc nhóm này",
            )
        ]
    else:
        missing = [
            MissingData(
                entity_type="parameter",
                entity_id=code,
                field=code,
                source="playbook",
                reason="Tham số chưa có trong tham_so_thiet_ke",
            )
            for code in missing_codes
        ]
    issues = [
        Issue(
            code=ErrorCode.PLAYBOOK_MISSING_DATA,
            severity=Severity.ERROR,
            message=f"Playbook thiếu dữ liệu: {item.field}. Cần kỹ sư bổ sung, không tự giả định.",
            entity_type=item.entity_type,
            entity_id=item.entity_id,
            rule_id=item.entity_id,
        )
        for item in missing
    ]
    issues += unverified_issues(
        ("parameter", p.code, p.verification_status, p.assumption_note) for p in selected
    )
    return ToolResult[GetParametersOutput](
        status="partial" if missing else "ok",
        data=GetParametersOutput(playbook_revision=snapshot.playbook_revision, parameters=selected),
        issues=issues,
        missing_data=missing,
    )


def _matches(item: CatalogItem, filters: dict[str, JsonValue]) -> bool:
    for key, expected in filters.items():
        if key.endswith("_min") or key.endswith("_max"):
            name, bound = key[:-4], key[-3:]
            value = item.specs.get(name)
            if not isinstance(value, int | float) or not isinstance(expected, int | float):
                return False
            if (bound == "min" and value < expected) or (bound == "max" and value > expected):
                return False
        elif item.specs.get(key) != expected:
            return False
    return True


def playbook_query_catalog(
    snapshot: PlaybookSnapshot,
    category: Literal["cable", "protective_device", "cabinet", "conduit", "tray", "fitting"],
    filters: dict[str, JsonValue] | None = None,
    offset: int = 0,
    limit: int = 20,
) -> ToolResult[QueryCatalogOutput]:
    """Query the pinned playbook catalog (cable, protective_device, cabinet, conduit, tray, fitting) to explain choices or suggest alternatives. filters match spec keys exactly (e.g. {"kind": "mcb"}); suffix _min/_max bounds a numeric spec (e.g. {"in_a_min": 16}). Items with missing numbers are 'Cần xác minh' and carry PLAYBOOK_UNVERIFIED."""
    filters = dict(filters or {})
    if offset < 0 or not 1 <= limit <= 100:
        raise ValueError("offset phải ≥ 0; limit trong 1..100")
    pool = [item for item in snapshot.catalog if item.category == category]
    known = {key for item in pool for key in item.specs}
    unknown = sorted(
        key
        for key in filters
        if key not in known
        and not ((key.endswith("_min") or key.endswith("_max")) and key[:-4] in known)
    )
    if unknown:
        raise ValueError(f"Bộ lọc không hợp lệ {unknown}; khóa hợp lệ: {sorted(known)}")
    matched = [item for item in pool if _matches(item, filters)]
    page_items = matched[offset : offset + limit]
    next_offset = offset + limit if offset + limit < len(matched) else None
    return ToolResult[QueryCatalogOutput](
        status="ok",
        data=QueryCatalogOutput(playbook_revision=snapshot.playbook_revision, items=page_items),
        issues=unverified_issues(
            ("catalog_item", item.catalog_id, item.verification_status, item.assumption_note)
            for item in page_items
        ),
        page=Page(offset=offset, limit=limit, total=len(matched), next_offset=next_offset),
    )


def register_playbook_tools(registry: Any, snapshot: PlaybookSnapshot) -> None:
    """Đăng ký ``playbook_get_parameters``/``playbook_query_catalog`` (kind ``agent``) bind vào
    snapshot đã ghim của lượt chạy. Toolset của stage quyết định tool nào lộ ra cho Agent (§7.2)."""
    registry.add(playbook_get_parameters, bound={"snapshot": snapshot})
    registry.add(playbook_query_catalog, bound={"snapshot": snapshot})
