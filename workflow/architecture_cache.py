"""Hình học kiến trúc dùng chung cho mọi stage (M34, docs/agent-flow.md §4.5).

Khóa là (``model_revision``, ``playbook_revision``): đổi thiết bị, tủ hay tuyến không mở lại IFC. File lưu
cạnh IFC đã tải trong ``workspace_dir``, xóa được và tạo lại được.
"""

from __future__ import annotations

import atexit
import json
import logging
import subprocess
import sys
import threading
from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from contracts.playbook import PlaybookSnapshot
from ifc_engine.cached_reader import CACHE_VERSION, CachedReader

log = logging.getLogger(__name__)

CACHED_MODELS = 3
WARM_MIN_BYTES = 10 * 1024 * 1024  # IFC nhỏ đọc vài giây, không đáng mở tiến trình riêng
REPO_ROOT = Path(__file__).resolve().parents[1]


class ArchitectureCache:
    def __init__(self, workspace_dir: str | Path | None = None):
        self.workspace = None if workspace_dir is None else Path(workspace_dir).resolve()
        self._readers: OrderedDict[tuple[str, str], CachedReader] = OrderedDict()
        self._lock = threading.Lock()
        self._warming: dict[tuple[str, str], subprocess.Popen[bytes]] = {}

    def reader(self, state: Mapping[str, Any], snapshot: PlaybookSnapshot) -> CachedReader:
        key = (str(state["model_revision"]), str(state["playbook_revision"]))
        with self._lock:
            if key not in self._readers:
                self._readers[key] = CachedReader(
                    state["architecture_path"],
                    state["model_revision"],
                    snapshot.object_rules,
                    playbook_revision=key[1],
                    store=self.store_path(state["architecture_path"], *key),
                )
            self._readers.move_to_end(key)
            while len(self._readers) > CACHED_MODELS:
                self._readers.popitem(last=False)
            return self._readers[key]

    def warm(self, state: Mapping[str, Any], snapshot: PlaybookSnapshot) -> bool:
        """Đọc trước hình học của IFC lớn ở tiến trình con; trả ``True`` nếu vừa mở tiến trình.

        Ai cần hình học trong lúc đó thì đợi tiến trình này thay vì đọc IFC lần thứ hai."""
        key = (str(state["model_revision"]), str(state["playbook_revision"]))
        path = Path(state["architecture_path"])
        store = self.store_path(path, *key)
        if store is None or store.exists() or path.stat().st_size < WARM_MIN_BYTES:
            return False
        reader = self.reader(state, snapshot)
        with self._lock:
            if key in self._warming:
                return False
            process = subprocess.Popen(
                [sys.executable, "-m", "workflow.warm_architecture"],
                cwd=REPO_ROOT,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._warming[key] = process
        atexit.register(process.kill)
        task = {
            "path": str(path),
            "model_revision": key[0],
            "playbook_revision": key[1],
            "object_rules": [r.model_dump(mode="json") for r in reader.space_rules],
            "store": str(store),
        }
        assert process.stdin is not None
        process.stdin.write(json.dumps(task).encode("utf-8"))
        process.stdin.close()
        reader.wait_for = process.wait
        log.info("warming architecture geometry", extra={"model_revision": key[0]})
        return True

    def store_path(
        self, architecture_path: str | Path, model_revision: str, playbook_revision: str
    ) -> Path | None:
        """None khi IFC nằm ngoài ``workspace_dir``: không ghi file cạnh dữ liệu không phải cache."""
        path = Path(architecture_path).resolve()
        if self.workspace is None or not path.is_relative_to(self.workspace):
            return None
        tag = f"v{CACHE_VERSION}-{model_revision[:16]}-{playbook_revision[:16]}"
        return path.with_name(f"{path.stem}.geometry-{tag}.json")
