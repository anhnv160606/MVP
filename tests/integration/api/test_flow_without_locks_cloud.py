"""M32 — cùng kịch bản ``tests/e2e/test_flow_without_locks.py`` trên Supabase project test."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from database.questionnaire_store import QuestionnaireStore
from tests.support.cloud_cleanup import TEST_PROJECT_PREFIX, delete_projects
from tests.support.free_flow import check_flow_without_locks, create_dxf_project
from tests.support.shared_projects import cloud_settings
from workflow.runtime import PlacementBackend

pytestmark = pytest.mark.cloud


def test_devices_to_sizing_without_approval(cloud_config, cloud_client, cloud_run_id, tmp_path):
    settings = cloud_settings(cloud_config, tmp_path / "ws")
    backend = PlacementBackend(settings, cloud_client, QuestionnaireStore(cloud_client))
    name = f"{TEST_PROJECT_PREFIX}{cloud_run_id}-m32-flow"
    try:
        with TestClient(create_app(settings, backend=backend)) as api:
            pid = create_dxf_project(api, name)
            check_flow_without_locks(api, backend, pid, min_proposals=1)
    finally:
        rows = cloud_client.table("projects").select("id").eq("name", name).execute().data
        delete_projects(cloud_config, cloud_client, [row["id"] for row in rows])
