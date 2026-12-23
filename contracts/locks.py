"""Quy tắc khóa trường dùng chung cho mọi stage (docs/architecture.md §5.2, M25).

``locked_fields`` là mọi trường engine phải giữ khi chạy lại. ``agent_locked_fields`` là phần do host AI
sửa. Trường khóa còn lại là của kỹ sư: host AI không đổi, không xóa, không mở khóa được.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, TypeVar

from pydantic import BaseModel

from contracts.common import EntityMeta

AGENT_LOCK_REFUSAL = "Chỉ kỹ sư được khóa trường hoặc mở khóa trường kỹ sư đã khóa"
M = TypeVar("M", bound=BaseModel)
MetaLike = EntityMeta | Mapping[str, Any]


def overlaps(locked: str, path: str) -> bool:
    return locked == path or locked.startswith(path + ".") or path.startswith(locked + ".")


def lock_state(meta: MetaLike) -> dict[str, list[str]]:
    """Hai trường khóa của ``meta``, để chép nguyên sang ``meta`` mới."""
    data = meta if isinstance(meta, Mapping) else meta.__dict__
    return {
        "locked_fields": list(data.get("locked_fields") or []),
        "agent_locked_fields": list(data.get("agent_locked_fields") or []),
    }


def engineer_locks(meta: MetaLike) -> list[str]:
    state = lock_state(meta)
    return [f for f in state["locked_fields"] if f not in state["agent_locked_fields"]]


def engineer_locked(meta: MetaLike, path: str) -> bool:
    """Kỹ sư đã khóa ``path`` (hoặc trường cha/con của nó)."""
    return any(overlaps(lock, path) for lock in engineer_locks(meta))


def lock_update(meta: MetaLike, paths: Iterable[str], actor: str) -> dict[str, Any]:
    """Phần ``meta`` đổi sau khi ``actor`` sửa ``paths``: khóa các trường đó và ghi nguồn.

    Kỹ sư sửa trường host AI đã khóa thì khóa thành của kỹ sư. Host AI sửa thực thể còn khóa của kỹ sư
    thì nguồn vẫn là ``engineer``.
    """
    paths = set(paths)
    state = lock_state(meta)
    mine = set(state["agent_locked_fields"])
    if actor == "agent":
        mine |= paths - set(engineer_locks(meta))
        origin = "engineer" if engineer_locks(meta) else "agent"
    else:
        mine = {f for f in mine if not any(overlaps(f, p) for p in paths)}
        origin = "engineer"
    return {
        "origin": origin,
        "locked_fields": sorted({*state["locked_fields"], *paths}),
        "agent_locked_fields": sorted(mine),
    }


def lock_op_update(meta: MetaLike, op: str, path: str, actor: str) -> dict[str, list[str]] | None:
    """Hai trường khóa sau thao tác ``lock``/``unlock``; ``None`` khi ``actor`` không được làm.

    Kỹ sư khóa và mở khóa mọi trường. Host AI chỉ mở được khóa của chính mình (trả trường về cho engine).
    """
    if actor != "engineer" and (op == "lock" or engineer_locked(meta, path)):
        return None
    if op == "lock":
        update = lock_update(meta, [path], actor)
        return {key: update[key] for key in ("locked_fields", "agent_locked_fields")}
    return {key: sorted(set(fields) - {path}) for key, fields in lock_state(meta).items()}


def without_agent_locks(payload: M, sections: Iterable[str]) -> M:
    """Bản nền để kiểm khóa khi host AI sửa: chỉ còn khóa của kỹ sư."""
    return payload.model_copy(
        update={
            section: [
                e.model_copy(
                    update={
                        "meta": e.meta.model_copy(
                            update={
                                "locked_fields": engineer_locks(e.meta),
                                "agent_locked_fields": [],
                            }
                        )
                    }
                )
                for e in getattr(payload, section)
            ]
            for section in sections
        }
    )
