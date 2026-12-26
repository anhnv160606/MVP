"""Tiến trình con đọc trước hình học kiến trúc và ghi file cache (M34). Chạy bởi ``ArchitectureCache.warm``.

Phải là tiến trình riêng: ifcopenshell giữ GIL, đọc IFC Revit lớn ngay trong Workbench làm đứng mọi yêu cầu
khác (đo được có lúc 17 giây). Đầu vào là JSON ở stdin, không có khóa hay dữ liệu bí mật.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from contracts.playbook import ObjectRule
from ifc_engine.cached_reader import CachedReader
from tools.phase2.panel_location import storey_geometry
from tools.phase3.routing_graph import routing_model


def main() -> None:
    task = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    reader = CachedReader(
        task["path"],
        task["model_revision"],
        [ObjectRule.model_validate(rule) for rule in task["object_rules"]],
        playbook_revision=task["playbook_revision"],
        store=Path(task["store"]),
    )
    routing_model(reader)
    reader.flush()
    for storey in reader.storeys():
        storey_geometry(reader, storey.storey_id)
    reader.flush()


if __name__ == "__main__":
    main()
