"""F005 — Orchestrator với store thật trên Supabase project test (marker cloud). Runner của test lưu
draft qua RPC ``design_save_revision`` hoặc không lưu gì."""

from __future__ import annotations

import asyncio
import hashlib
import uuid

import pytest

from contracts.common import RevisionDiff, SourceRefs, Stage, ValidationReport, canonical_hash
from database.errors import StoreConflict
from database.event_store import EventStore
from database.project_store import ProjectStore, create_file_record
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from database.supabase_client import ThreadLocalClient
from supabase import create_client
from workflow.orchestrator import Orchestrator, RunOutcome
from workflow.pipeline import Phase

pytestmark = pytest.mark.cloud


def run(coro):
    return asyncio.run(coro)


class Env:
    def __init__(self, client, project_id, file_id):
        self.client, self.pid, self.file_id = client, project_id, file_id
        self.projects, self.revisions = ProjectStore(client), RevisionStore(client)
        self.save_draft = True
        self.applier_calls = 0
        self.fail_apply_once = False
        self.sizing_runs = 0

    def save(self, stage: Stage, note: str) -> dict:
        payload = {"stage": str(stage), "note": note}
        latest = self.revisions.latest(self.pid, stage)
        refs = SourceRefs(
            project_id=self.pid,
            architecture_file_id=self.file_id,
            model_revision="m1",
            playbook_revision="c" * 64,
        )
        row = revision_to_row(
            request_id=uuid.uuid4().hex,
            payload=payload,
            schema_version=1,
            source_refs=refs,
            validation=ValidationReport(valid=True, validated_payload_hash=canonical_hash(payload)),
            diff=RevisionDiff(base_version=latest["version"] if latest else None),
            created_by="agent",
        )
        saved = self.revisions.save(self.pid, stage, row, latest["version"] if latest else None)
        return {"plan_id": saved["row"]["plan_id"], "version": saved["row"]["version"]}


class SavingRunner:
    def __init__(self, env: Env):
        self.env = env

    async def run(self, context):
        if self.env.save_draft:
            self.env.save(context.stage, f"{context.stage} draft")
        return RunOutcome(text="xong")


class SizingEngineRunner:
    """Sizing do engine tự chạy (§7.4): không có LLM, lưu draft trực tiếp."""

    def __init__(self, env: Env):
        self.env = env

    async def run(self, context):
        self.env.sizing_runs += 1
        self.env.save(Stage.SIZING, "engine")
        return RunOutcome(text="sizing engine")


class Applier:
    def __init__(self, env: Env):
        self.env = env

    def apply(self, project_id, stage, revision, reviewer):
        self.env.applier_calls += 1
        if self.env.fail_apply_once:
            self.env.fail_apply_once = False
            raise OSError("giả lập crash sau khi ghi APPLYING")
        return [{"kind": "ifc_layer", "file_id": self.env.file_id}]


@pytest.fixture
def env(cloud_config, cloud_project):
    # như app: mỗi luồng một client (client HTTP/2 dùng chung giữa các luồng làm đứt kết nối)
    cloud_client = ThreadLocalClient(lambda: create_client(cloud_config.url, cloud_config.key))
    pid = cloud_project["id"]
    file_row = create_file_record(
        cloud_client,
        {
            "project_id": pid,
            "file_kind": "architecture",
            "original_name": "a.ifc",
            "object_path": f"{pid}/architecture/{uuid.uuid4().hex}.ifc",
            "size_bytes": 1,
            "sha256": hashlib.sha256(b"a").hexdigest(),
            "ifc_schema": "IFC4",
            "status": "ready",
        },
    )
    environment = Env(cloud_client, pid, file_row["id"])
    environment.projects.create_state(pid, architecture_file_id=file_row["id"], model_revision="m1")
    runner = SavingRunner(environment)
    environment.orch = Orchestrator(
        environment.projects,
        environment.revisions,
        events=EventStore(cloud_client),
        runners={
            Stage.DEVICES: runner,
            Stage.PANELS: runner,
            Stage.ROUTING: runner,
            Stage.SIZING: SizingEngineRunner(environment),
        },
        appliers={stage: Applier(environment) for stage in list(Stage)[1:5]},
        questionnaire_source=lambda project_id: 1,
    )
    environment.orch.sync_questionnaire(pid)
    return environment


def status(env, stage):
    return env.revisions.stage_state(env.pid, stage).status


def test_saved_draft_enters_review(env):
    result = run(env.orch.run_stage(env.pid, Stage.DEVICES, "Đặt thiết bị"))
    assert status(env, Stage.DEVICES) == "in_review"
    assert result["state"]["phase"] == Phase.REVIEW_DEVICES
    events = EventStore(env.client).events(env.pid, result["run_id"])
    assert [e["type"] for e in events] == ["stage_status", "done"]


def test_run_without_draft_does_not_enter_review(env):
    env.save_draft = False
    result = run(env.orch.run_stage(env.pid, Stage.DEVICES, "Đặt thiết bị"))
    assert status(env, Stage.DEVICES) == "not_started"
    assert result["state"]["last_error"]["code"] == "NO_DRAFT_SAVED"


def test_four_stages_run_without_approval_and_export_waits_for_the_final_one(env):
    for stage in (Stage.DEVICES, Stage.PANELS, Stage.ROUTING, Stage.SIZING):
        run(env.orch.run_stage(env.pid, stage, "go"))
        assert status(env, stage) == "in_review"
    assert env.sizing_runs == 1 and env.applier_calls == 0
    with pytest.raises(StoreConflict) as info:
        run(env.orch.export(env.pid))
    assert info.value.details["reason"] == "not_finalized"


def test_restart_running_resets_with_interrupted(env):
    env.save(Stage.DEVICES, "draft trước khi process chết")
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "running", expected="not_started")
    fresh = Orchestrator(env.projects, env.revisions)
    assert fresh.recover(env.pid) == [Stage.DEVICES]
    assert status(env, Stage.DEVICES) == "in_review"
    assert env.projects.get_state(env.pid).last_error["code"] == "INTERRUPTED"
