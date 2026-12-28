"""Mặt bằng 2D đã trích từ IFC kiến trúc, dùng chung cho Workbench (``GET /projects/{id}/floor-plan``) và ảnh
phòng của lõi agent (M59).

File lưu cạnh IFC đã tải trong ``workspace_dir``, xóa được và tạo lại được. Lần trích đầu mất từ vài giây tới
vài phút: đừng gọi khi đang giữ khóa của ``PlacementService``.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from ifc_engine.floor_plan import extract_floor_plan

FLOOR_PLAN_VERSION = 4  # tăng khi đổi cấu trúc đầu ra để bỏ cache cũ
_plan_lock = threading.Lock()


def floor_plan_cache(architecture_path: str | Path, model_revision: str) -> tuple[Path, Path]:
    """File (mặt bằng, thuộc tính) cạnh file IFC kiến trúc."""
    base = Path(architecture_path)
    tag = f"v{FLOOR_PLAN_VERSION}-{str(model_revision)[:16]}"
    return (
        base.with_name(f"{base.stem}.floor-plan-{tag}.json"),
        base.with_name(f"{base.stem}.floor-props-{tag}.json"),
    )


def _read(target: Path) -> dict[str, Any]:
    return dict(json.loads(target.read_text(encoding="utf-8")))


def _extract(architecture_path: str | Path, plan_file: Path, props_file: Path) -> None:
    plan, props = extract_floor_plan(architecture_path)
    for target, data in ((plan_file, plan), (props_file, props)):
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)


def load_floor_plan(
    architecture_path: str | Path, model_revision: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Trích mặt bằng một lần cho mỗi model_revision; các lần sau đọc cache."""
    plan_file, props_file = floor_plan_cache(architecture_path, model_revision)
    with _plan_lock:
        if not (plan_file.exists() and props_file.exists()):
            _extract(architecture_path, plan_file, props_file)
        return _read(plan_file), _read(props_file)


def storey_elements(
    architecture_path: str | Path, model_revision: str, storey_id: str
) -> list[dict[str, Any]]:
    """Phần tử của một tầng. Chỉ đọc file mặt bằng, không cần file thuộc tính."""
    plan_file, props_file = floor_plan_cache(architecture_path, model_revision)
    with _plan_lock:
        if not plan_file.exists():
            _extract(architecture_path, plan_file, props_file)
        plan = _read(plan_file)
    return next((s["elements"] for s in plan["storeys"] if s["guid"] == storey_id), [])
