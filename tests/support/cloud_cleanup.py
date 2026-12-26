"""Dọn dữ liệu test trên Supabase project test (AGENTS.md §4.1).

Dùng chung cho fixture ``cloud_project`` và ``scripts/cleanup_test_cloud.py``. Chỉ nhận cấu hình
đã qua ``cloud_guard.load_test_cloud_config()``.

Vì sao xóa bằng kết nối Postgres trực tiếp: theo thiết kế (không sửa lịch sử), role
``service_role`` của backend **không** có quyền DELETE trên bảng runtime/lịch sử. Không nới quyền
để chữa test (AGENTS.md §9); test dùng DB URL của project test (role ``postgres``) chỉ để dọn.
Object Storage dọn qua Storage API.
"""

from __future__ import annotations

import logging
from typing import Any

import psycopg

from tests.support.cloud_guard import TestCloudConfig

log = logging.getLogger(__name__)

TEST_PROJECT_PREFIX = "pytest-"

# Bảng con trước, bảng cha sau (thứ tự FK ngược). Bảng chưa tồn tại bị bỏ qua.
CHILD_TABLES: tuple[str, ...] = (
    "artifacts",
    "agent_steps",
    "agent_runs",
    "agent_messages",
    "agent_conversations",
    "pipeline_events",
    "agent_turns",
    "stage_sessions",
    "design_change_sets",
    "change_proposals",  # đợt thay đổi trỏ tới đề xuất đã áp dụng (M42)
    "design_approvals",
    "design_revisions",
    "design_contexts",
    "stage_states",
    "project_state",
    "questionnaire_drafts",
    "questionnaire_revisions",
    "project_custom_devices",
    "phase1_questionnaire_revisions",
    "phase1_custom_devices",
    "project_files",
)
BUCKETS: tuple[str, ...] = ("ifc-files", "artifacts", "playbook-snapshots")


def _delete_storage(client: Any, project_id: str) -> None:
    existing = {bucket.id for bucket in client.storage.list_buckets()}
    for bucket in BUCKETS:
        if bucket not in existing:
            continue
        storage = client.storage.from_(bucket)
        pending = [project_id]
        paths: list[str] = []
        while pending:
            prefix = pending.pop()
            for entry in storage.list(prefix) or []:
                path = f"{prefix}/{entry['name']}"
                if entry.get("id") is None:  # thư mục ảo
                    pending.append(path)
                else:
                    paths.append(path)
        if paths:
            storage.remove(paths)


def _delete_rows(config: TestCloudConfig, project_ids: list[str]) -> None:
    if not project_ids:
        return
    with psycopg.connect(config.db_url, autocommit=False, connect_timeout=30) as conn:
        with conn.cursor() as cur:
            for table in CHILD_TABLES:
                cur.execute("select to_regclass(%s)", (f"public.{table}",))
                row = cur.fetchone()
                if row is None or row[0] is None:
                    continue
                cur.execute(
                    f'delete from public."{table}" where project_id::text = any(%s)',  # noqa: S608
                    (project_ids,),
                )
            cur.execute("delete from public.projects where id::text = any(%s)", (project_ids,))
        conn.commit()


def delete_projects(config: TestCloudConfig, client: Any, project_ids: list[str]) -> None:
    """Xóa project cùng dữ liệu con và object Storage dưới ``{project_id}/``."""
    for project_id in project_ids:
        _delete_storage(client, project_id)
    _delete_rows(config, project_ids)


def leftover_projects(client: Any) -> list[str]:
    response = (
        client.table("projects").select("id").like("name", f"{TEST_PROJECT_PREFIX}%").execute()
    )
    return [row["id"] for row in response.data or []]


def cleanup_all(config: TestCloudConfig, client: Any) -> int:
    ids = leftover_projects(client)
    delete_projects(config, client, ids)
    return len(ids)
