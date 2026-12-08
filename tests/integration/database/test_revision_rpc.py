"""F001 — RPC runtime trên Supabase project test (marker cloud, chạy với --run-cloud)."""

from __future__ import annotations

import hashlib
import uuid

import psycopg
import pytest

from contracts.common import RevisionDiff, SourceRefs, ValidationReport, canonical_hash
from database.revision_rows import revision_to_row

pytestmark = pytest.mark.cloud

PLAYBOOK = "c" * 64
RUNTIME_TABLES = (
    "project_state",
    "stage_states",
    "design_contexts",
    "design_revisions",
    "artifacts",
    "change_proposals",
    "pipeline_events",
    "agent_turns",
    "questionnaire_revisions",
    "project_custom_devices",
)


def rpc(client, name, **params):
    return client.rpc(name, params).execute().data


def make_row(project_id, payload, *, request_id=None, valid=True, validated_hash=None, upstream=()):
    refs = SourceRefs(
        project_id=project_id,
        architecture_file_id="arch",
        model_revision="model-1",
        playbook_revision=PLAYBOOK,
        upstream=list(upstream),
    )
    return revision_to_row(
        request_id=request_id or f"req-{uuid.uuid4().hex}",
        payload=payload,
        schema_version=1,
        source_refs=refs,
        validation=ValidationReport(
            valid=valid, validated_payload_hash=validated_hash or canonical_hash(payload)
        ),
        diff=RevisionDiff(base_version=None),
        created_by="agent",
    )


def save(client, project_id, row, expected, stage="devices"):
    return rpc(
        client,
        "design_save_revision",
        p_project_id=project_id,
        p_stage=stage,
        p_row=row,
        p_expected_version=expected,
    )


def set_status(client, project_id, stage, status):
    client.table("stage_states").update({"status": status}).eq("project_id", project_id).eq(
        "stage", stage
    ).execute()


def approve(client, project_id, saved, stage="devices"):
    return rpc(
        client,
        "design_approve_revision",
        p_project_id=project_id,
        p_stage=stage,
        p_plan_id=saved["plan_id"],
        p_version=saved["version"],
        p_reviewer="engineer-1",
    )


def test_migration_tables_exist(cloud_client):
    for table in RUNTIME_TABLES:
        assert cloud_client.table(table).select("*").limit(1).execute().data is not None
    buckets = {bucket.id for bucket in cloud_client.storage.list_buckets()}
    assert {"ifc-files", "artifacts", "playbook-snapshots"} <= buckets


def test_save_revision_creates_v1_and_stage_state(cloud_client, cloud_project):
    pid = cloud_project["id"]
    result = save(cloud_client, pid, make_row(pid, {"n": 1}), None)
    assert result["status"] == "created"
    assert result["row"]["version"] == 1 and result["row"]["review_status"] == "pending_review"
    state = cloud_client.table("stage_states").select("*").eq("project_id", pid).execute().data[0]
    assert state["draft_version"] == 1 and state["draft_plan_id"] == result["row"]["plan_id"]


def test_save_revision_same_request_same_hash_returns_existing(cloud_client, cloud_project):
    pid = cloud_project["id"]
    row = make_row(pid, {"n": 1}, request_id="same-request")
    first = save(cloud_client, pid, row, None)
    again = save(cloud_client, pid, row, None)  # expected_version cũ vẫn trả bản đã có
    assert again["status"] == "existing"
    assert again["row"]["id"] == first["row"]["id"]
    count = cloud_client.table("design_revisions").select("id").eq("project_id", pid).execute()
    assert len(count.data) == 1


def test_save_revision_same_request_other_hash_conflicts(cloud_client, cloud_project):
    pid = cloud_project["id"]
    save(cloud_client, pid, make_row(pid, {"n": 1}, request_id="r1"), None)
    result = save(cloud_client, pid, make_row(pid, {"n": 2}, request_id="r1"), 1)
    assert result["conflict"]["code"] == "VERSION_CONFLICT"
    assert result["conflict"]["reason"] == "request_id_reused"


def test_save_revision_wrong_expected_version_conflicts(cloud_client, cloud_project):
    pid = cloud_project["id"]
    save(cloud_client, pid, make_row(pid, {"n": 1}), None)
    result = save(cloud_client, pid, make_row(pid, {"n": 2}), None)
    assert result["conflict"] == {
        "code": "VERSION_CONFLICT",
        "reason": "expected_version",
        "current_version": 1,
    }
    stale = save(cloud_client, pid, make_row(pid, {"n": 3}), 5)
    assert stale["conflict"]["code"] == "VERSION_CONFLICT"


def test_save_revision_supersedes_previous_pending(cloud_client, cloud_project):
    pid = cloud_project["id"]
    v1 = save(cloud_client, pid, make_row(pid, {"n": 1}), None)["row"]
    v2 = save(cloud_client, pid, make_row(pid, {"n": 2}), 1)["row"]
    assert v2["version"] == 2 and v2["parent_version"] == 1 and v2["plan_id"] == v1["plan_id"]
    rows = (
        cloud_client.table("design_revisions")
        .select("version,review_status")
        .eq("project_id", pid)
        .order("version")
        .execute()
        .data
    )
    assert rows == [
        {"version": 1, "review_status": "superseded"},
        {"version": 2, "review_status": "pending_review"},
    ]


def test_approve_rejects_invalid_validation(cloud_client, cloud_project):
    pid = cloud_project["id"]
    saved = save(cloud_client, pid, make_row(pid, {"n": 1}, valid=False), None)["row"]
    set_status(cloud_client, pid, "devices", "in_review")
    result = approve(cloud_client, pid, saved)
    assert result["conflict"] == {"code": "INVALID_TRANSITION", "reason": "validation_invalid"}
    row = cloud_client.table("design_revisions").select("review_status").eq("id", saved["id"])
    assert row.execute().data[0]["review_status"] == "pending_review"


def test_approve_rejects_hash_mismatch(cloud_client, cloud_project):
    pid = cloud_project["id"]
    row = make_row(pid, {"n": 1}, validated_hash="d" * 64)
    saved = save(cloud_client, pid, row, None)["row"]
    set_status(cloud_client, pid, "devices", "in_review")
    result = approve(cloud_client, pid, saved)
    assert result["conflict"]["code"] == "STALE_SOURCE"
    assert result["conflict"]["reason"] == "validation_hash_mismatch"


def test_approve_rejects_non_latest_version(cloud_client, cloud_project):
    pid = cloud_project["id"]
    v1 = save(cloud_client, pid, make_row(pid, {"n": 1}), None)["row"]
    save(cloud_client, pid, make_row(pid, {"n": 2}), 1)
    set_status(cloud_client, pid, "devices", "in_review")
    result = approve(cloud_client, pid, v1)
    assert result["conflict"]["code"] == "VERSION_CONFLICT"
    assert result["conflict"]["reason"] == "not_latest_draft"


def test_approve_requires_in_review(cloud_client, cloud_project):
    pid = cloud_project["id"]
    saved = save(cloud_client, pid, make_row(pid, {"n": 1}), None)["row"]
    result = approve(cloud_client, pid, saved)  # stage vẫn not_started
    assert result["conflict"]["code"] == "INVALID_TRANSITION"


def test_approve_rejects_stale_upstream(cloud_client, cloud_project):
    pid = cloud_project["id"]
    upstream = {"stage": "devices", "plan_id": str(uuid.uuid4()), "version": 1}
    upstream["payload_hash"] = "e" * 64
    saved = save(
        cloud_client, pid, make_row(pid, {"n": 1}, upstream=[upstream]), None, stage="panels"
    )["row"]
    set_status(cloud_client, pid, "panels", "in_review")
    result = approve(cloud_client, pid, saved, stage="panels")
    assert result["conflict"] == {"code": "STALE_SOURCE", "reason": "upstream", "stage": "devices"}


def test_approve_apply_and_retry_is_idempotent(cloud_client, cloud_project):
    pid = cloud_project["id"]
    saved = save(cloud_client, pid, make_row(pid, {"n": 1}), None)["row"]
    set_status(cloud_client, pid, "devices", "in_review")
    first = approve(cloud_client, pid, saved)
    assert first["status"] == "approved" and first["stage_state"]["status"] == "applying"
    # Giả lập crash sau khi ghi APPLYING: gọi lại approve cho cùng kết quả.
    again = approve(cloud_client, pid, saved)
    assert again["status"] == "already_approved"
    assert again["row"]["reviewed_at"] == first["row"]["reviewed_at"]
    args = dict(p_project_id=pid, p_stage="devices", p_plan_id=saved["plan_id"])
    applied = rpc(cloud_client, "stage_mark_applied", **args, p_version=1, p_files=[])
    assert applied["stage_state"]["status"] == "approved"
    applied_again = rpc(cloud_client, "stage_mark_applied", **args, p_version=1, p_files=[])
    assert applied_again["row"]["applied_at"] == applied["row"]["applied_at"]
    count = cloud_client.table("design_revisions").select("id").eq("project_id", pid).execute()
    assert len(count.data) == 1


def test_reopen_creates_copy_and_marks_downstream_stale(cloud_client, cloud_project):
    pid = cloud_project["id"]
    for stage in ("devices", "panels"):
        saved = save(cloud_client, pid, make_row(pid, {"stage": stage}), None, stage=stage)["row"]
        set_status(cloud_client, pid, stage, "in_review")
        assert approve(cloud_client, pid, saved, stage=stage)["status"] == "approved"
        rpc(
            cloud_client,
            "stage_mark_applied",
            p_project_id=pid,
            p_stage=stage,
            p_plan_id=saved["plan_id"],
            p_version=1,
            p_files=[],
        )
    never = rpc(
        cloud_client,
        "stage_reopen",
        p_project_id=pid,
        p_stage="routing",
        p_from_version=None,
        p_reason="x",
    )
    assert never["conflict"] == {"code": "INVALID_TRANSITION", "reason": "never_approved"}
    result = rpc(
        cloud_client,
        "stage_reopen",
        p_project_id=pid,
        p_stage="devices",
        p_from_version=None,
        p_reason="thêm ổ cắm",
    )
    assert result["row"]["version"] == 2 and result["row"]["restored_from"]["version"] == 1
    states = {s["stage"]: s for s in result["stage_states"]}
    assert states["devices"]["status"] == "in_review"
    assert states["panels"]["status"] == "stale"
    assert states["panels"]["stale_reason"]["changed_stage"] == "devices"


def test_project_state_save_optimistic_conflict(cloud_client, cloud_project):
    pid = cloud_project["id"]
    file_row = (
        cloud_client.table("project_files")
        .insert(
            {
                "project_id": pid,
                "file_kind": "architecture",
                "original_name": "a.ifc",
                "object_path": f"{pid}/architecture/{uuid.uuid4().hex}.ifc",
                "size_bytes": 1,
                "sha256": hashlib.sha256(b"a").hexdigest(),
                "ifc_schema": "IFC4",
            }
        )
        .execute()
        .data[0]
    )
    patch = {"phase": "IFC_LOADED", "architecture_file_id": file_row["id"], "model_revision": "m"}
    created = rpc(
        cloud_client, "project_state_save", p_project_id=pid, p_expected_revision=0, p_patch=patch
    )
    assert created["row"]["state_revision"] == 1
    stages = cloud_client.table("stage_states").select("stage").eq("project_id", pid).execute()
    assert len(stages.data) == 6
    updated = rpc(
        cloud_client,
        "project_state_save",
        p_project_id=pid,
        p_expected_revision=1,
        p_patch={"phase": "QUESTIONNAIRE", "last_error": None},
    )
    assert updated["row"]["state_revision"] == 2 and updated["row"]["phase"] == "QUESTIONNAIRE"
    conflict = rpc(
        cloud_client,
        "project_state_save",
        p_project_id=pid,
        p_expected_revision=1,
        p_patch={"phase": "IFC_LOADED"},
    )
    assert conflict["conflict"] == {"code": "VERSION_CONFLICT", "current_revision": 2}
    unknown = rpc(
        cloud_client,
        "project_state_save",
        p_project_id=pid,
        p_expected_revision=2,
        p_patch={"state_revision": 99},
    )
    assert unknown["conflict"]["code"] == "INVALID_TOOL_CALL"


def test_anon_cannot_read_runtime_tables(cloud_config):
    with psycopg.connect(cloud_config.db_url, connect_timeout=30) as conn:
        for role in ("anon", "authenticated"):
            for table in RUNTIME_TABLES:
                with conn.transaction(force_rollback=True), conn.cursor() as cur:
                    cur.execute(f"set local role {role}")
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        cur.execute(f"select 1 from public.{table} limit 1")
            with conn.transaction(force_rollback=True), conn.cursor() as cur:
                cur.execute(f"set local role {role}")
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    cur.execute(
                        "select public.design_save_revision(gen_random_uuid(), 'devices', "
                        "'{}'::jsonb, null)"
                    )
        with conn.cursor() as cur:
            cur.execute(
                "select relname from pg_class where relnamespace = 'public'::regnamespace "
                "and relname = any(%s) and not relrowsecurity",
                (list(RUNTIME_TABLES),),
            )
            assert cur.fetchall() == []


def test_service_role_cannot_delete_or_rewrite_history(cloud_client, cloud_project, cloud_config):
    pid = cloud_project["id"]
    saved = save(cloud_client, pid, make_row(pid, {"n": 1}), None)["row"]
    with pytest.raises(Exception, match="42501|permission denied"):
        cloud_client.table("design_revisions").delete().eq("id", saved["id"]).execute()
    with psycopg.connect(cloud_config.db_url, connect_timeout=30) as conn:
        with conn.transaction(force_rollback=True), conn.cursor() as cur:
            with pytest.raises(psycopg.errors.RaiseException, match="bất biến"):
                cur.execute(
                    "update public.design_revisions set payload = '{}'::jsonb where id = %s",
                    (saved["id"],),
                )
