"""Cấu hình pytest dùng chung.

Quy ước (AGENTS.md mục 4):
- tests/unit: không mạng, không Supabase, không LLM thật; chạy dưới vài giây.
- tests/integration: IFC mẫu trong tests/fixtures/, fake store hoặc Supabase **project test**
  riêng (marker `cloud`, chỉ chạy với `--run-cloud`), LLM giả lập.
- tests/e2e: chạy pipeline qua API trên IFC mẫu với LLM giả lập theo kịch bản.
- marker `live`: chạm Supabase project chính/LLM thật; chỉ chạy khi người dùng cho phép (`-m live`).
"""

from __future__ import annotations

import re
import uuid

import pytest

from tests.support.cloud_guard import CloudGuardError, load_test_cloud_config


def pytest_addoption(parser):
    parser.addoption(
        "--run-cloud",
        action="store_true",
        default=False,
        help="Chạy test marker `cloud` trên Supabase project test riêng (.env.test, AGENTS.md §4.1)",
    )


def pytest_collection_modifyitems(config, items):
    run_cloud = config.getoption("--run-cloud")
    if not run_cloud:
        skip_cloud = pytest.mark.skip(reason="test cloud chỉ chạy với --run-cloud")
        for item in items:
            if "cloud" in item.keywords:
                item.add_marker(skip_cloud)
    if config.getoption("-m"):
        return
    skip_live = pytest.mark.skip(reason="test live chỉ chạy với -m live khi được cho phép")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Máy dev có thể đặt sẵn khóa model trong biến môi trường: test không bao giờ được dùng."""
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def cloud_config(request):
    """Cấu hình project test đã qua guard. Lỗi guard → test FAIL (không skip ngầm)."""
    if not request.config.getoption("--run-cloud"):
        pytest.skip("test cloud chỉ chạy với --run-cloud")
    try:
        return load_test_cloud_config()
    except CloudGuardError as error:
        pytest.fail(f"cloud_guard từ chối: {error}", pytrace=False)


@pytest.fixture(scope="session")
def cloud_client(cloud_config):
    from supabase import create_client

    return create_client(cloud_config.url, cloud_config.key)


@pytest.fixture(scope="session")
def cloud_run_id() -> str:
    return uuid.uuid4().hex[:8]


@pytest.fixture
def cloud_project(cloud_config, cloud_client, cloud_run_id, request):
    """Tạo một `projects` tên `pytest-<run_id>-<test>` và dọn sạch sau test."""
    from tests.support.cloud_cleanup import TEST_PROJECT_PREFIX, delete_projects

    test_name = re.sub(r"[^A-Za-z0-9_-]+", "-", request.node.name)[:60]
    name = f"{TEST_PROJECT_PREFIX}{cloud_run_id}-{test_name}"
    row = cloud_client.table("projects").insert({"name": name}).execute().data[0]
    try:
        yield row
    finally:
        delete_projects(cloud_config, cloud_client, [row["id"]])
