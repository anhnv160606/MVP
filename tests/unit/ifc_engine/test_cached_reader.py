"""M34 — cache hình học kiến trúc: cùng kết quả với đọc thẳng IFC, đếm lần mở, xóa/hỏng thì tạo lại."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

import ifc_engine.cached_reader as module
import workflow.architecture_cache as cache_module
from ifc_engine.cached_reader import CachedReader
from ifc_engine.reader import BuildingReader
from tools.phase2.panel_location import storey_geometry
from tools.phase3.routing_graph import routing_model
from workflow.architecture_cache import CACHED_MODELS, ArchitectureCache

FIXTURE = Path("tests/fixtures/Ifc4_SampleHouse.ifc")


@pytest.fixture
def opened(monkeypatch):
    """Danh sách file IFC mà ``CachedReader`` đã mở."""
    calls: list[str] = []
    real = module.ifcopenshell.open

    def counting(path, *args, **kwargs):
        calls.append(str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(
        module,
        "ifcopenshell",
        SimpleNamespace(
            open=counting, geom=module.ifcopenshell.geom, util=module.ifcopenshell.util
        ),
    )
    return calls


def reader(store=None, playbook="p" * 64):
    return CachedReader(FIXTURE, "m" * 64, playbook_revision=playbook, store=store)


def everything(source):
    """Mọi thứ panels và routing đọc từ kiến trúc."""
    return (
        [storey_geometry(source, s.storey_id) for s in source.storeys()],
        routing_model(source),
    )


def test_same_result_as_reading_the_ifc_and_survives_a_restart(tmp_path, opened):
    store = tmp_path / "geometry.json"
    expected = everything(BuildingReader(FIXTURE, "m" * 64))
    first = reader(store)
    assert opened == []  # chưa cần thì chưa mở
    assert everything(first) == expected
    assert everything(first) == expected and len(opened) == 1
    first.flush()
    assert everything(reader(store)) == expected and len(opened) == 1  # tiến trình mới


def test_deleted_corrupt_or_foreign_file_is_rebuilt(tmp_path, opened):
    store = tmp_path / "geometry.json"
    first = reader(store)
    spaces = first.spaces()
    first.flush()
    good = store.read_text(encoding="utf-8")
    broken = json.loads(good)
    for entry in broken["entries"].values():
        entry["value"] = [{"space_id": 1}]
    for content in (None, "{hỏng", "[]", json.dumps(broken)):
        store.unlink() if content is None else store.write_text(content, encoding="utf-8")
        opened.clear()
        again = reader(store)
        assert again.spaces() == spaces and len(opened) == 1
        again.flush()
        assert json.loads(store.read_text(encoding="utf-8")) == json.loads(good)
    opened.clear()
    assert reader(store, playbook="q" * 64).spaces() == spaces and len(opened) == 1


def test_two_processes_writing_keep_each_others_entries(tmp_path, opened):
    store = tmp_path / "geometry.json"
    a, b = reader(store), reader(store)
    a.spaces(), b.storeys()
    a.flush(), b.flush()
    opened.clear()
    merged = reader(store)
    merged.spaces(), merged.storeys()
    assert opened == []
    assert [p.name for p in tmp_path.iterdir()] == ["geometry.json"]  # không sót file tạm


def test_missing_geometry_error_and_lists_are_safe_to_reuse(tmp_path, opened):
    store = tmp_path / "geometry.json"
    first = reader(store)
    first.spaces().clear()  # sửa danh sách nhận được không làm hỏng cache
    assert first.spaces()
    with pytest.raises(ValueError) as error:
        first.space_geometry("khong-co-phong-nay")
    first.flush()
    opened.clear()
    with pytest.raises(ValueError) as again:
        reader(store).space_geometry("khong-co-phong-nay")
    assert str(again.value) == str(error.value) and opened == []


def test_architecture_cache_is_keyed_by_model_and_playbook(tmp_path):
    workspace = tmp_path / "ws"
    inside = workspace / "p1" / "file.ifc"
    cache = ArchitectureCache(workspace)
    snapshot = SimpleNamespace(object_rules=[])

    def get(model="m1", playbook="p1", path=inside):
        state = {"architecture_path": path, "model_revision": model, "playbook_revision": playbook}
        return cache.reader(state, snapshot)

    one = get()
    assert get() is one and get(playbook="p2") is not one and get(model="m2") is not one
    assert one._store.parent == inside.parent
    # IFC ngoài workspace_dir (ví dụ file mẫu): chỉ nhớ trong RAM, không ghi file bên cạnh.
    assert get(model="m9", path=FIXTURE)._store is None
    assert len(cache._readers) == CACHED_MODELS and get() is not one  # mục cũ nhất bị bỏ


def test_warm_reads_in_a_child_process_and_readers_wait_for_it(tmp_path, opened, monkeypatch):
    ifc = tmp_path / "ws" / "p1" / "file.ifc"
    ifc.parent.mkdir(parents=True)
    shutil.copy(FIXTURE, ifc)
    cache, snapshot = ArchitectureCache(tmp_path / "ws"), SimpleNamespace(object_rules=[])
    state = {"architecture_path": ifc, "model_revision": "m" * 64, "playbook_revision": "p" * 64}
    assert cache.warm(state, snapshot) is False  # file nhỏ: không mở tiến trình
    monkeypatch.setattr(cache_module, "WARM_MIN_BYTES", 1)
    assert cache.warm(state, snapshot) is True
    assert cache.warm(state, snapshot) is False  # đang chạy
    assert everything(cache.reader(state, snapshot)) == everything(BuildingReader(ifc, "m" * 64))
    assert opened == []  # tiến trình này không phải mở IFC
    assert ArchitectureCache(tmp_path / "ws").warm(state, snapshot) is False  # đã có file


def test_failed_warm_up_falls_back_to_reading_here(tmp_path, opened):
    source = reader(tmp_path / "geometry.json")
    source.wait_for = lambda: 1  # tiến trình con lỗi, không ghi file
    assert source.spaces() == BuildingReader(FIXTURE, "m" * 64).spaces() and len(opened) == 1
