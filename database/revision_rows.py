"""Chuyển đổi thuần giữa contract revision và row/tham số RPC của ``design_revisions``.

Không truy cập mạng; dùng bởi ``RevisionStore`` (F002) và test hợp đồng cột SQL (F001).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import JsonValue

from contracts.common import (
    DesignReason,
    DesignRevision,
    RevisionDiff,
    RevisionRef,
    SourceRefs,
    ValidationReport,
    canonical_hash,
)

# Trường gửi trong p_row của RPC design_save_revision (§4.3).
REVISION_ROW_FIELDS: frozenset[str] = frozenset(
    {
        "plan_id",
        "request_id",
        "payload",
        "payload_hash",
        "schema_version",
        "source_refs",
        "validation",
        "diff",
        "design_reasons",
        "created_by",
        "restored_from",
        "review_status",
    }
)
# Cột chỉ có ở DB, không có trong contract DesignRevision.
DB_ONLY_COLUMNS: frozenset[str] = frozenset({"id"})


def revision_to_row(
    *,
    request_id: str,
    payload: Any,
    schema_version: int,
    source_refs: SourceRefs,
    validation: ValidationReport,
    diff: RevisionDiff,
    created_by: Literal["agent", "engineer", "system"],
    plan_id: str | None = None,
    design_reasons: Iterable[DesignReason] = (),
    restored_from: RevisionRef | None = None,
    review_status: Literal["draft", "pending_review"] = "pending_review",
) -> dict[str, JsonValue]:
    """Dựng ``p_row`` cho RPC ``design_save_revision``; ``payload_hash`` = ``canonical_hash``."""
    if not request_id or len(request_id) > 128:
        raise ValueError("request_id phải dài 1..128 ký tự")
    if schema_version < 1:
        raise ValueError("schema_version phải >= 1")
    payload_json = payload.model_dump(mode="json") if hasattr(payload, "model_dump") else payload
    row: dict[str, JsonValue] = {
        "plan_id": plan_id,
        "request_id": request_id,
        "payload": payload_json,
        "payload_hash": canonical_hash(payload_json),
        "schema_version": schema_version,
        "source_refs": source_refs.model_dump(mode="json"),
        "validation": validation.model_dump(mode="json"),
        "diff": diff.model_dump(mode="json"),
        "design_reasons": [reason.model_dump(mode="json") for reason in design_reasons],
        "created_by": created_by,
        "restored_from": restored_from.model_dump(mode="json") if restored_from else None,
        "review_status": review_status,
    }
    assert row.keys() == REVISION_ROW_FIELDS
    return row


def same_sources(row: Mapping[str, Any], refs: SourceRefs) -> bool:
    """Bản đã lưu có ghim đúng nguồn ``refs`` không (version stage trước, model, bảng hỏi, playbook).

    Khác nguồn thì phải lưu version mới dù nội dung không đổi, nếu không stage sẽ mãi là "cần cập
    nhật" (docs/agent-flow.md §3.2)."""

    def key(data: Mapping[str, Any]) -> tuple[Any, ...]:
        upstream = {
            str(r["stage"]): (str(r["plan_id"]), int(r["version"])) for r in data["upstream"]
        }
        return (
            upstream,
            data["model_revision"],
            data["questionnaire_revision"],
            data["playbook_revision"],
        )

    return key(SourceRefs.model_validate(row["source_refs"]).model_dump(mode="json")) == key(
        refs.model_dump(mode="json")
    )


def row_to_revision(row: Mapping[str, Any]) -> DesignRevision[Any]:
    """Đọc một dòng ``design_revisions`` (to_jsonb hoặc select *) thành contract."""
    data = {key: value for key, value in row.items() if key not in DB_ONLY_COLUMNS}
    for key in ("reviewed_at", "applied_at", "created_at"):
        if data.get(key) is not None:
            data[key] = str(data[key])
    for key in ("plan_id",):
        data[key] = str(data[key])
    return DesignRevision[Any].model_validate(data)
