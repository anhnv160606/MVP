"""Client supabase dùng từ nhiều thread trên project test (Workbench: threadpool FastAPI).

Marker ``cloud``: chạy với ``--run-cloud`` (AGENTS.md §4.1). Chỉ đọc, không tạo dữ liệu.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from config.settings import Settings
from database.playbook_store import PARALLEL_READS, PlaybookRepository
from database.supabase_client import ThreadLocalClient, get_supabase_client

pytestmark = pytest.mark.cloud


@pytest.fixture(scope="module")
def client(cloud_config):
    settings = Settings(
        _env_file=None, supabase_url=cloud_config.url, supabase_key=cloud_config.key
    )
    return get_supabase_client(settings)


def test_concurrent_queries_from_many_threads_do_not_fail(client):
    """Trước đây: một client HTTP/2 dùng chung → ``deque mutated during iteration`` (500)."""
    assert isinstance(client, ThreadLocalClient)

    def query(i: int) -> int:
        table = ("projects", "stage_states", "quy_tac_doi_tuong")[i % 3]
        return len(client.table(table).select("*").limit(5).execute().data)

    with ThreadPoolExecutor(16) as pool:
        counts = list(pool.map(query, range(96)))
    assert len(counts) == 96


def test_parallel_playbook_read_matches_sequential(client, cloud_client):
    parallel = PlaybookRepository(client)
    assert parallel.max_workers == PARALLEL_READS
    sequential = PlaybookRepository(cloud_client)  # client thường → đọc tuần tự
    assert sequential.max_workers == 1
    assert parallel.read_tables() == sequential.read_tables()
    project = "00000000-0000-4000-8000-0000000000aa"  # không có thiết bị tùy chỉnh
    assert (
        parallel.snapshot(project).playbook_revision
        == sequential.snapshot(project).playbook_revision
    )
