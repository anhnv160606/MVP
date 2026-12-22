"""``ThreadLocalClient``: mỗi thread một client supabase (không mạng).

httpx HTTP/2 dùng chung giữa các thread của FastAPI làm hỏng trạng thái hpack
(``RuntimeError: deque mutated during iteration`` → ``INTERNAL_ERROR`` trên Workbench).
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from config.settings import Settings
from database import supabase_client
from database.supabase_client import ThreadLocalClient, get_supabase_client


class Dummy:
    def __init__(self, n: int):
        self.n = n

    def table(self, name: str) -> tuple[int, str]:
        return self.n, name


def make() -> tuple[ThreadLocalClient, list[int]]:
    created: list[int] = []
    lock = threading.Lock()

    def factory() -> Dummy:
        with lock:
            created.append(len(created))
            return Dummy(created[-1])

    return ThreadLocalClient(factory), created


def test_same_thread_reuses_one_client():
    client, created = make()
    assert client.table("a") == (0, "a")
    assert client.table("b") == (0, "b")
    assert created == [0]
    assert client.thread_safe is True


def test_each_thread_gets_its_own_client():
    client, created = make()
    barrier = threading.Barrier(4)

    def use(_: int) -> int:
        barrier.wait()  # 4 thread chạy cùng lúc, không thread nào dùng lại thread khác
        return client.table("x")[0]

    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(use, range(4)))
    assert sorted(ids) == [0, 1, 2, 3]
    assert len(created) == 4


def test_missing_attribute_still_raises():
    client, _ = make()
    with pytest.raises(AttributeError):
        client.nope  # noqa: B018


def test_get_supabase_client_is_thread_local_and_lazy(monkeypatch):
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        supabase_client, "create_client", lambda url, key: calls.append((url, key)) or Dummy(9)
    )
    settings = Settings(supabase_url="https://example.supabase.co", supabase_key="sb_secret_x")
    client = get_supabase_client(settings)
    assert isinstance(client, ThreadLocalClient) and calls == []  # chưa tạo khi chưa dùng
    assert client.table("t") == (9, "t")
    assert calls == [("https://example.supabase.co/", "sb_secret_x")]


def test_get_supabase_client_requires_config():
    with pytest.raises(ValueError):
        get_supabase_client(Settings(_env_file=None, supabase_url=None, supabase_key=None))
