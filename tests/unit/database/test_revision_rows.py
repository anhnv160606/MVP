"""F001 — hàm dựng row ``design_revisions`` khớp cột SQL của migration runtime."""

import re
from pathlib import Path

import pytest

from contracts.common import (
    RevisionDiff,
    RevisionRef,
    SourceRefs,
    Stage,
    ValidationReport,
    canonical_hash,
)
from database.revision_rows import (
    DB_ONLY_COLUMNS,
    REVISION_ROW_FIELDS,
    revision_to_row,
    row_to_revision,
)

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "supabase" / "migrations" / "20261201000000_runtime_schema.sql"
HASH = "b" * 64


def table_columns(table: str) -> set[str]:
    sql = MIGRATION.read_text(encoding="utf-8")
    body = re.search(rf"create table public\.{table} \((.*?)\n\);", sql, re.S)
    assert body, f"không tìm thấy bảng {table}"
    columns = set()
    for line in body.group(1).splitlines():
        match = re.match(r"\s{4}([a-z_]+)\s+(uuid|text|bigint|int|jsonb|timestamptz|boolean)", line)
        if match:
            columns.add(match.group(1))
    return columns


def make_row(**overrides):
    payload = {"devices": [{"id": "d1", "x_m": 1.25}]}
    refs = SourceRefs(
        project_id="p", architecture_file_id="f", model_revision="m", playbook_revision=HASH
    )
    args = dict(
        request_id="req-1",
        payload=payload,
        schema_version=1,
        source_refs=refs,
        validation=ValidationReport(valid=True, validated_payload_hash=canonical_hash(payload)),
        diff=RevisionDiff(base_version=None),
        created_by="agent",
    )
    args.update(overrides)
    return revision_to_row(**args)


def test_row_fields_are_design_revision_columns():
    columns = table_columns("design_revisions")
    assert REVISION_ROW_FIELDS <= columns
    assert DB_ONLY_COLUMNS <= columns


def test_contract_fields_match_table_columns():
    from contracts.common import DesignRevision

    assert set(DesignRevision.model_fields) | DB_ONLY_COLUMNS == table_columns("design_revisions")


def test_revision_to_row_hashes_payload_canonically():
    row = make_row()
    assert row["payload_hash"] == canonical_hash({"devices": [{"x_m": 1.25, "id": "d1"}]})
    assert row["validation"]["validated_payload_hash"] == row["payload_hash"]
    assert row["review_status"] == "pending_review"
    assert row["restored_from"] is None


def test_revision_to_row_serializes_restored_from():
    ref = RevisionRef(stage=Stage.DEVICES, plan_id="p1", version=2, payload_hash=HASH)
    row = make_row(restored_from=ref, created_by="engineer")
    assert row["restored_from"] == {
        "stage": "devices",
        "plan_id": "p1",
        "version": 2,
        "payload_hash": HASH,
    }


@pytest.mark.parametrize(
    "bad", [{"request_id": ""}, {"request_id": "x" * 129}, {"schema_version": 0}]
)
def test_revision_to_row_rejects_invalid_arguments(bad):
    with pytest.raises(ValueError):
        make_row(**bad)


def test_row_to_revision_roundtrip_from_db_row():
    row = make_row()
    db_row = {
        **row,
        "id": "00000000-0000-0000-0000-000000000001",
        "project_id": "00000000-0000-0000-0000-0000000000aa",
        "stage": "devices",
        "plan_id": "00000000-0000-0000-0000-0000000000bb",
        "version": 1,
        "parent_version": None,
        "reviewed_by": None,
        "reviewed_at": None,
        "applied_at": None,
        "created_at": "2026-12-01T00:00:00+00:00",
    }
    revision = row_to_revision(db_row)
    assert revision.stage is Stage.DEVICES
    assert revision.payload_hash == row["payload_hash"]
    assert revision.validation.valid is True


def test_other_runtime_tables_exist_in_migration():
    for table in (
        "project_state",
        "stage_states",
        "design_contexts",
        "design_revisions",
        "artifacts",
        "change_proposals",
        "pipeline_events",
        "agent_turns",
    ):
        assert table_columns(table)
    assert {"state_revision", "phase", "architecture_file_id", "model_revision"} <= table_columns(
        "project_state"
    )
