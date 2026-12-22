"""Workbench lag: ``shared_reader`` (workflow/ifc_readers.py) đọc file IFC một lần mỗi revision."""

from __future__ import annotations

import shutil

from tests.support.mcp_harness import SAMPLE_IFC
from workflow import ifc_readers
from workflow.ifc_readers import MAX_READERS, shared_reader


def test_same_file_and_revision_reuse_one_reader(tmp_path):
    ifc_readers.clear()
    copy = tmp_path / "a.ifc"
    shutil.copy(SAMPLE_IFC, copy)
    first = shared_reader(copy, "rev-a")
    assert shared_reader(copy, "rev-a") is first  # không mở lại file
    assert shared_reader(copy, "rev-b") is not first  # file đổi (revision khác) → reader mới
    for i in range(MAX_READERS + 1):
        shared_reader(copy, f"rev-{i}")
    assert shared_reader(copy, "rev-a") is not first  # cache có giới hạn
    copy.unlink()
    shutil.copy(SAMPLE_IFC, copy)
    ifc_readers.clear()
