"""Mở project gọi nhiều API cùng lúc: IFC chỉ tải một lần và không ai đọc phải file dở dang (M46)."""

from __future__ import annotations

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from config.settings import Settings
from workflow import runtime
from workflow.runtime import PlacementBackend


def test_parallel_requests_download_once(tmp_path, monkeypatch):
    content = b"ISO-10303-21;" * 1000
    calls: list[Path] = []

    def slow(_client, _bucket, _object_path, path: Path) -> None:
        calls.append(path)
        path.write_bytes(b"")  # như bản cũ: file rỗng cho tới khi ghi xong
        time.sleep(0.05)
        path.write_bytes(content)

    monkeypatch.setattr(runtime, "download_ifc", slow)
    backend = PlacementBackend(Settings(_env_file=None, workspace_dir=str(tmp_path)), None, None)
    row = {
        "id": "f1",
        "sha256": hashlib.sha256(content).hexdigest(),
        "bucket": "ifc-files",
        "object_path": "x",
    }
    with ThreadPoolExecutor(8) as pool:
        read = list(
            pool.map(lambda _: backend._cached_file("p1", row).read_bytes(), range(8))  # noqa: SLF001
        )
    assert read == [content] * 8
    assert len(calls) == 1
