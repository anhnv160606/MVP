"""F017 — Phase 2 end-to-end trên Supabase project test (marker cloud): Agent (LLM giả lập) lưu
draft panels → kỹ sư duyệt → ``panel_apply`` ghi ``layer_panels`` + working model lên Storage,
``project_files``, ``artifacts`` (RPC ``stage_mark_applied``); chạy lại apply idempotent.

DB/Storage là project test thật; playbook là bảng giả của test (giá trị chỉ dùng trong test, không
ghi vào playbook của project test) qua ``StaticPlaybook`` để không phụ thuộc dữ liệu playbook seed.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent.runtime import PlacementBackend
from api.app import create_app
from config.settings import Settings
from contracts.common import Stage
from contracts.playbook import PlaybookSnapshot
from database.playbook_store import build_snapshot
from database.questionnaire_store import QuestionnaireStore
from tests.e2e.test_phase2_flow import approve_devices, device_proposals, panel_script, stages
from tests.fakes.scripted_llm import factory, say
from tests.support.cloud_cleanup import delete_projects
from tests.support.devices_script import upsert_call
from tests.support.panel_playbook import add_panel_playbook
from tests.support.playbook_fixture import fake_playbook_client
from tests.support.stage_api import approve, draft, run_stage
from tests.support.storage_read import stored_ifc

pytestmark = pytest.mark.cloud


class StaticPlaybook:
    """Thay ``PlaybookRepository``: một snapshot cố định dựng từ bảng giả của test."""

    def __init__(self) -> None:
        client = fake_playbook_client()
        add_panel_playbook(client)
        self.value = build_snapshot(client.tables)

    def snapshot(self, project_id: str) -> PlaybookSnapshot:
        return self.value

    def load(self, playbook_revision: str) -> PlaybookSnapshot:
        assert playbook_revision == self.value.playbook_revision
        return self.value


@pytest.fixture
def flow(cloud_config, cloud_client, tmp_path):
    settings = Settings(
        _env_file=None,
        supabase_url=cloud_config.url,
        supabase_key=cloud_config.key,
        workspace_dir=str(tmp_path / "workspace"),
        llm_model="scripted",
        max_agent_rounds=10,
    )
    llm_factory = factory(
        [
            upsert_call(device_proposals(), "d-1"),
            say("Đã lưu bố trí thiết bị."),
        ],
        [say("Chưa lưu.")],
        panel_script([]),
    )
    backend = PlacementBackend(
        settings,
        cloud_client,
        QuestionnaireStore(cloud_client),
        playbook=StaticPlaybook(),
        llm_factory=llm_factory,
    )
    app = create_app(settings, backend=backend)
    created: list[str] = []
    with TestClient(app) as api:
        yield api, app, cloud_client, created
    delete_projects(cloud_config, cloud_client, created)


def files_of(client, project_id: str, kind: str) -> list[dict]:
    return (
        client.table("project_files")
        .select("*")
        .eq("project_id", project_id)
        .eq("file_kind", kind)
        .execute()
        .data
    )


def test_panel_apply_writes_layer_panels(flow):
    api, app, client, created = flow
    project_id = approve_devices(api)
    created.append(project_id)

    idle = run_stage(api, project_id, "panels", "Phân tủ")["state"]
    assert stages(idle)["panels"]["status"] == "not_started"
    assert idle["phase"] != "REVIEW_PANELS"

    run = run_stage(api, project_id, "panels", "Phân tủ")["state"]
    assert run["phase"] == "REVIEW_PANELS"
    review = draft(api, project_id, "panels")
    approved = approve(api, project_id, "panels", review["plan_id"], 1)
    assert approved.status_code == 200, approved.text
    assert approved.json()["phase"] == "PANELS_APPROVED"

    (layer,) = files_of(client, project_id, "layer_panels")
    assert layer["status"] == "ready"
    assert layer["object_path"] == (f"{project_id}/layers/panels/{review['plan_id']}-v1.ifc")
    data = stored_ifc(client.storage.from_(layer["bucket"]), layer["object_path"])
    assert b"IFCELECTRICDISTRIBUTIONBOARD" in data
    artifacts = (
        client.table("artifacts")
        .select("*")
        .eq("project_id", project_id)
        .eq("stage", "panels")
        .eq("kind", "ifc_layer")
        .execute()
        .data
    )
    assert [(a["file_id"], a["status"]) for a in artifacts] == [(layer["id"], "ready")]

    # Edge: chạy lại apply (sau crash) cho cùng file, không thêm dòng/không đổi nội dung.
    revision = app.state.backend.revisions.get(project_id, Stage.PANELS, 1)
    applier = app.state.orchestrator.appliers[Stage.PANELS]
    again = applier.apply(project_id, Stage.PANELS, revision, "rerun")
    assert [f["file_id"] for f in again] == [layer["id"]]
    assert len(files_of(client, project_id, "layer_panels")) == 1
    assert files_of(client, project_id, "layer_panels")[0]["sha256"] == layer["sha256"]
