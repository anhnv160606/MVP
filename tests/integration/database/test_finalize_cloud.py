"""M38 — RPC ``design_finalize``, ``design_finalize_done`` trên Supabase project test."""

from __future__ import annotations

import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from postgrest.exceptions import APIError

from contracts.approval import BUNDLE_STAGES, BundleItem
from contracts.common import (
    RevisionDiff,
    RevisionRef,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from database.approval_store import ApprovalStore
from database.errors import StoreConflict, VersionConflict
from database.revision_rows import revision_to_row
from tests.integration.database.test_orchestrator_cloud import env  # noqa: F401
from workflow.pipeline import UPSTREAM

pytestmark = pytest.mark.cloud
MIGRATION = Path("supabase/migrations/20261229000000_design_approvals.sql")


def save(env, stage, *, valid=True, bad_hash=False, playbook="c" * 64, pins=None, **refs):  # noqa: F811
    """Bản nháp mới ghim đúng bản nháp hiện tại của stage trước, trừ khi test đổi."""
    latest = env.revisions.latest(env.pid, stage)
    upstream = []
    for source in UPSTREAM[stage]:
        row = env.revisions.latest(env.pid, source)
        upstream.append(
            RevisionRef(
                stage=source,
                plan_id=str(row["plan_id"]),
                version=(pins or {}).get(source, row["version"]),
                payload_hash=row["payload_hash"],
            )
        )
    payload = {"stage": str(stage), "n": uuid.uuid4().hex}
    row = revision_to_row(
        request_id=uuid.uuid4().hex,
        payload=payload,
        schema_version=1,
        source_refs=SourceRefs(
            **{
                "project_id": env.pid,
                "architecture_file_id": env.file_id,
                "model_revision": "m1",
                "questionnaire_revision": 1,
                "playbook_revision": playbook,
                "upstream": upstream,
                **refs,
            }
        ),
        validation=ValidationReport(
            valid=valid, validated_payload_hash="d" * 64 if bad_hash else canonical_hash(payload)
        ),
        diff=RevisionDiff(base_version=None),
        created_by="agent",
    )
    env.revisions.save(env.pid, stage, row, latest["version"] if latest else None)
    status = env.revisions.stage_state(env.pid, stage).status
    env.revisions.set_stage_status(env.pid, stage, "in_review", expected=status)


def save_all(env, **over):  # noqa: F811
    for stage in BUNDLE_STAGES:
        save(env, stage, **over.get(str(stage), {}))


def bundle(env):  # noqa: F811
    rows = {s: env.revisions.latest(env.pid, s) for s in BUNDLE_STAGES}
    return {
        s: BundleItem(plan_id=r["plan_id"], version=r["version"], payload_hash=r["payload_hash"])
        for s, r in rows.items()
    }


def finalize(env, request_id="r1", items=None):  # noqa: F811
    return ApprovalStore(env.client).finalize(
        env.pid, items or bundle(env), reviewer="eng", request_id=request_id, acknowledged=["X"]
    )


def statuses(env):  # noqa: F811
    states = env.revisions.stage_states(env.pid)
    return [states[s].status for s in BUNDLE_STAGES]


@pytest.mark.parametrize(
    ("over", "code", "reason", "stage"),
    [
        ({"panels": {"valid": False}}, "INVALID_TRANSITION", "validation_invalid", None),
        ({"routing": {"bad_hash": True}}, "STALE_SOURCE", "validation_hash_mismatch", "routing"),
        ({"sizing": {"model_revision": "cũ"}}, "STALE_SOURCE", "model_revision", "sizing"),
        ({"panels": {"playbook": "e" * 64}}, "STALE_SOURCE", "playbook_revision", "panels"),
        (
            {"devices": {"questionnaire_revision": 9}},
            "STALE_SOURCE",
            "questionnaire_revision",
            "devices",
        ),
        ({"sizing": {"pins": {Stage.ROUTING: 9}}}, "STALE_SOURCE", "upstream", "sizing"),
        ({"routing": {"pins": {Stage.DEVICES: 9}}}, "STALE_SOURCE", "upstream", "routing"),
    ],
)
def test_each_unmet_condition_is_refused_and_writes_nothing(env, over, code, reason, stage):  # noqa: F811
    save_all(env, **over)
    with pytest.raises(StoreConflict) as info:
        finalize(env)
    assert (info.value.code, info.value.details["reason"]) == (code, reason)
    assert info.value.details.get("stage") == stage
    assert statuses(env) == ["in_review"] * 4
    assert ApprovalStore(env.client).latest(env.pid) is None


def test_version_hash_busy_and_outdated_are_refused(env):  # noqa: F811
    save_all(env)
    seen = bundle(env)
    wrong = {**seen, Stage.PANELS: seen[Stage.PANELS].model_copy(update={"payload_hash": "f"})}
    with pytest.raises(VersionConflict):
        finalize(env, items=wrong)
    save(env, Stage.SIZING)
    with pytest.raises(VersionConflict) as old:
        finalize(env, items=seen)
    assert old.value.details["stage"] == "sizing" and old.value.details["current_version"] == 2
    for status, code, reason in (
        ("running", "INVALID_TRANSITION", "stage_busy"),
        ("stale", "STALE_SOURCE", "needs_update"),
    ):
        env.revisions.set_stage_status(env.pid, Stage.ROUTING, status, expected="in_review")
        with pytest.raises(StoreConflict) as info:
            finalize(env)
        assert (info.value.code, info.value.details["reason"]) == (code, reason)
        env.revisions.set_stage_status(env.pid, Stage.ROUTING, "in_review", expected=status)


def test_finalize_resume_done_and_edit_after(env):  # noqa: F811
    store = ApprovalStore(env.client)
    save_all(env)
    first = finalize(env)
    assert first.status == "applying" and statuses(env) == ["applying"] * 4
    assert finalize(env, "tải lại trang").approval_id == first.approval_id
    files = {
        Stage.DEVICES: [{"kind": "ifc_layer", "file_id": env.file_id, "content_hash": "a" * 64}]
    }
    done = store.done(env.pid, first.approval_id, files=files)
    assert done.status == "applied" and statuses(env) == ["approved"] * 4
    assert store.done(env.pid, first.approval_id, files=files).finished_at == done.finished_at
    row = env.revisions.latest(env.pid, Stage.SIZING)
    assert (row["review_status"], row["reviewed_by"]) == ("approved", "eng") and row["applied_at"]
    artifacts = env.client.table("artifacts").select("id").eq("project_id", env.pid).execute().data
    assert len(artifacts) == 1

    save(env, Stage.SIZING)  # sửa sau duyệt: bộ cũ giữ nguyên, duyệt lại dùng ba bản đã duyệt
    assert store.latest(env.pid, "applied") == done
    with pytest.raises(StoreConflict) as reused:
        finalize(env)
    assert reused.value.details["reason"] == "request_id_reused"
    second = finalize(env, "r2")
    store.done(env.pid, second.approval_id)
    state = env.revisions.stage_state(env.pid, Stage.SIZING)
    assert (state.status, state.approved_version) == ("approved", 2)


def test_closed_with_an_error_gives_the_drafts_back(env):  # noqa: F811
    store = ApprovalStore(env.client)
    save_all(env)
    failed = store.done(env.pid, finalize(env).approval_id, error={"code": "IFC_WRITE_FAILED"})
    assert failed.status == "failed" and statuses(env) == ["in_review"] * 4
    assert env.revisions.stage_state(env.pid, Stage.DEVICES).approved_version is None
    assert env.revisions.latest(env.pid, Stage.DEVICES)["review_status"] == "pending_review"
    retried = finalize(env)
    assert retried.approval_id == failed.approval_id and retried.status == "applying"


def test_two_clicks_at_once_make_one_approval(env):  # noqa: F811
    save_all(env)
    items = bundle(env)
    with ThreadPoolExecutor(2) as pool:
        found = list(pool.map(lambda r: finalize(env, r, items).approval_id, ("a", "b")))
    assert found[0] == found[1]


def test_approvals_are_read_only_for_the_backend_key(env):  # noqa: F811
    save_all(env)
    approval = finalize(env)
    table = env.client.table("design_approvals")
    for write in (table.update({"status": "applied"}), table.delete()):
        with pytest.raises(APIError) as refused:
            write.eq("id", approval.approval_id).execute()
        assert refused.value.code == "42501"


@pytest.mark.parametrize("matching", [True, False])
def test_old_project_approved_stage_by_stage_becomes_one_bundle(env, cloud_config, matching):  # noqa: F811
    """Chạy lại đúng câu lệnh chuyển dữ liệu của migration, trong transaction bị hủy."""
    save_all(env, **({} if matching else {"sizing": {"pins": {Stage.PANELS: 9}}}))
    sql = MIGRATION.read_text(encoding="utf-8")
    statement = re.search(
        r"insert into public\.design_approvals \(\n    project_id, request_id, bundle, reviewer, status.*?;",
        sql,
        re.S,
    )
    assert statement is not None
    query = statement.group(0).replace(
        "where s.stage in", f"where s.project_id = '{uuid.UUID(env.pid)}' and s.stage in"
    )
    with psycopg.connect(cloud_config.db_url, connect_timeout=30) as conn:
        with conn.transaction(force_rollback=True), conn.cursor() as cur:
            cur.execute(
                "update public.design_revisions set review_status = 'approved',"
                " reviewed_by = 'cũ', reviewed_at = now(), applied_at = now()"
                " where project_id = %s",
                (env.pid,),
            )
            cur.execute(
                "update public.stage_states set approved_plan_id = draft_plan_id,"
                " approved_version = draft_version, status = 'approved'"
                " where project_id = %s and draft_version is not null",
                (env.pid,),
            )
            cur.execute(query)
            cur.execute(
                "select status, reviewer, bundle from public.design_approvals"
                " where project_id = %s",
                (env.pid,),
            )
            rows = cur.fetchall()
    if not matching:
        assert rows == []
        return
    [(status, reviewer, items)] = rows
    assert (status, reviewer) == ("applied", "cũ")
    assert {s: i["version"] for s, i in items.items()} == {str(s): 1 for s in BUNDLE_STAGES}
