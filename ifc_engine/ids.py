"""GlobalId tất định cho phần tử do hệ thống sinh (AGENTS.md §3, docs/architecture.md §6.4).

``deterministic_global_id(project_id, stage, entity_id, role)`` = UUIDv5 của chuỗi ghép → nén 22 ký tự
IFC. Cùng đầu vào → cùng GlobalId, nên sinh layer/gộp nhiều lần cho cùng kết quả.
"""

from __future__ import annotations

import uuid

import ifcopenshell.guid

# Namespace cố định của dự án (không đổi, đổi sẽ làm mọi GlobalId đã sinh thay đổi).
GLOBAL_ID_NAMESPACE = uuid.UUID("0b8f8f5e-3c8a-5d2e-9f1d-6a7c2e4b9d10")


def deterministic_uuid(*parts: str) -> uuid.UUID:
    if not parts or any(not isinstance(p, str) or p == "" for p in parts):
        raise ValueError("Cần ít nhất một phần định danh không rỗng")
    return uuid.uuid5(GLOBAL_ID_NAMESPACE, "\x1f".join(parts))


def deterministic_global_id(*parts: str) -> str:
    """GlobalId IFC (22 ký tự) tất định từ các phần định danh, ví dụ (project, stage, entity, role)."""
    return ifcopenshell.guid.compress(deterministic_uuid(*parts).hex)
