"""Khóa sau khi AI sửa bản nháp (docs/agent-flow.md §5.3, M40).

Trong lúc sửa, editor vẫn khóa tạm trường AI vừa đổi để engine tính theo đúng lựa chọn đó (thứ tự thiết bị,
cáp, pha). Lúc lưu mới chốt: AI tự chỉnh thì gỡ khóa mới; kỹ sư yêu cầu thì thành khóa của kỹ sư.
``agent_locked_fields`` có từ trước giữ nguyên. Hai ngoại lệ:

- Trục đứng luôn giữ ở ``agent_locked_fields``: engine phải giữ trục đã chọn, còn xác nhận trục là việc của
  kỹ sư trên Workbench (``RISER_UNCONFIRMED``).
- Tên AI tự đặt cũng giữ ở đó: engine đặt lại tên ở **mọi** lần lưu nên không khóa là mất ngay.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from contracts.common import Stage
from engines.routing.run import RISER_LOCK
from workflow.change_list import SECTIONS

LOCKS = ("locked_fields", "agent_locked_fields")


def _at(entity: Mapping[str, Any], path: str) -> Any:
    node: Any = entity
    for part in path.split("."):
        node = node.get(part) if isinstance(node, Mapping) else None
    return node


def settle_agent_locks(
    stage: Stage, before: Mapping[str, Any] | None, after: Mapping[str, Any], basis: str
) -> dict[str, Any]:
    """Payload mới với khóa đã chốt theo ``basis``."""
    result = copy.deepcopy(dict(after))
    for section in SECTIONS[stage]:
        old = {str(e[section.id_field]): e for e in (before or {}).get(section.key) or []}
        for entity in result.get(section.key) or []:
            meta = entity.get("meta") or {}
            mine = set(meta.get("agent_locked_fields") or []) - {RISER_LOCK}
            if basis == "own_initiative":
                mine.discard("name")
            if not mine:
                continue
            previous = old.get(str(entity[section.id_field]))
            had = set(((previous or {}).get("meta") or {}).get("agent_locked_fields") or [])
            if basis == "own_initiative":
                settled = mine - had
                for key in LOCKS:
                    meta[key] = sorted(set(meta[key]) - settled)
                continue
            settled = {p for p in mine if p not in had or _at(previous or {}, p) != _at(entity, p)}
            if settled:
                meta["agent_locked_fields"] = sorted(set(meta["agent_locked_fields"]) - settled)
                meta["origin"] = "engineer"
    return result
