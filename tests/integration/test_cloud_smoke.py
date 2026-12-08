"""T0 — kết nối Supabase project test, tạo + xóa project `pytest-*` (AGENTS.md §4.1)."""

import pytest

from tests.support.cloud_cleanup import delete_projects, leftover_projects

pytestmark = pytest.mark.cloud


def test_cloud_project_roundtrip(cloud_config, cloud_client, cloud_run_id):
    name = f"pytest-{cloud_run_id}-smoke"
    row = cloud_client.table("projects").insert({"name": name}).execute().data[0]
    try:
        found = cloud_client.table("projects").select("id,name").eq("id", row["id"]).execute()
        assert found.data == [{"id": row["id"], "name": name}]
    finally:
        delete_projects(cloud_config, cloud_client, [row["id"]])
    assert row["id"] not in leftover_projects(cloud_client)


def test_cloud_project_fixture_is_prefixed(cloud_project, cloud_run_id):
    assert cloud_project["name"].startswith(f"pytest-{cloud_run_id}-")
