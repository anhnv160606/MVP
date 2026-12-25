"""Fixture dùng chung cho tests/integration (xem ``tests/support/shared_projects.py``).

Mỗi IFC mẫu chỉ upload lên Supabase project test **một lần mỗi lượt chạy** (quyết định người dùng
2026-12-22): ``ctr_cloud_project`` (``ctr_tran_gia_hop_ky_thuat.ifc``, 56 MB) và ``sample_cloud_project``
(``Ifc4_SampleHouse.ifc``). Chỉ test chỉ đọc được dùng; teardown xóa project ở cuối lượt.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from database.questionnaire_store import QuestionnaireStore
from tests.support.cloud_cleanup import TEST_PROJECT_PREFIX, delete_projects
from tests.support.shared_projects import SharedUpload, cloud_settings, upload_via_workbench
from workflow.runtime import PlacementBackend

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CTR_IFC = FIXTURES / "ctr_tran_gia_hop_ky_thuat.ifc"
SAMPLE_IFC = FIXTURES / "Ifc4_SampleHouse.ifc"


def _shared(upload: SharedUpload, cloud_config, cloud_client) -> Iterator[SharedUpload]:  # noqa: ANN001
    try:
        yield upload
    finally:
        if upload.status_code == 201:
            delete_projects(cloud_config, cloud_client, [str(upload.body["project_id"])])


@pytest.fixture(scope="session")
def ctr_cloud_project(cloud_config, cloud_client, cloud_run_id, tmp_path_factory):
    """``ctr_tran_gia_hop_ky_thuat.ifc`` tải lên một lần qua ``POST /projects`` (như ``test_upload`` trước đây)."""
    settings = cloud_settings(cloud_config, tmp_path_factory.mktemp("ctr-upload") / "workspace")
    upload = upload_via_workbench(settings, CTR_IFC, f"{TEST_PROJECT_PREFIX}{cloud_run_id}-ctr")
    yield from _shared(upload, cloud_config, cloud_client)


@pytest.fixture(scope="session")
def sample_cloud_project(cloud_config, cloud_client, cloud_run_id, tmp_path_factory):
    """``Ifc4_SampleHouse.ifc`` tải lên một lần qua Workbench với ``PlacementBackend`` trên cloud."""
    settings = cloud_settings(cloud_config, tmp_path_factory.mktemp("sample-upload") / "workspace")
    backend = PlacementBackend(settings, cloud_client, QuestionnaireStore(cloud_client))
    upload = upload_via_workbench(
        settings, SAMPLE_IFC, f"{TEST_PROJECT_PREFIX}{cloud_run_id}-sample", backend
    )
    yield from _shared(upload, cloud_config, cloud_client)
