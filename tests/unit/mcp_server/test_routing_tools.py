"""M06 — tool MCP của stage ``routing`` và ``sizing`` (quyết định người dùng 2026-12-22).

M25 (quyết định người dùng 2026-12-23): host sửa được mọi phần tử, gồm chọn và đặt trục đứng, chọn
catalog ở ``sizing``; trường kỹ sư đã khóa vẫn bị từ chối. Client MCP trong tiến trình, fake Supabase; engine
đi tuyến **thật** (M22) trên mô hình 2 tầng giả lập của ``test_routing_run`` (không IFC).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from contracts.common import ErrorCode, SourceRefs, Stage, ToolResult
from database.project_store import ProjectStore
from tests.support.mcp_harness import HOST_TOOLS, create_project, make_backend, run_client
from tests.unit.mcp_server.test_sessions import call, code
from tests.unit.workflow.test_pipeline_transitions import save_revision
from tests.unit.workflow.test_routing_run import BEST, FEEDERS, MAIN, OTHER, UPPER, ModelTools
from tools.phase3.routing_drafts import RoutingDraftService
from workflow.host_tools import HostTools
from workflow.orchestrator import RunOutcome

PLAYBOOK = "c" * 64  # cùng playbook với save_revision
ROUTING_TOOLS = {"pipeline_get_status", "pipeline_propose_change", "routing_get_draft",
                 "routing_modify_draft", "routing_place_riser", "draft_get_form"}  # fmt: skip
SIZING_TOOLS = {"pipeline_get_status", "pipeline_propose_change", "sizing_get_draft",
                "sizing_explain_entity", "sizing_modify_draft", "draft_get_form"}  # fmt: skip


class EngineRunner:
    """Runner của stage routing chạy engine M22 thật (``routing_run``) trên mô hình giả lập."""

    def __init__(self, service: RoutingDraftService):
        self.service = service

    async def run(self, context):  # noqa: ANN001, ANN201
        self.service.routing_run()
        return RunOutcome(text="engine routing")


class Editor:
    """Editor routing của Orchestrator (đường ``in_review``), ghi lại ``actor`` mà nó nhận."""

    def __init__(self, service: RoutingDraftService):
        self.service, self.actors = service, []

    def modify(self, project_id, stage, plan_id, version, operations, actor):  # noqa: ANN001, ANN201
        self.actors.append(actor)
        output, notes = self.service.modify(version, operations, actor)
        return {**output.model_dump(mode="json"), "assumptions": notes}

    def place_riser(self, project_id, request, actor="engineer"):  # noqa: ANN001, ANN201
        self.actors.append(actor)
        return self.service.place_riser(request, actor)


@pytest.fixture
def world(tmp_path):
    settings, client, backend = make_backend(tmp_path)
    pid = create_project(settings, backend, name="mcp-m06")
    for stage in (Stage.QUESTIONNAIRE, Stage.DEVICES, Stage.PANELS):
        backend.revisions.set_stage_status(pid, stage, "approved", expected="not_started")
    # Routing đọc bản nháp hiện tại của các stage trước (M32).
    for stage in (Stage.DEVICES, Stage.PANELS):
        save_revision(backend.revisions, pid, stage)
    refs = SourceRefs(
        project_id=pid,
        architecture_file_id="file-1",
        model_revision=ProjectStore(client).get_state(pid).model_revision,
        playbook_revision=PLAYBOOK,
    )
    service = RoutingDraftService(
        pid,
        tools=ModelTools([MAIN, UPPER], FEEDERS, (OTHER, BEST)),
        revisions=backend.revisions,
        source_refs=refs,
    )
    tools = HostTools(backend, settings)
    orch = tools.orchestrator
    orch.runners = {Stage.ROUTING: EngineRunner(service)}
    orch.playbook_source = lambda _pid: PLAYBOOK
    editor = Editor(service)
    orch.editors[Stage.ROUTING] = editor
    return SimpleNamespace(
        settings=settings, backend=backend, pid=pid, tools=tools, service=service, editor=editor
    )


def args(world, **extra):  # noqa: ANN001, ANN003, ANN201
    return {"project_id": world.pid, **extra}


def version(world, stage=Stage.ROUTING) -> int:  # noqa: ANN001
    return int(world.backend.revisions.latest(world.pid, stage)["version"])


def route_of(world, owner_id: str):  # noqa: ANN001, ANN201
    plan = world.service.payload_of(world.service.latest())
    return next(r for r in plan.routes if r.owner_id == owner_id)


def test_routing_tools_need_an_open_session(world):
    ((got, err),) = call(world, ("routing_get_draft", args(world)))
    assert err and code(got) == ErrorCode.INVALID_TRANSITION
    assert "stage_start" in got["issues"][0]["message"]


def test_stage_start_runs_the_engine_and_host_reads_the_draft(world):
    (start, e1), (draft, e2), (risers, e3) = call(
        world,
        ("stage_start", args(world, stage="routing")),
        ("routing_get_draft", args(world)),
        ("routing_get_draft", args(world, section="riser_candidates")),
    )
    assert not (e1 or e2 or e3), (start, draft, risers)
    # Chỉ đọc + sửa nhỏ: không còn tool dựng tuyến cũ (route_feeders, save_draft...).
    assert set(start["data"]["tools"]) == ROUTING_TOOLS
    data = draft["data"]
    assert data["version"] == 1 and data["summary"]["routes"] == 2
    owners = {item["owner_id"] for item in draft["data"]["items"]}
    assert owners == {"f-t2", "c-mix"}
    issues = {(i["code"], i.get("entity_id")) for i in data["validation"]["issues"]}
    assert (ErrorCode.NO_ROUTE.value, "f-supply") in issues  # không bịa tuyến từ điểm đấu nối
    assert (ErrorCode.RISER_UNCONFIRMED.value, "riser-other") in issues
    assert [c["riser_id"] for c in risers["data"]["items"]][0] == "riser-other"


def test_host_changes_the_riser_and_the_engineer_still_confirms(world):
    call(world, ("stage_start", args(world, stage="routing")))
    feeder = route_of(world, "f-t2")
    op = {
        "op": "set",
        "entity_type": "route",
        "entity_id": feeder.route_id,
        "path": "riser_id",
        "value": "riser-best",
        "reason": "Trục gần hộp kỹ thuật hơn",
    }
    ((got, err),) = call(
        world, ("routing_modify_draft", args(world, expected_version=1, operations=[op]))
    )
    assert not err, got
    after = route_of(world, "f-t2")
    assert after.riser_id == "riser-best" and after.meta.agent_locked_fields == ["riser_id"]
    assert "warning:RISER_UNCONFIRMED" in got["data"]["issue_counts"]


def test_host_reorders_stops_in_session_and_engineer_lock_wins(world):
    call(world, ("stage_start", args(world, stage="routing")))
    circuit = route_of(world, "c-mix")
    reversed_stops = list(reversed(circuit.stops))
    op = {
        "op": "set",
        "entity_type": "route",
        "entity_id": circuit.route_id,
        "path": "stops",
        "value": reversed_stops,
        "reason": "Kỹ sư muốn đi ổ cắm trước",
    }
    ((edit, err),) = call(
        world, ("routing_modify_draft", args(world, expected_version=1, operations=[op]))
    )
    assert not err, edit
    assert edit["data"]["version"] == 2 and version(world) == 2
    assert route_of(world, "c-mix").stops == reversed_stops
    assert world.backend.revisions.stage_state(world.pid, Stage.ROUTING).status == "running"

    # Kỹ sư khóa thứ tự trên Workbench → host không ghi đè (LOCK_CONFLICT, không tạo version).
    lock = {**op, "op": "lock", "value": None, "reason": "Kỹ sư chốt thứ tự"}
    world.service.modify(2, [lock], "engineer")
    again = {**op, "value": circuit.stops}
    ((got, err),) = call(
        world, ("routing_modify_draft", args(world, expected_version=3, operations=[again]))
    )
    assert err and code(got) == ErrorCode.LOCK_CONFLICT
    assert version(world) == 3 and route_of(world, "c-mix").stops == reversed_stops
    # version cũ → VERSION_CONFLICT
    kind = {
        "op": "set",
        "entity_type": "containment",
        "entity_id": world.service.payload_of(world.service.latest())
        .containments[0]
        .containment_id,
        "path": "kind",
        "value": "trunking",
        "reason": "Máng nổi",
    }
    ((stale, err),) = call(
        world, ("routing_modify_draft", args(world, expected_version=1, operations=[kind]))
    )
    assert err and code(stale) == ErrorCode.VERSION_CONFLICT


def test_modify_in_review_goes_through_the_orchestrator_as_agent(world):
    (_start, _e1), (submit, e2) = call(
        world,
        ("stage_start", args(world, stage="routing")),
        ("stage_submit", args(world, stage="routing")),
    )
    assert not e2, submit
    assert submit["data"]["review_url"].endswith("stage=routing&version=1")
    containment = world.service.payload_of(world.service.latest()).containments[0]
    op = {
        "op": "set",
        "entity_type": "containment",
        "entity_id": containment.containment_id,
        "path": "kind",
        "value": "trunking",
        "reason": "Kỹ sư muốn máng nổi ở bếp",
    }
    ((edit, err),) = call(
        world, ("routing_modify_draft", args(world, expected_version=1, operations=[op]))
    )
    assert not err, edit
    assert edit["data"]["version"] == 2 and world.editor.actors == ["agent"]
    assert world.backend.revisions.stage_state(world.pid, Stage.ROUTING).status == "in_review"
    # Ngoài phiên, tool đọc vẫn cần phiên (chỉ *_modify_draft chạy khi in_review).
    ((got, err),) = call(world, ("routing_get_draft", args(world)))
    assert err and code(got) == ErrorCode.INVALID_TRANSITION


# --- sizing: đọc + giải thích -----------------------------------------------------------------


def sizing_payload(world) -> dict:  # noqa: ANN001
    ref = {"plan_id": "plan-1", "version": 1, "payload_hash": "a" * 64}
    return {
        "schema_version": 1,
        "routing_ref": {"stage": "routing", **ref},
        "panels_ref": {"stage": "panels", **ref},
        "supply_profile_id": "LUOI-1P-TT",
        "lines": [],
        "rcd_selections": [],
        "panel_selections": [],
        "containment_sizings": [],
        "unresolved": [
            {
                "code": "VOLTAGE_DROP_UNRESOLVABLE",
                "severity": "error",
                "message": "ΔU mạch c-mix vượt giới hạn",
                "entity_type": "circuit",
                "entity_id": "c-mix",
            }
        ],
    }


class SizingRunner:
    def __init__(self, world):  # noqa: ANN001
        self.world = world

    async def run(self, context):  # noqa: ANN001, ANN201
        w = self.world
        save_revision(w.backend.revisions, w.pid, Stage.SIZING, payload=sizing_payload(w))
        return RunOutcome(text="engine sizing")


class Explainer:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def sizing_explain_entity(self, entity_type: str, entity_id: str) -> ToolResult:
        self.calls.append((entity_type, entity_id))
        return ToolResult(status="ok", data={"steps": ["Ib = 10 A"]})


def test_sizing_session_reads_explains_and_edits(world):
    save_revision(world.backend.revisions, world.pid, Stage.ROUTING)
    world.tools.orchestrator.runners[Stage.SIZING] = SizingRunner(world)
    explainer = Explainer()
    world.tools.runtime.sizing = SimpleNamespace(  # type: ignore[assignment]
        base=SimpleNamespace(state_for_revision=lambda _pid, _rev: {}),
        pinned_rows=lambda _pid, _refs: {},
        build=lambda _state, _rows: explainer,
    )
    ((before, err),) = call(world, ("sizing_get_draft", args(world)))
    assert err and code(before) == ErrorCode.INVALID_TRANSITION
    (start, e1), (draft, e2), (why, e3) = call(
        world,
        ("stage_start", args(world, stage="sizing")),
        ("sizing_get_draft", args(world, section="unresolved")),
        ("sizing_explain_entity", args(world, entity_type="line", entity_id="c-mix")),
    )
    assert not (e1 or e2 or e3), (start, draft, why)
    assert set(start["data"]["tools"]) == SIZING_TOOLS
    (item,) = draft["data"]["items"]
    assert (
        item["code"] == "VOLTAGE_DROP_UNRESOLVABLE" and draft["data"]["summary"]["unresolved"] == 1
    )
    assert explainer.calls == [("line", "c-mix")] and why["data"] == {"steps": ["Ib = 10 A"]}

    seen = []

    class CatalogEditor:
        def modify(self, _pid, stage, _plan, version, operations, actor):  # noqa: ANN001, ANN202
            seen.append((stage, version, operations[0]["path"], actor))
            report = {"valid": True, "validated_payload_hash": "a" * 64}
            return {"plan_id": "p", "version": version + 1, "validation": report, "diff": {}}

    world.tools.orchestrator.editors[Stage.SIZING] = CatalogEditor()
    op = {"op": "set", "entity_type": "line", "entity_id": "c-mix", "path": "cable.catalog_id",
          "value": "CU-4", "reason": "Kỹ sư muốn cáp lớn hơn"}  # fmt: skip
    now = version(world, Stage.SIZING)
    ((edit, err),) = call(
        world, ("sizing_modify_draft", args(world, expected_version=now, operations=[op]))
    )
    assert not err and edit["data"]["version"] == now + 1, edit
    assert seen == [(Stage.SIZING, now, "cable.catalog_id", "agent")]


def test_server_exposes_no_old_routing_builders(world):
    async def scenario(client):  # noqa: ANN001, ANN202
        return {tool.name: tool for tool in (await client.list_tools()).tools}

    from mcp_server.server import build_adapter, create_server

    listed = run_client(create_server(build_adapter(world.settings, tools=world.tools)), scenario)
    assert set(listed) == HOST_TOOLS
    for name in (
        "sizing_rerun",
        "routing_route_feeders",
        "routing_route_circuits",
        "routing_save_draft",
        "routing_list_riser_candidates",
    ):
        assert name not in listed
    for name in ("routing_get_draft", "sizing_get_draft", "sizing_explain_entity"):
        assert listed[name].annotations.read_only_hint is True
    assert listed["routing_modify_draft"].annotations.read_only_hint is False


def test_host_places_a_riser_in_session_but_not_over_an_engineer_lock(world):
    call(world, ("stage_start", args(world, stage="routing")))
    point = {"x_m": 1.0, "y_m": 5.0}
    (tried, e1), (saved, e2) = call(
        world,
        ("routing_place_riser", args(world, **point, expected_version=1)),
        ("routing_place_riser", args(world, **point, expected_version=1, dry_run=False)),
    )
    assert not (e1 or e2), (tried, saved)
    assert tried["data"]["check"]["fits"] and not tried["data"]["saved"]
    assert saved["data"]["version"] == version(world) == 2
    assert world.editor.actors == ["agent", "agent"]
    lock = {"op": "lock", "entity_type": "route", "entity_id": route_of(world, "f-t2").route_id,
            "path": "riser_id", "reason": "Kỹ sư chốt trục"}  # fmt: skip
    world.service.modify(2, [lock], "engineer")
    ((got, err),) = call(
        world, ("routing_place_riser", args(world, **point, expected_version=3, dry_run=False))
    )
    assert err and code(got) == ErrorCode.LOCK_CONFLICT
    assert version(world) == 3
