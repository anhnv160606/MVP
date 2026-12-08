"""F005 — Orchestrator + Agent thật + ScriptedLLM trên Supabase project test (marker cloud).

Runner của test dùng ``Agent`` với ``ToolRegistry.subset(toolset_for(stage))``: tool lưu draft
ghi ``design_revisions`` qua RPC thật; tool đặc quyền (``*_approve``) chỉ đăng ký ``system``.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid

import pytest

from agent.agent import Agent
from agent.orchestrator import Orchestrator, RunOutcome
from agent.pipeline import Phase, toolset_for
from contracts.common import RevisionDiff, SourceRefs, Stage, ValidationReport, canonical_hash
from database.errors import StoreConflict
from database.event_store import EventStore
from database.project_store import ProjectStore, create_file_record
from database.revision_rows import revision_to_row
from database.revision_store import RevisionStore
from tests.fakes.scripted_llm import ScriptedLLM, call, say
from tools.registry import ToolRegistry

pytestmark = pytest.mark.cloud

SAVE_TOOL = {
    Stage.DEVICES: "placement_upsert_room",  # F040: lưu từng phòng
    Stage.PANELS: "panel_save_draft",
    Stage.ROUTING: "routing_save_draft",
}


def run(coro):
    return asyncio.run(coro)


class Env:
    def __init__(self, client, project_id, file_id):
        self.client, self.pid, self.file_id = client, project_id, file_id
        self.projects, self.revisions = ProjectStore(client), RevisionStore(client)
        self.scripts: dict[Stage, list[list]] = {stage: [] for stage in SAVE_TOOL}
        self.llms: list[ScriptedLLM] = []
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


class AgentRunner:
    def __init__(self, env: Env):
        self.env = env

    async def run(self, context):
        env, stage = self.env, context.stage
        registry = ToolRegistry()

        def save(note: str) -> dict:
            """Lưu bản nháp hoàn chỉnh của stage thành revision mới chờ kỹ sư duyệt."""
            return env.save(stage, note)

        def approve() -> dict:
            """Duyệt draft — chỉ hệ thống được gọi; không bao giờ nằm trong toolset Agent."""
            raise AssertionError("LLM không được gọi tool duyệt")

        registry.add(save, name=SAVE_TOOL[stage])
        registry.add(approve, name=f"{stage}_approve", kind="system")
        llm = ScriptedLLM(env.scripts[stage].pop(0))
        env.llms.append(llm)
        text = await Agent(llm, registry.subset(toolset_for(stage)), max_rounds=4).run(
            context.message
        )
        return RunOutcome(text=text)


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
def env(cloud_client, cloud_project):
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
    runner = AgentRunner(environment)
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


def saving_script(stage):
    return [call(SAVE_TOOL[stage], {"note": f"{stage} draft"}), say("Đã lưu draft.")]


def approve_latest(env, stage):
    latest = env.revisions.latest(env.pid, stage)
    return run(env.orch.approve(env.pid, stage, latest["plan_id"], latest["version"], "eng"))


def status(env, stage):
    return env.revisions.stage_state(env.pid, stage).status


def test_agent_save_enters_review_and_privileged_tool_hidden(env):
    env.scripts[Stage.DEVICES].append(saving_script(Stage.DEVICES))
    result = run(env.orch.run_stage(env.pid, Stage.DEVICES, "Đặt thiết bị"))
    assert status(env, Stage.DEVICES) == "in_review"
    assert result["state"]["phase"] == Phase.REVIEW_DEVICES
    llm = env.llms[-1]
    assert "placement_upsert_room" in llm.tool_names and "devices_approve" not in llm.tool_names
    assert llm.tool_results[0][1]["status"] == "ok"
    events = EventStore(env.client).events(env.pid, result["run_id"])
    assert [e["type"] for e in events] == ["stage_status", "done"]


def test_run_without_draft_does_not_enter_review(env):
    env.scripts[Stage.DEVICES].append(
        [call("devices_approve", {}), say("Tôi nghĩ phương án đã xong.")]
    )
    result = run(env.orch.run_stage(env.pid, Stage.DEVICES, "Đặt thiết bị"))
    assert status(env, Stage.DEVICES) == "not_started"
    assert result["state"]["last_error"]["code"] == "NO_DRAFT_SAVED"
    denied = env.llms[-1].tool_results[0][1]
    assert denied["status"] == "error" and denied["issues"][0]["code"] == "INVALID_TOOL_CALL"


def test_approve_after_crash_in_applying_is_idempotent(env):
    env.scripts[Stage.DEVICES].append(saving_script(Stage.DEVICES))
    run(env.orch.run_stage(env.pid, Stage.DEVICES, "x"))
    env.fail_apply_once = True
    with pytest.raises(OSError):
        approve_latest(env, Stage.DEVICES)
    assert status(env, Stage.DEVICES) == "applying"
    view = approve_latest(env, Stage.DEVICES)
    assert view["phase"] == Phase.DEVICES_APPROVED and env.applier_calls == 2
    revisions = (
        env.client.table("design_revisions").select("id").eq("project_id", env.pid).execute()
    )
    artifacts = env.client.table("artifacts").select("id").eq("project_id", env.pid).execute()
    assert len(revisions.data) == 1 and len(artifacts.data) == 1


def test_routing_approval_triggers_sizing_and_reopen_marks_stale(env):
    for stage in (Stage.DEVICES, Stage.PANELS, Stage.ROUTING):
        env.scripts[stage].append(saving_script(stage))
        run(env.orch.run_stage(env.pid, stage, "go"))
        view = approve_latest(env, stage)
    assert env.sizing_runs == 1
    assert status(env, Stage.SIZING) == "in_review"
    assert view["phase"] == Phase.REVIEW_SIZING

    with pytest.raises(StoreConflict) as info:
        run(env.orch.run_stage(env.pid, Stage.EXPORT, "x"))
    assert info.value.code == "INVALID_TRANSITION"

    run(env.orch.reopen(env.pid, Stage.PANELS, reason="đổi tủ"))
    assert status(env, Stage.PANELS) == "in_review"
    assert status(env, Stage.ROUTING) == "stale"
    assert status(env, Stage.DEVICES) == "approved"
    assert env.projects.get_state(env.pid).phase == Phase.REVIEW_PANELS


def test_restart_running_resets_with_interrupted(env):
    env.save(Stage.DEVICES, "draft trước khi process chết")
    env.revisions.set_stage_status(env.pid, Stage.DEVICES, "running", expected="not_started")
    fresh = Orchestrator(env.projects, env.revisions)
    assert fresh.recover(env.pid) == [Stage.DEVICES]
    assert status(env, Stage.DEVICES) == "in_review"
    assert env.projects.get_state(env.pid).last_error["code"] == "INTERRUPTED"
