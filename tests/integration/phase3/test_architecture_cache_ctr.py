"""M34 — cache hình học trên ``ctr_tran_gia_hop_ky_thuat.ifc`` (56 MB): giống đọc thẳng, đọc lại từ file nhanh."""

from __future__ import annotations

import time

import pytest

from ifc_engine.cached_reader import CachedReader
from tools.phase2.panel_location import storey_geometry
from tools.phase3.routing_graph import routing_model

pytestmark = pytest.mark.cloud  # quy tắc nhận diện phòng lấy từ playbook của project test


def everything(reader):
    return [storey_geometry(reader, s.storey_id) for s in reader.storeys()], routing_model(reader)


def test_large_ifc_gives_the_same_geometry_and_reopens_without_the_ifc(
    ctr_reader, routing_snapshot, tmp_path, monkeypatch
):
    expected = everything(ctr_reader)

    def cached():
        return CachedReader(
            ctr_reader.path,
            ctr_reader.model_revision,
            routing_snapshot.object_rules,
            playbook_revision=routing_snapshot.playbook_revision,
            store=tmp_path / "geometry.json",
        )

    first = cached()
    first.__dict__["model"] = ctr_reader.model  # cùng file đã mở, khỏi đọc lại 56 MB
    first._shapes = ctr_reader._shapes
    assert everything(first) == expected
    first.flush()

    monkeypatch.setattr("ifc_engine.cached_reader.ifcopenshell.open", None)  # mở IFC là lỗi
    started = time.perf_counter()
    assert everything(cached()) == expected
    assert time.perf_counter() - started < 5
