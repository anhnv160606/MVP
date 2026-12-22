"""F009 — bảng hỏi trên Supabase project test (marker cloud): RPC ``questionnaire_save`` và API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from config.settings import Settings
from contracts.common import ErrorCode
from database.errors import VersionConflict
from database.questionnaire_store import QuestionnaireStore
from tests.support.cloud_cleanup import delete_projects
from tests.support.stage_api import TESTCLIENT_HOSTS

pytestmark = pytest.mark.cloud

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "Ifc4_SampleHouse.ifc"
HALL = "3w0zWKm7n8SB1qbfwUzt0G"


def test_store_conflict_and_idempotent_save(cloud_client, cloud_project):
    store = QuestionnaireStore(cloud_client)
    pid = cloud_project["id"]
    first = store.save(pid, None, {"a": 1}, {"requirements": []})
    assert first["questionnaire_revision"] == 1
    assert store.save(pid, None, {"a": 1}, {"requirements": []})["questionnaire_revision"] == 1
    with pytest.raises(VersionConflict):
        store.save(pid, None, {"a": 2}, {"requirements": []})
    assert store.save(pid, 1, {"a": 2}, {"requirements": []})["questionnaire_revision"] == 2
    assert store.current_revision(pid) == 2


@pytest.fixture
def api(cloud_config, cloud_client, cloud_run_id, tmp_path):
    settings = Settings(
        _env_file=None,
        supabase_url=cloud_config.url,
        supabase_key=cloud_config.key,
        workspace_dir=str(tmp_path / "workspace"),
        allowed_hosts=TESTCLIENT_HOSTS,
    )
    created: list[str] = []
    with TestClient(create_app(settings)) as client:
        with FIXTURE.open("rb") as stream:
            response = client.post(
                "/projects",
                data={"name": f"pytest-{cloud_run_id}-questionnaire"},
                files={"file": (FIXTURE.name, stream, "application/octet-stream")},
            )
        assert response.status_code == 201, response.text
        created.append(response.json()["project_id"])
        yield client, created[0]
    delete_projects(cloud_config, cloud_client, created)


def test_questionnaire_api_flow(api, cloud_client):
    client, project_id = api
    template = client.get(f"/projects/{project_id}/questionnaire/template").json()["data"]
    question_ids = {q["question_id"] for q in template["questions"]}
    # F036 (migration 20261208000000_questionnaire_survey.sql): playbook có phiếu khảo sát nên mẫu ở
    # dạng survey, câu hỏi tải là câu phiếu (KS.*) thay cho load.*; submit vẫn nhận load.* bên dưới.
    assert template["mode"] == "survey"
    assert {"supply.phases", "supply.earthing_system"} <= question_ids
    assert any(qid.startswith("KS.") for qid in question_ids)
    assert len({g["group_id"] for g in template["room_groups"]}) == 4
    base = {"model_revision": template["model_revision"], "expected_revision": None}

    missing = client.post(
        f"/projects/{project_id}/questionnaire/submit", json={**base, "answers": []}
    )
    assert missing.status_code == 422  # thiếu câu trả lời nguồn cấp

    custom = client.post(
        f"/projects/{project_id}/questionnaire/custom-devices",
        json={"request_id": "r1", "name": "Máy lọc nước", "p_w": 60},
    )
    assert custom.status_code == 200, custom.text
    custom_id = custom.json()["data"]["load_class_id"]
    assert custom.json()["playbook_revision"] != template["playbook_revision"]

    answers = [
        {"question_id": "supply.phases", "value": "1"},
        {"question_id": "supply.earthing_system", "value": "TT"},
        {"question_id": "load.TẢI-001", "scope_id": HALL, "value": 2},
        {"question_id": f"load.{custom_id}", "scope_id": HALL, "value": 1},
    ]
    ok = client.post(
        f"/projects/{project_id}/questionnaire/submit", json={**base, "answers": answers}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["supply_profile_id"] == "LUOI-1P-TT"
    assert ok.json()["data"]["requirement_count"] == 2

    stale = client.post(
        f"/projects/{project_id}/questionnaire/submit", json={**base, "answers": answers[:1]}
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == ErrorCode.VERSION_CONFLICT

    state = client.get(f"/projects/{project_id}").json()
    assert state["questionnaire_revision"] == 1
    supply = (
        cloud_client.table("project_state")
        .select("supply_profile_id")
        .eq("project_id", project_id)
        .execute()
    )
    assert supply.data == [{"supply_profile_id": "LUOI-1P-TT"}]
    context = client.get(
        f"/projects/{project_id}/questionnaire/load-context", params={"space_id": HALL}
    ).json()
    assert {r["load_class_id"] for r in context["data"]["requirements"]} == {"TẢI-001", custom_id}
