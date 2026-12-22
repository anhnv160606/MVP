"""Bộ nhớ đệm ``BuildingReader`` dùng chung trong một tiến trình (Workbench lag, V16).

Mỗi lần mở ``BuildingReader`` là đọc lại cả file IFC (``ifcopenshell.open``) và tính lại hình khối
phòng. Với file kiến trúc lớn việc đó mất hàng chục giây, nên trước đây mỗi thao tác sửa trên
Workbench (sửa thiết bị, mở bảng hỏi, tải tên phòng) đều chậm. Reader được giữ theo
``(đường dẫn, model_revision, quy tắc nhận diện phòng)``; ``model_revision`` là SHA-256 của file nên
file đổi thì khóa đổi. Cache chỉ nằm trong RAM, xóa được và tự dựng lại (AGENTS.md §3).
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import Path

from contracts.common import canonical_hash
from contracts.playbook import ObjectRule
from ifc_engine.reader import BuildingReader

MAX_READERS = 2  # file lớn chiếm vài trăm MB RAM mỗi reader

_lock = threading.Lock()
_readers: OrderedDict[tuple[str, str, str], BuildingReader] = OrderedDict()


def shared_reader(
    path: str | Path, model_revision: str, object_rules: Iterable[ObjectRule] = ()
) -> BuildingReader:
    """Reader dùng chung; tạo mới khi chưa có hoặc file trong workspace đã bị xóa (cache dọn)."""
    rules = sorted(object_rules, key=lambda r: r.rule_id)
    key = (
        str(Path(path).resolve()),
        model_revision,
        canonical_hash([r.model_dump(mode="json") for r in rules]),
    )
    with _lock:
        reader = _readers.get(key)
        if reader is None or not Path(path).exists():
            reader = BuildingReader(path, model_revision, rules)
            _readers[key] = reader
        _readers.move_to_end(key)
        while len(_readers) > MAX_READERS:
            _readers.popitem(last=False)
        return reader


def clear() -> None:
    with _lock:
        _readers.clear()
