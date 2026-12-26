"""Lớp revision tạm trong RAM (docs/agent-flow.md §5.1, §5.2): đọc từ Supabase, ghi vào RAM.

Trong ``with overlay(project_id)``, ``RevisionStore`` và ``ContextStore`` của project đó lưu vào lớp này
thay vì gọi RPC, nên engine và editor chạy y như thật. Bên ngoài quyết định lưu cả đợt trong một
transaction (``design_save_batch``) hay bỏ (tính thử). Đổi trạng thái stage, duyệt, mở lại bị từ chối.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from contracts.common import Stage, canonical_hash
from database.errors import VersionConflict


@dataclass
class RevisionOverlay:
    project_id: str
    rows: dict[Stage, list[dict[str, Any]]] = field(default_factory=dict)
    items: list[dict[str, Any]] = field(default_factory=list)  # tham số p_items, đúng thứ tự lưu
    contexts: dict[tuple[Stage, str], dict[str, Any]] = field(default_factory=dict)

    @property
    def stages(self) -> list[Stage]:
        return [stage for stage in Stage if self.rows.get(stage)]

    def base_version(self, stage: Stage) -> int | None:
        """Version trong DB mà đợt này sửa tiếp; ``None``: stage chưa có bản nháp."""
        parent = self.rows[stage][0]["parent_version"]
        return None if parent is None else int(parent)

    def latest(self, stage: Stage) -> dict[str, Any] | None:
        rows = self.rows.get(stage)
        return copy.deepcopy(rows[-1]) if rows else None

    def get(self, stage: Stage, version: int) -> dict[str, Any] | None:
        found = next((r for r in self.rows.get(stage, []) if r["version"] == version), None)
        return copy.deepcopy(found)

    def save(
        self,
        stage: Stage,
        row: Mapping[str, Any],
        expected_version: int | None,
        head: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Như RPC ``design_save_revision``; ``head`` là bản mới nhất (RAM hoặc DB)."""
        for saved in self.rows.get(stage, []):
            if saved["request_id"] == row["request_id"]:
                if saved["payload_hash"] == row["payload_hash"]:
                    return {"status": "existing", "row": copy.deepcopy(saved)}
                raise VersionConflict("Lưu revision tạm: request_id đã dùng cho nội dung khác")
        current = 0 if head is None else int(head["version"])
        if (expected_version or 0) != current:
            raise VersionConflict(
                "Lưu revision tạm: VERSION_CONFLICT (expected_version)",
                {"reason": "expected_version", "current_version": current},
            )
        plan_id = str(head["plan_id"]) if head else str(row.get("plan_id") or uuid.uuid4())
        params = {**copy.deepcopy(dict(row)), "plan_id": plan_id}
        saved = {
            **params,
            "project_id": self.project_id,
            "stage": str(stage),
            "version": current + 1,
            "parent_version": current or None,
            "reviewed_by": None,
            "reviewed_at": None,
            "applied_at": None,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self.rows.setdefault(stage, []).append(saved)
        self.items.append({"stage": str(stage), "row": params, "expected_version": current or None})
        return {"status": "created", "row": copy.deepcopy(saved)}

    def replace_payload(self, stage: Stage, payload: Mapping[str, Any]) -> None:
        """Đổi nội dung bản vừa lưu vào lớp tạm mà kết quả kiểm tra vẫn đúng (chỉ khóa, nguồn)."""
        digest = canonical_hash(payload)
        item = next(i for i in reversed(self.items) if i["stage"] == str(stage))
        for row in (self.rows[stage][-1], item["row"]):
            row["payload"] = copy.deepcopy(dict(payload))
            row["payload_hash"] = digest
            row["validation"] = {**row["validation"], "validated_payload_hash": digest}


_ACTIVE: ContextVar[RevisionOverlay | None] = ContextVar("revision_overlay", default=None)


def active_overlay(project_id: str | None = None) -> RevisionOverlay | None:
    """Lớp tạm đang bật (của ``project_id`` nếu có truyền); ``asyncio.to_thread`` mang theo context."""
    found = _ACTIVE.get()
    if found is None or (project_id is not None and found.project_id != project_id):
        return None
    return found


@contextmanager
def overlay(project_id: str) -> Iterator[RevisionOverlay]:
    if _ACTIVE.get() is not None:
        raise RuntimeError("Không lồng hai lớp revision tạm")
    layer = RevisionOverlay(project_id)
    token = _ACTIVE.set(layer)
    try:
        yield layer
    finally:
        _ACTIVE.reset(token)


def refuse_in_overlay(project_id: str, action: str) -> None:
    if active_overlay(project_id) is not None:
        raise RuntimeError(f"{action} không được gọi khi đang ghi vào lớp revision tạm")
