"""Mặt bằng đã trích dùng chung cho Workbench và ảnh phòng (M59): một file, trích một lần."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from workflow import floor_plan_cache
from workflow.floor_plan_cache import load_floor_plan, storey_elements

PLAN = {"storeys": [{"guid": "T1", "elements": [{"guid": "a"}]}, {"guid": "T2", "elements": []}]}
REVISION = "0123456789abcdef-phần-sau-bị-cắt"


@pytest.fixture
def extracted(monkeypatch):
    calls = []

    def extract(path):
        calls.append(path)
        time.sleep(0.05)
        return PLAN, {"a": {"name": "Ghế"}}

    monkeypatch.setattr(floor_plan_cache, "extract_floor_plan", extract)
    return calls


def test_workbench_and_room_picture_share_one_extraction(tmp_path, extracted):
    ifc = tmp_path / "nha.ifc"
    with ThreadPoolExecutor(8) as pool:
        plans = [pool.submit(load_floor_plan, str(ifc), REVISION) for _ in range(4)]
        storeys = [pool.submit(storey_elements, ifc, REVISION, "T1") for _ in range(4)]
    assert all(p.result() == (PLAN, {"a": {"name": "Ghế"}}) for p in plans)
    assert all(s.result() == [{"guid": "a"}] for s in storeys)
    assert len(extracted) == 1
    assert sorted(f.name for f in tmp_path.iterdir()) == [
        "nha.floor-plan-v4-0123456789abcdef.json",
        "nha.floor-props-v4-0123456789abcdef.json",
    ]


def test_room_picture_needs_only_the_plan_file(tmp_path, extracted):
    ifc = tmp_path / "nha.ifc"
    load_floor_plan(ifc, REVISION)
    floor_plan_cache.floor_plan_cache(ifc, REVISION)[1].unlink()
    assert storey_elements(ifc, REVISION, "T1") == [{"guid": "a"}]
    assert storey_elements(ifc, REVISION, "tầng không có") == []
    assert len(extracted) == 1


def test_a_new_model_is_extracted_again(tmp_path, extracted):
    ifc = tmp_path / "nha.ifc"
    storey_elements(ifc, REVISION, "T1")
    storey_elements(ifc, "khác", "T1")
    assert len(extracted) == 2
