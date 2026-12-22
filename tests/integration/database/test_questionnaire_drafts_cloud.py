"""M04 — nháp bảng hỏi trên Supabase project test (bảng ``questionnaire_drafts``, RPC
``questionnaire_draft_save``, migration ``20261223000000_questionnaire_drafts.sql``).

Marker ``cloud``: chạy với ``--run-cloud`` (AGENTS.md §4.1). Dữ liệu dưới project ``pytest-<run_id>-*``.
"""

from __future__ import annotations

import json

import psycopg
import pytest

from database.errors import StoreConflict, VersionConflict
from database.questionnaire_store import QuestionnaireStore
from tools.phase0.questionnaire_drafts import parse_draft

pytestmark = pytest.mark.cloud

ONE = [{"question_id": "supply.phases", "scope_id": None, "value": "1", "source": "agent"}]
TWO = [
    {"question_id": "supply.phases", "scope_id": None, "value": "3", "source": "agent"},
    {"question_id": "P.so_tivi", "scope_id": "R1", "value": 2, "source": "agent"},
]


def test_save_creates_then_versions_and_replaces_answers(cloud_client, cloud_project):
    store, pid = QuestionnaireStore(cloud_client), cloud_project["id"]
    assert store.read_draft(pid) is None
    first = store.save_draft(pid, 0, 0, "m1", ONE)
    assert (first["version"], first["base_revision"], first["answers"]) == (1, 0, ONE)
    second = store.save_draft(pid, 1, 2, "m2", TWO)
    assert (second["version"], second["base_revision"], second["model_revision"]) == (2, 2, "m2")
    draft = parse_draft(store.read_draft(pid))
    assert draft is not None and draft.version == 2
    assert [a.model_dump(mode="json", exclude={"updated_at"}) for a in draft.answers] == TWO


def test_stale_version_is_a_conflict_and_changes_nothing(cloud_client, cloud_project):
    store, pid = QuestionnaireStore(cloud_client), cloud_project["id"]
    store.save_draft(pid, 0, 0, "m1", ONE)
    with pytest.raises(VersionConflict) as caught:
        store.save_draft(pid, 0, 0, "m1", TWO)  # tưởng chưa có nháp
    assert caught.value.details["current_version"] == 1
    with pytest.raises(VersionConflict):
        store.save_draft(pid, 5, 0, "m1", TWO)
    row = store.read_draft(pid)
    assert row["version"] == 1 and row["answers"] == ONE


def test_answers_must_be_an_array(cloud_client, cloud_project):
    store, pid = QuestionnaireStore(cloud_client), cloud_project["id"]
    with pytest.raises(StoreConflict) as caught:
        store.save_draft(pid, 0, 0, "m1", {"not": "array"})  # type: ignore[arg-type]
    assert caught.value.details["reason"] == "answers_not_array"
    assert store.read_draft(pid) is None


def test_service_role_reads_but_writes_only_through_rpc(cloud_client, cloud_config, cloud_project):
    pid = cloud_project["id"]
    QuestionnaireStore(cloud_client).save_draft(pid, 0, 0, "m1", ONE)
    with psycopg.connect(cloud_config.db_url, connect_timeout=30) as conn:
        with conn.transaction(force_rollback=True), conn.cursor() as cur:
            cur.execute("set local role service_role")
            cur.execute(
                "select version from public.questionnaire_drafts where project_id = %s", (pid,)
            )
            assert cur.fetchone() == (1,)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                cur.execute(
                    "update public.questionnaire_drafts set answers = %s::jsonb where project_id = %s",
                    (json.dumps(TWO), pid),
                )
        for role in ("anon", "authenticated"):
            with conn.transaction(force_rollback=True), conn.cursor() as cur:
                cur.execute(f"set local role {role}")
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    cur.execute(
                        "select public.questionnaire_draft_save(%s, 1, 0, 'm1', '[]'::jsonb)",
                        (pid,),
                    )
