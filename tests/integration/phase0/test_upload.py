"""F008 — upload IFC4 trên Supabase project test (marker cloud): API ``POST /projects`` và tool."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from config.settings import Settings
from contracts.common import ErrorCode
from contracts.project import IfcUploadInput
from database.playbook_store import PlaybookRepository
from database.storage_codec import GZIP_MAGIC
from tests.support.cloud_cleanup import delete_projects
from tests.support.stage_api import TESTCLIENT_HOSTS
from tests.support.storage_read import stored_ifc
from tests.unit.phase0.test_ifc_inspect_contracts import write_ifc2x3, write_without
from tools.phase0.ifc_upload import ifc_upload_architecture

pytestmark = pytest.mark.cloud

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"


@pytest.fixture
def api(cloud_config, cloud_client, tmp_path):
    settings = Settings(
        _env_file=None,
        supabase_url=cloud_config.url,
        supabase_key=cloud_config.key,
        workspace_dir=str(tmp_path / "workspace"),
        allowed_hosts=TESTCLIENT_HOSTS,
    )
    created: list[str] = []
    with TestClient(create_app(settings)) as client:
        yield client, created
    delete_projects(cloud_config, cloud_client, created)


def post(client, name: str, path: Path):
    with path.open("rb") as stream:
        return client.post(
            "/projects",
            data={"name": name},
            files={"file": (path.name, stream, "application/octet-stream")},
        )


def test_upload_rejects_ifc2x3(api, cloud_client, cloud_run_id, tmp_path):
    client, _created = api
    name = f"pytest-{cloud_run_id}-ifc2x3"
    response = post(client, name, write_ifc2x3(tmp_path / "old.ifc"))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == ErrorCode.IFC_SCHEMA_UNSUPPORTED
    # Từ chối trước mọi tác dụng phụ: không tạo project / project_state.
    assert cloud_client.table("projects").select("id").eq("name", name).execute().data == []


def test_upload_without_ceiling_warns(api, cloud_run_id, tmp_path):
    client, created = api
    response = post(
        client, f"pytest-{cloud_run_id}-noceil", write_without(tmp_path / "n.ifc", "IfcCovering")
    )
    assert response.status_code == 201, response.text
    body = response.json()
    created.append(body["project_id"])
    missing = {i["data"]["missing"] for i in body["upload"]["issues"]}
    assert "ceiling" in missing
    assert body["upload"]["storey_count"] == 2 and body["upload"]["space_count"] == 4


def test_upload_same_file_twice_same_revision(cloud_client, cloud_project):
    rules = PlaybookRepository(cloud_client).snapshot(cloud_project["id"]).object_rules
    data = IfcUploadInput(
        project_id=cloud_project["id"], local_path=str(FIXTURE), original_name=FIXTURE.name
    )
    first = ifc_upload_architecture(data, client=cloud_client, object_rules=rules)
    second = ifc_upload_architecture(data, client=cloud_client, object_rules=rules)
    assert first.status == second.status == "ok"
    assert first.data == second.data
    rows = (
        cloud_client.table("project_files")
        .select("id,status,sha256")
        .eq("project_id", cloud_project["id"])
        .execute()
        .data
    )
    assert rows == [{"id": first.data.file_id, "status": "ready", "sha256": first.data.sha256}]
    state = (
        cloud_client.table("project_state")
        .select("architecture_file_id,model_revision")
        .eq("project_id", cloud_project["id"])
        .execute()
        .data
    )
    assert state == [
        {"architecture_file_id": first.data.file_id, "model_revision": first.data.sha256}
    ]


LARGE_FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "ctr_tran_gia_hop_ky_thuat.ifc"
FREE_PLAN_OBJECT_LIMIT_BYTES = 50 * 1000 * 1000


def test_upload_large_ifc_is_stored_gzip_under_object_limit(api, cloud_client, ctr_cloud_project):
    """IFC 55.9 MB > giới hạn object 50 MB của gói Free: Storage lưu gzip, API trả nội dung gốc.

    Upload ``ctr_tran_gia_hop_ky_thuat.ifc`` một lần mỗi lượt qua ``POST /projects`` (fixture session
    ``ctr_cloud_project``, quyết định người dùng 2026-12-22); test kiểm kết quả của lần upload đó.
    ``GET /ifc`` chạy trên app khác với workspace trống nên phải tải lại từ Storage.
    """
    raw = LARGE_FIXTURE.read_bytes()
    assert len(raw) > FREE_PLAN_OBJECT_LIMIT_BYTES  # tiền đề: file thật sự vượt giới hạn
    digest = hashlib.sha256(raw).hexdigest()
    client, _created = api
    response = ctr_cloud_project
    assert response.status_code == 201, response.text
    project_id = response.project_id

    row = (
        cloud_client.table("project_files")
        .select("bucket,object_path,size_bytes,sha256")
        .eq("project_id", project_id)
        .eq("file_kind", "architecture")
        .execute()
        .data[0]
    )
    assert (row["size_bytes"], row["sha256"]) == (len(raw), digest)  # metadata theo nội dung gốc
    assert row["object_path"].endswith(".ifc")  # đường dẫn §4.4 giữ nguyên
    stored = cloud_client.storage.from_(row["bucket"]).download(row["object_path"])
    assert stored[:2] == GZIP_MAGIC and len(stored) < FREE_PLAN_OBJECT_LIMIT_BYTES
    assert (
        hashlib.sha256(
            stored_ifc(cloud_client.storage.from_("ifc-files"), row["object_path"])
        ).hexdigest()
        == digest
    )

    download = client.get(f"/projects/{project_id}/ifc")
    assert download.status_code == 200
    assert hashlib.sha256(download.content).hexdigest() == digest
