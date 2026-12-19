"""Undo/Redo trên lịch sử revision (docs/architecture.md §8.3.2, F047). Logic thuần, không I/O.

Không có bảng riêng: trạng thái suy ra bằng cách phát lại các revision của stage. Undo/Redo là revision
**mới** (``restored_from`` = version nguồn, ``request_id`` bắt đầu ``undo:``/``redo:``), nên lịch sử không
bị sửa. Chỉ các lần kỹ sư sửa được undo; revision của Agent/hệ thống hoặc ``stage_reopen`` là mốc mới.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from contracts.common import EntityChange, RevisionDiff
from contracts.editing import DraftHistory

UNDO_PREFIX = "undo:"
REDO_PREFIX = "redo:"
EDIT_PREFIXES = ("modify:", "sizing:modify:")  # request_id của thao tác draft/operations

# section payload → (entity_type, trường id), khớp ENTITY_SECTIONS của từng stage.
_ENTITY_KEYS: dict[str, tuple[str, str]] = {
    "devices": ("device", "device_id"),
    "panels": ("panel", "panel_id"),
    "feeders": ("feeder", "feeder_id"),
    "circuits": ("circuit", "circuit_id"),
    "rcd_groups": ("rcd_group", "rcd_group_id"),
    "routes": ("route", "route_id"),
    "containments": ("containment", "containment_id"),
    "lines": ("line", "sizing_id"),
    "panel_selections": ("panel", "panel_id"),
    "containment_sizings": ("containment", "containment_id"),
}


def draft_history(rows: Iterable[Mapping[str, Any]]) -> DraftHistory:
    """``rows``: ``{version, created_by, request_id}`` của mọi revision trong stage."""
    undo: list[int] = []
    redo: list[int] = []
    current: int | None = None  # version mang nội dung đang hiển thị
    for row in sorted(rows, key=lambda r: int(r["version"])):
        request_id = str(row.get("request_id") or "")
        if request_id.startswith(UNDO_PREFIX) and undo and current is not None:
            redo.append(current)
            current = undo.pop()
        elif request_id.startswith(REDO_PREFIX) and redo and current is not None:
            undo.append(current)
            current = redo.pop()
        elif request_id.startswith(EDIT_PREFIXES) and row.get("created_by") == "engineer":
            if current is not None:
                undo.append(current)
            redo.clear()
            current = int(row["version"])
        else:  # Agent, hệ thống, đối soát, mở lại stage
            undo.clear()
            redo.clear()
            current = int(row["version"])
    return DraftHistory(
        undo_version=undo[-1] if undo else None,
        redo_version=redo[-1] if redo else None,
        undo_count=len(undo),
        redo_count=len(redo),
    )


def payload_diff(
    before: Mapping[str, Any], after: Mapping[str, Any], base_version: int
) -> RevisionDiff:
    """Diff giữa hai payload JSON đã lưu (bỏ ``meta``), cùng dạng diff của các stage."""
    changes: list[EntityChange] = []
    for section, (entity_type, id_field) in _ENTITY_KEYS.items():
        old = {str(e[id_field]): e for e in before.get(section) or []}
        new = {str(e[id_field]): e for e in after.get(section) or []}
        for key in sorted(set(old) | set(new)):
            if key not in new:
                changes.append(
                    EntityChange(entity_type=entity_type, entity_id=key, change="removed")
                )
            elif key not in old:
                changes.append(EntityChange(entity_type=entity_type, entity_id=key, change="added"))
            else:
                a, b = old[key], new[key]
                fields = sorted(f for f in set(a) | set(b) if f != "meta" and a.get(f) != b.get(f))
                if fields:
                    changes.append(
                        EntityChange(
                            entity_type=entity_type, entity_id=key, change="modified", fields=fields
                        )
                    )
    return RevisionDiff(base_version=base_version, changes=changes)
