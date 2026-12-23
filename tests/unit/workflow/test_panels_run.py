"""M20 — chạy stage ``panels`` bằng engine qua Orchestrator, dịch vụ bản nháp và API (không mạng)."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.errors import install_error_handlers
from api.routes.stages import create_stage_router
from contracts.common import ErrorCode, Stage
from contracts.panels import PanelPlanPayload, PlaceMainPanelInput, PlaceMainPanelOutput
from database.errors import VersionConflict
from engines.circuits.common import PlaybookBlocked
from engines.panels.main_panel import check_main_panel
from engines.panels.plan import build_panel_plan
from tests.unit.engines.panel_context import T1, T2
from tests.unit.engines.plan_fixture import breakers, cabinet, geometry_of, house
from tests.unit.tools.test_panel_drafts import FakeRevisions
from tests.unit.workflow.test_pipeline_transitions import (  # noqa: F401
    FakeRunner,
    approve_through,
    env,
    save_revision,
    status,
)
from tools.phase2.panel_drafts import PanelDraftService
from workflow.pipeline import TOOLSETS, TransitionError
from workflow.runtime_panels import PanelsRunner

CATALOG = [*breakers(), *(cabinet(24, r, "recessed", 400) for r in ("main", "storey"))]


def make_service(ctx, revisions=None, rendered=None):
    def render(_plan, version):
        rendered.append(version)
        return []

    return PanelDraftService(
        "proj-1",
        context=ctx,
        revisions=revisions or FakeRevisions(),
        storey_geometry=geometry_of,
        render_sld=None if rendered is None else render,
    )


def place(service, x, y=0.1, storey=T1, version=None):
    check = check_main_panel(service.context, storey, x, y, "recessed", geometry_of(storey))
    return service.place_main_panel(check, version)


def current(service) -> PanelPlanPayload:
    return service.payload_of(service.latest())


def run_engine(service, request_id="panels:run:1", mode="auto"):
    built = build_panel_plan(service.context, current(service), mode, service.storey, CATALOG)
    return service.save_built(built, request_id)


def checks(service):
    return {i["data"].get("check") for i in service.latest()["validation"]["issues"]}


# --- bản nháp ----------------------------------------------------------------------------------


def test_placing_the_main_panel_saves_a_locked_main_only_draft():
    rendered = []
    service = make_service(house({T1: 3}), rendered=rendered)
    saved, moved = place(service, 4.0)
    plan = current(service)
    assert (saved.version, moved) == (1, False)
    (main,) = plan.panels
    assert main.role == "main" and main.meta.origin == "engineer"
    assert main.meta.locked_fields == ["location", "storey_id"]
    assert plan.circuits == [] and len(plan.unassigned_device_ids) == 3
    issues = service.latest()["validation"]["issues"]
    assert [i["data"]["check"] for i in issues] == ["not_run"]
    assert not saved.validation.valid  # chưa chạy thì không duyệt được
    assert rendered == []  # chưa có mạch để vẽ SLD
    row = service.latest()
    assert row["created_by"] == "engineer" and row["request_id"].startswith("modify:main-panel:")
    with pytest.raises(VersionConflict):
        place(service, 5.0, version=None)


def test_run_saves_one_rule_draft_and_draws_the_sld():
    rendered = []
    service = make_service(house({T1: 10, T2: 9}), rendered=rendered)
    place(service, 5.0)
    saved = run_engine(service)
    plan = current(service)
    assert saved.version == 2 and service.latest()["created_by"] == "system"
    assert {c.meta.origin for c in plan.circuits} == {"rule"}
    origins = {p.role: p.meta.origin for p in plan.panels}
    assert origins == {"main": "engineer", "storey": "rule"}
    assert plan.basis.tree_mode == "auto" and plan.rationale
    assert rendered == [2]
    assert "main_panel_moved" not in checks(service)


def test_moving_the_main_panel_after_a_run_marks_the_draft_stale_until_rerun():
    service = make_service(house({T1: 3}))
    place(service, 4.0)
    run_engine(service)
    circuits = current(service).circuits
    saved, moved = place(service, 6.0, version=2)
    assert moved and not saved.validation.valid
    assert "main_panel_moved" in checks(service)
    stale = next(i for i in saved.validation.issues if i.data.get("check") == "main_panel_moved")
    assert stale.code == ErrorCode.STALE_SOURCE and "cần chạy lại" in stale.message
    assert [c.circuit_id for c in current(service).circuits] == [c.circuit_id for c in circuits]
    run_engine(service, "panels:run:2")
    assert "main_panel_moved" not in checks(service)
    assert current(service).panels[0].location.position_m.x == pytest.approx(6.0)


def test_main_panel_that_does_not_fit_is_saved_with_the_shortfall():
    service = make_service(house({T1: 1}))
    place(service, 0.05)
    issue = next(
        i for i in service.latest()["validation"]["issues"] if i["code"] == "PANEL_LOCATION_INVALID"
    )
    assert issue["data"]["shortfall_m"] == pytest.approx(0.15)
    assert "thiếu 15 cm" in issue["message"]
    assert current(service).panels[0].location.position_m.x == pytest.approx(0.05)


def test_engineer_edit_does_not_freeze_neighbours_and_rerun_never_conflicts():
    service = make_service(house({T1: 6}, phases=3))
    place(service, 5.0)
    run_engine(service)
    first = current(service)
    target = next(c for c in first.circuits if c.kind != "spare")
    phase = next(p for p in ("L1", "L2", "L3") if [p] != target.phases)
    service.modify(
        2,
        [
            {
                "op": "set",
                "entity_type": "circuit",
                "entity_id": target.circuit_id,
                "path": "phases",
                "value": [phase],
                "reason": "test",
            }
        ],
        "engineer",
    )
    origins = {c.circuit_id: c.meta.origin for c in current(service).circuits}
    assert [i for i, origin in origins.items() if origin == "engineer"] == [target.circuit_id]
    run_engine(service, "panels:run:2", "single")
    kept = next(c for c in current(service).circuits if c.circuit_id == target.circuit_id)
    assert kept.phases == [phase]
    assert "LOCK_CONFLICT" not in {i["code"] for i in service.latest()["validation"]["issues"]}


# --- runner và orchestrator -----------------------------------------------------------------------


class Backend:
    """``PanelBackend`` tối thiểu: context dựng sẵn, bản nháp trong bộ nhớ."""

    def __init__(self, ctx, service):
        self.ctx, self._service = ctx, service
        self.base = SimpleNamespace(
            revisions=service.revisions, runtime_state=lambda project_id: {"project_id": project_id}
        )

    def approved_devices(self, project_id):
        return {}

    def build_context(self, state, devices):
        return self.ctx

    def service(self, state, context):
        return self._service, None, [], SimpleNamespace(catalog=CATALOG)


def run_context(**options):
    return SimpleNamespace(
        project_id="proj-1",
        run_id=uuid.uuid4().hex,
        reconcile=False,
        playbook_revision="a" * 64,
        options=options,
    )


def test_runner_needs_the_main_panel_then_builds_with_the_chosen_mode():
    service = make_service(house({T1: 3, T2: 3}))
    runner = PanelsRunner(Backend(service.context, service))
    with pytest.raises(TransitionError) as error:
        runner.preflight("proj-1")
    assert error.value.details["reason"] == "main_panel_missing"
    place(service, 5.0)
    runner.preflight("proj-1")
    auto = asyncio.run(runner.run(run_context()))
    assert [p["name"] for p in auto.data["panels"]] == ["TĐT"]
    split = asyncio.run(runner.run(run_context(panel_tree_mode="per_storey")))
    assert len(split.data["panels"]) == 2 and "Đã dựng 2 tủ" in split.text


def test_runner_reports_missing_playbook_data_and_saves_nothing():
    service = make_service(house({T1: 1}, drop=("TU_DON_SO_MACH_TOI_DA",)))
    place(service, 5.0)
    with pytest.raises(TransitionError) as error:
        asyncio.run(PanelsRunner(Backend(service.context, service)).run(run_context()))
    assert error.value.code == ErrorCode.PLAYBOOK_MISSING_DATA
    assert "TU_DON_SO_MACH_TOI_DA" in str(error.value)
    assert service.latest()["version"] == 1
    assert isinstance(error.value.__cause__, PlaybookBlocked)


class PanelsFakeRunner(FakeRunner):
    ready = False

    def preflight(self, project_id):
        if not self.ready:
            raise TransitionError("Chưa đặt tủ tổng", reason="main_panel_missing")


class FakeEditor:
    def __init__(self, revisions):
        self.revisions = revisions

    def place_main_panel(self, project_id, request, actor="engineer"):
        check = check_main_panel(
            house({T1: 1}), T1, request.x_m, request.y_m, request.mounting, geometry_of(T1)
        )
        if request.dry_run:
            return PlaceMainPanelOutput(check=check)
        row = save_revision(self.revisions, project_id, Stage.PANELS)
        return PlaceMainPanelOutput(
            check=check, saved=True, plan_id=str(row["plan_id"]), version=row["version"]
        )


def test_orchestrator_places_the_main_panel_then_allows_the_run(env):  # noqa: F811
    approve_through(env, Stage.DEVICES)
    runner = PanelsFakeRunner(env.revisions)
    env.orch.runners[Stage.PANELS] = runner
    env.orch.editors[Stage.PANELS] = FakeEditor(env.revisions)
    with pytest.raises(TransitionError) as error:
        env.orch.start_stage(env.pid, Stage.PANELS)
    assert error.value.details["reason"] == "main_panel_missing"
    with pytest.raises(TransitionError):
        asyncio.run(env.orch.run_stage(env.pid, Stage.PANELS))
    assert status(env, Stage.PANELS) == "not_started" and runner.calls == []

    request = PlaceMainPanelInput(
        storey_id=T1, x_m=4.0, y_m=0.1, mounting="recessed", expected_version=None, dry_run=True
    )
    checked = asyncio.run(env.orch.place_main_panel(env.pid, request))
    assert checked.check.fits and status(env, Stage.PANELS) == "not_started"
    saved = asyncio.run(
        env.orch.place_main_panel(env.pid, request.model_copy(update={"dry_run": False}))
    )
    assert saved.saved and status(env, Stage.PANELS) == "in_review"
    runner.ready = True
    asyncio.run(
        env.orch.run_stage(env.pid, Stage.PANELS, options={"panel_tree_mode": "per_storey"})
    )
    assert runner.calls[0].options == {"panel_tree_mode": "per_storey"}


def test_main_panel_waits_for_approved_devices(env):  # noqa: F811
    env.orch.editors[Stage.PANELS] = FakeEditor(env.revisions)
    request = PlaceMainPanelInput(
        storey_id=T1, x_m=4.0, y_m=0.1, mounting="recessed", expected_version=None, dry_run=True
    )
    with pytest.raises(TransitionError):
        asyncio.run(env.orch.place_main_panel(env.pid, request))


def test_toolset_only_reads_and_edits():
    names = TOOLSETS[Stage.PANELS]
    assert {"panel_get_draft", "panel_modify_draft"} <= names
    assert not {n for n in names if n.startswith("panel_")} - {
        "panel_get_draft",
        "panel_modify_draft",
    }


# --- API ----------------------------------------------------------------------------------------


class FakeOrchestrator:
    def __init__(self):
        self.calls = []

    def start_stage(self, project_id, stage, message, **kwargs):
        self.calls.append((stage, kwargs))
        return "run-1"

    async def place_main_panel(self, project_id, request: PlaceMainPanelInput):
        self.calls.append(("main", request))
        return PlaceMainPanelOutput(
            check=check_main_panel(
                house({T1: 1}), T1, request.x_m, request.y_m, request.mounting, geometry_of(T1)
            )
        )


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(create_stage_router())
    install_error_handlers(app)
    app.state.orchestrator = FakeOrchestrator()
    app.state.projects = SimpleNamespace(get_state=lambda project_id: {})
    return TestClient(app), app.state.orchestrator


def test_run_endpoint_carries_the_tree_mode_for_panels_only(api):
    client, orchestrator = api
    assert client.post("/projects/p/stages/panels/run", json={}).status_code == 202
    ok = client.post("/projects/p/stages/panels/run", json={"panel_tree_mode": "per_storey"})
    assert ok.status_code == 202
    modes = [kwargs["options"] for _, kwargs in orchestrator.calls]
    assert modes == [{"panel_tree_mode": "auto"}, {"panel_tree_mode": "per_storey"}]
    wrong = client.post("/projects/p/stages/devices/run", json={"panel_tree_mode": "single"})
    assert wrong.status_code == 422
    bad = client.post("/projects/p/stages/panels/run", json={"panel_tree_mode": "hai_tu"})
    assert bad.status_code == 400


def test_main_panel_endpoint(api):
    client, _ = api
    body = {"storey_id": T1, "x_m": 4.0, "y_m": 0.1, "mounting": "recessed", "dry_run": True}
    response = client.post("/projects/p/stages/panels/main-panel", json=body)
    assert response.status_code == 200, response.text
    found = response.json()
    assert found["check"]["fits"] is True and found["saved"] is False
    assert client.post("/projects/p/stages/devices/main-panel", json=body).status_code == 422
    away = client.post("/projects/p/stages/panels/main-panel", json={**body, "y_m": 1.5})
    assert away.status_code == 422 and "bấm sát mặt tường" in away.json()["error"]["message"]
