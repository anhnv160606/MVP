"""M22 — stage ``routing`` chạy bằng engine: ``engines/routing/run.py``,
``RoutingDraftService.routing_run()`` (``tools/phase3/routing_drafts.py``) và ``RoutingRunner``
(``workflow/runtime_routing.py``). Không mạng, không IFC: đồ thị dựng từ mô hình 2 tầng giả lập của
``test_routing_graph``; tham số chỉ là giá trị test.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.errors import install_error_handlers
from api.routes.stages import create_stage_router
from contracts.common import Dimensions, ErrorCode, SourceRefs, Stage
from contracts.panels import Circuit, Feeder, Panel, PanelLocation
from contracts.placement import Orientation
from contracts.routing import PlaceRiserInput, PlaceRiserOutput, RiserCandidate, RiserCheck
from database.errors import VersionConflict
from engines.circuits.common import PlaybookBlocked
from engines.routing.graph import build_routing_graph
from engines.routing.run import assign_risers, locked_orders, routable_circuits
from tests.unit.engines.test_route_circuits import all_params
from tests.unit.engines.test_routing_graph import META, RULES, T1, T2, D, model, p
from tests.unit.tools.test_panel_drafts import FakeRevisions
from tests.unit.workflow.test_pipeline_transitions import approve_through, env  # noqa: F401
from tools.phase1.placement_drafts import LockConflict
from tools.phase3 import routing_drafts as drafts
from tools.phase3.routing_drafts import RoutingDraftService
from tools.phase3.routing_tools import RoutingTools
from workflow.pipeline import TransitionError
from workflow.runtime_routing import RoutingRunner

PARAMS = all_params()
SNAPSHOT = SimpleNamespace(parameters={x.code: x for x in PARAMS}, routing_rules=RULES)


def riser(riser_id: str, x: float, y: float, score: float) -> RiserCandidate:
    return RiserCandidate(
        riser_id=riser_id,
        kind="wall_chase",
        space_id=None,
        host_id=None,
        axis_point_m=p(x, y),
        storey_ids=[T1, T2],
        capacity_hint=None,
        score=score,
        score_breakdown={},
    )


BEST, OTHER = riser("riser-best", 3.5, 5.5, 1.0), riser("riser-other", 0.5, 5.5, 9.0)
BASE = model(risers=[])
MAIN = BASE.panels[0]
UPPER = Panel(
    panel_id="panel-t2",
    name="TĐ-T2",
    role="storey",
    storey_id=T2,
    served_storey_ids=[T2],
    phases=["L1"],
    envelope_m=Dimensions(width_m=0.4, height_m=0.5, depth_m=0.1),
    location=PanelLocation(
        space_id=D,
        host_id="WD" + "w" * 20,
        position_m=p(2.0, 2.0, 4.5),
        orientation=Orientation(),
        mounting="surface",
    ),
    meta=META,
)


def feeder(feeder_id: str, up: str | None, down: str) -> Feeder:
    return Feeder(
        feeder_id=feeder_id,
        name=feeder_id,
        upstream_panel_id=up,
        downstream_panel_id=down,
        phases=["L1"],
        p_installed_w=1000.0,
        simultaneity_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        meta=META,
    )


def circuit(circuit_id: str, device_ids: list[str], kind: str = "socket") -> Circuit:
    return Circuit(
        circuit_id=circuit_id,
        panel_id=MAIN.panel_id,
        name=circuit_id,
        number=1,
        kind=kind,  # type: ignore[arg-type]
        circuit_group=kind,
        device_ids=device_ids,
        phases=["L1"],
        p_installed_w=None,
        demand_factor=None,
        p_demand_w=None,
        power_factor=None,
        ib_a=None,
        rcd_group_id=None,
        dedicated=False,
        meta=META,
    )


FEEDERS = [feeder("f-supply", None, MAIN.panel_id), feeder("f-t2", MAIN.panel_id, UPPER.panel_id)]
CIRCUITS = [
    circuit("c-mix", ["dev-light", "dev-outlet"]),
    circuit("c-spare", [], "spare"),
]


class ModelTools(RoutingTools):
    """``RoutingTools`` với mô hình giả lập thay cho ``BuildingReader``."""

    def __init__(self, panels, feeders, candidates, two_storeys=True):
        super().__init__(
            None,  # type: ignore[arg-type]
            SNAPSHOT,  # type: ignore[arg-type]
            devices=BASE.devices,
            panels=panels,
            feeders=feeders,
            circuits=CIRCUITS,
        )
        storeys = BASE.storeys if two_storeys else [s for s in BASE.storeys if s.storey_id == T1]
        self.model = replace(BASE, panels=list(panels), storeys=storeys)
        self.candidates = list(candidates)

    def graph(self, risers=()):
        return build_routing_graph(
            replace(self.model, risers=list(risers)), PARAMS, RULES, self.cache
        )

    def base_model(self):
        return self.model

    def _candidates(self, max_candidates):
        return list(self.candidates), []


def service(panels=(MAIN, UPPER), feeders=FEEDERS, candidates=(OTHER, BEST), revisions=None):
    # thứ tự ứng viên do list_riser_candidates xếp; ở đây cố ý đặt riser-other lên đầu
    tools = ModelTools(list(panels), list(feeders), candidates)
    refs = SourceRefs(
        project_id="proj-1",
        architecture_file_id="file-1",
        model_revision="m" * 64,
        playbook_revision="a" * 64,
    )
    return RoutingDraftService(
        "proj-1", tools=tools, revisions=revisions or FakeRevisions(), source_refs=refs
    )


def latest(svc):
    return svc.payload_of(svc.latest())


def codes(svc) -> list[tuple[str, str | None]]:
    return [(i["code"], i.get("entity_id")) for i in svc.latest()["validation"]["issues"]]


# --- hàm thuần engines/routing/run.py -------------------------------------------------------


def test_only_cross_storey_feeders_take_the_first_candidate():
    same = feeder("f-same", MAIN.panel_id, MAIN.panel_id)
    groups = assign_risers([*FEEDERS, same], [MAIN, UPPER], [BEST, OTHER])
    assert {k: [f.feeder_id for f in v] for k, v in groups.items()} == {
        None: ["f-same", "f-supply"],
        "riser-best": ["f-t2"],
    }
    assert assign_risers(FEEDERS, [MAIN, UPPER], []) == {None: FEEDERS}  # không có ứng viên


def test_spare_and_empty_circuits_are_not_routed():
    assert [c.circuit_id for c in routable_circuits(CIRCUITS)] == ["c-mix"]


# --- routing_run ------------------------------------------------------------------------------


def test_run_picks_the_first_candidate_and_saves_one_rule_draft():
    svc = service()
    result = svc.routing_run()
    plan = latest(svc)
    assert result.data.saved and result.data.version == 1
    assert svc.latest()["created_by"] == "system"
    assert [r.riser_id for r in plan.risers] == ["riser-other"]  # ứng viên đứng đầu
    owners = {(r.owner_type, r.owner_id): r for r in plan.routes}
    assert set(owners) == {("feeder", "f-t2"), ("circuit", "c-mix")}
    assert owners[("feeder", "f-t2")].riser_id == "riser-other"
    assert {r.meta.origin for r in plan.routes} == {"rule"}
    assert {c.meta.origin for c in plan.containments} == {"rule"}
    # feeder từ điểm đấu nối nguồn: NO_ROUTE cảnh báo, không bịa tuyến; mạch dự phòng không đi
    assert (ErrorCode.NO_ROUTE.value, "f-supply") in codes(svc)
    assert result.data.validation.valid


def test_second_run_is_idempotent():
    svc = service()
    first = svc.routing_run()
    again = svc.routing_run()
    assert not again.data.saved and again.data.version == first.data.version == 1
    assert len(svc.revisions.rows) == 1


def test_rerun_replaces_an_outdated_validation_report():
    """Draft lưu lúc bộ kiểm tra còn báo nhầm: tuyến không đổi nhưng chạy lại phải lưu báo cáo mới,
    nếu không kỹ sư không bao giờ duyệt được."""
    svc = service()
    svc.routing_run()
    row = svc.latest()
    row["validation"]["valid"] = False
    assert not svc.latest()["validation"]["valid"]
    again = svc.routing_run()
    assert again.data.saved and again.data.version == 2 and again.data.validation.valid
    assert svc.latest()["payload"] == row["payload"]
    assert not svc.routing_run().data.saved  # đã đúng thì lại idempotent


def test_engineer_locks_survive_a_rerun():
    svc = service()
    svc.routing_run()
    route = next(r for r in latest(svc).routes if r.owner_id == "c-mix")
    reversed_stops = list(reversed(route.stops))
    feeder_route = next(r for r in latest(svc).routes if r.owner_id == "f-t2")
    run_id = next(
        c.containment_id for c in latest(svc).containments if route.route_id in c.route_ids
    )
    svc.modify(
        1,
        [
            {
                "op": "set",
                "entity_type": "route",
                "entity_id": "c-mix",
                "path": "stops",
                "value": reversed_stops,
                "reason": "kỹ sư đổi thứ tự",
            },
            {
                "op": "set",
                "entity_type": "route",
                "entity_id": feeder_route.route_id,
                "path": "riser_id",
                "value": "riser-best",
                "reason": "kỹ sư đổi trục",
            },
        ],
        "engineer",
    )
    svc.modify(
        2,
        [
            {
                "op": "set",
                "entity_type": "containment",
                "entity_id": run_id,
                "path": "kind",
                "value": "trunking",
                "reason": "kỹ sư đổi loại",
            }
        ],
        "engineer",
    )
    result = svc.routing_run()
    plan = latest(svc)
    owners = {r.owner_id: r for r in plan.routes}
    assert owners["c-mix"].stops == reversed_stops
    assert owners["c-mix"].meta.origin == "engineer"
    assert "stops" in owners["c-mix"].meta.locked_fields
    assert owners["f-t2"].riser_id == "riser-best"
    assert [r.riser_id for r in plan.risers] == ["riser-best"]
    kinds = {c.containment_id: c for c in plan.containments}
    assert kinds[run_id].kind == "trunking" and "kind" in kinds[run_id].meta.locked_fields
    assert result.data.validation.valid
    assert not any(i.code == ErrorCode.LOCK_CONFLICT.value for i in result.data.validation.issues)


def test_cross_storey_feeder_without_candidate_gets_no_route():
    svc = service(candidates=())
    result = svc.routing_run()
    plan = latest(svc)
    assert plan.risers == [] and {r.owner_id for r in plan.routes} == {"c-mix"}
    issues = {(i.code, i.entity_id, i.severity) for i in result.data.validation.issues}
    assert (ErrorCode.NO_ROUTE.value, "f-t2", "error") in issues
    assert not result.data.validation.valid  # chặn duyệt


def test_single_storey_house_needs_no_riser():
    svc = service(panels=(MAIN,), feeders=FEEDERS[:1], candidates=())
    result = svc.routing_run()
    assert latest(svc).risers == []
    assert not any(i.entity_type == "riser" for i in result.data.validation.issues)


def test_missing_parameter_blocks():
    svc = service()
    svc.tools.snapshot = SimpleNamespace(
        parameters={x.code: x for x in PARAMS if x.code != "DU_PHONG_DAU_TU_M"},
        routing_rules=RULES,
    )
    with pytest.raises(PlaybookBlocked):
        svc.routing_run()
    assert svc.revisions.rows == []


def test_locked_stops_that_no_longer_match_are_reordered():
    svc = service()
    svc.routing_run()
    route = next(r for r in latest(svc).routes if r.owner_id == "c-mix")
    stale = route.model_copy(
        update={
            "stops": ["dev-light"],
            "meta": route.meta.model_copy(update={"locked_fields": ["stops"]}),
        }
    )
    assert locked_orders(CIRCUITS, [stale]) == {}
    kept = route.model_copy(
        update={"meta": route.meta.model_copy(update={"locked_fields": ["stops"]})}
    )
    assert locked_orders(CIRCUITS, [kept]) == {"c-mix": (route.stops, [])}


# --- RoutingRunner ----------------------------------------------------------------------------


class FakeBackend:
    def __init__(self, svc):
        self.svc = svc
        self.base = SimpleNamespace(
            runtime_state=lambda pid: {"project_id": pid}, revisions=svc.revisions
        )

    def current_rows(self, project_id):
        return {}

    def build(self, state, rows):
        assert state["playbook_revision"] == "b" * 64
        return self.svc.tools, self.svc


def test_runner_saves_a_draft_and_maps_playbook_gaps():
    svc = service()
    runner = RoutingRunner(FakeBackend(svc))  # type: ignore[arg-type]
    context = SimpleNamespace(project_id="proj-1", playbook_revision="b" * 64)
    outcome = asyncio.run(runner.run(context))
    assert outcome.data["version"] == 1 and outcome.data["riser_ids"] == ["riser-other"]
    assert "Engine đi tuyến" in outcome.text
    svc.tools.snapshot = SimpleNamespace(parameters={}, routing_rules=RULES)
    with pytest.raises(TransitionError) as error:
        asyncio.run(runner.run(context))
    assert error.value.code == ErrorCode.PLAYBOOK_MISSING_DATA


def test_candidates_are_saved_and_engine_riser_warns_until_engineer_locks():
    """M23: engine gợi ý mọi ứng viên trục (lưu trong draft); trục engine tự chọn chỉ là tạm —
    cảnh báo RISER_UNCONFIRMED tới khi kỹ sư chọn và khóa; chạy lại giữ trục đã khóa."""
    svc = service()
    svc.routing_run()
    plan = latest(svc)
    assert plan.riser_candidates[0].riser_id == "riser-other"
    assert {c.riser_id for c in plan.riser_candidates} >= {"riser-other", "riser-best"}
    assert (ErrorCode.RISER_UNCONFIRMED.value, "riser-other") in codes(svc)
    feeder_route = next(r for r in plan.routes if r.owner_id == "f-t2")
    svc.modify(
        1,
        [
            {
                "op": "set",
                "entity_type": "route",
                "entity_id": feeder_route.route_id,
                "path": "riser_id",
                "value": "riser-other",
                "reason": "kỹ sư chọn và khóa trục",
            }
        ],
        "engineer",
    )
    locked = latest(svc)
    assert locked.riser_candidates == plan.riser_candidates
    assert not any(code == ErrorCode.RISER_UNCONFIRMED.value for code, _ in codes(svc))
    svc.routing_run()
    again = latest(svc)
    feeder = next(r for r in again.routes if r.owner_id == "f-t2")
    assert feeder.riser_id == "riser-other" and "riser_id" in feeder.meta.locked_fields
    assert not any(code == ErrorCode.RISER_UNCONFIRMED.value for code, _ in codes(svc))


# --- M24: kỹ sư tự đặt trục đứng -----------------------------------------------------------------


def place(svc, x: float, y: float, dry_run=False, version=None):
    return svc.place_riser(
        PlaceRiserInput(
            x_m=x,
            y_m=y,
            expected_version=version or int(svc.latest()["version"]),
            dry_run=dry_run,
        )
    )


def test_place_riser_checks_then_saves_locked_and_survives_rerun():
    svc = service()
    svc.routing_run()
    before = latest(svc)
    tried = place(svc, 1.0, 5.0, dry_run=True)
    old = next(r for r in before.routes if r.owner_id == "f-t2")
    assert tried.check.fits and not tried.saved
    assert tried.check.current_feeder_length_m == old.length_total_m
    assert svc.latest()["version"] == 1  # thử không ghi gì

    saved = place(svc, 1.0, 5.0)
    assert saved.saved and saved.version == 2
    plan = latest(svc)
    [placed] = plan.risers
    assert placed.kind == "engineer"
    route = next(r for r in plan.routes if r.owner_id == "f-t2")
    assert route.riser_id == placed.riser_id and route.meta.origin == "engineer"
    assert route.meta.locked_fields == ["riser_id"]
    assert route.length_total_m == tried.check.feeder_length_m
    assert svc.latest()["validation"]["valid"] and svc.latest()["created_by"] == "engineer"
    assert {r.owner_id: r for r in plan.routes}["c-mix"] == (
        {r.owner_id: r for r in before.routes}["c-mix"]
    )
    assert plan.riser_candidates == before.riser_candidates

    svc.routing_run()
    again = latest(svc)
    assert [r.riser_id for r in again.risers] == [placed.riser_id]
    assert ErrorCode.RISER_UNCONFIRMED.value not in [c for c, _ in codes(svc)]


def test_agent_places_riser_until_the_engineer_locks_it():
    """M25: trục AI đặt sống qua lượt chạy lại, vẫn chờ kỹ sư xác nhận; kỹ sư khóa rồi thì AI bị từ chối."""
    svc = service()
    svc.routing_run()
    request = PlaceRiserInput(x_m=1.0, y_m=5.0, expected_version=1)
    svc.place_riser(request, "agent")
    route = next(r for r in latest(svc).routes if r.owner_id == "f-t2")
    placed = route.riser_id
    assert route.meta.origin == "agent" and svc.latest()["created_by"] == "agent"
    assert route.meta.locked_fields == route.meta.agent_locked_fields == ["riser_id"]
    assert (ErrorCode.RISER_UNCONFIRMED.value, placed) in codes(svc)
    svc.routing_run()
    route = next(r for r in latest(svc).routes if r.owner_id == "f-t2")
    assert route.riser_id == placed and route.meta.agent_locked_fields == ["riser_id"]

    version = int(svc.latest()["version"])
    confirm = {"op": "set", "entity_type": "route", "entity_id": route.route_id,
               "path": "riser_id", "value": placed, "reason": "Kỹ sư chọn trục này"}  # fmt: skip
    svc.modify(version, [confirm], "engineer")
    route = next(r for r in latest(svc).routes if r.owner_id == "f-t2")
    assert route.meta.locked_fields == ["riser_id"] and not route.meta.agent_locked_fields
    with pytest.raises(LockConflict):
        svc.place_riser(request.model_copy(update={"expected_version": version + 1}), "agent")
    assert svc.latest()["version"] == version + 1


def test_place_riser_works_when_engine_found_no_candidate():
    svc = service(candidates=())
    svc.routing_run()
    assert not svc.latest()["validation"]["valid"]  # f-t2 không có tuyến
    result = place(svc, 1.0, 5.0)
    assert result.saved and result.check.current_feeder_length_m is None
    assert svc.latest()["validation"]["valid"]
    assert any(r.owner_id == "f-t2" and r.riser_id for r in latest(svc).routes)


def test_place_riser_refuses_bad_point_and_stale_version():
    svc = service()
    svc.routing_run()
    assert place(svc, 100.0, 100.0, dry_run=True).check.problem.reason == "no_floor"
    with pytest.raises(ValueError, match="Không đặt được trục"):
        place(svc, 100.0, 100.0)
    with pytest.raises(VersionConflict):
        place(svc, 1.0, 5.0, version=9)
    assert svc.latest()["version"] == 1


def test_placed_riser_is_kept_when_a_rerun_cannot_route_through_it(monkeypatch):
    svc = service()
    svc.routing_run()
    place(svc, 1.0, 5.0)
    [placed] = latest(svc).risers
    real = drafts.route_feeders

    def fail(graph, riser, feeders, params):  # noqa: ANN001, ANN202
        return ([], [], []) if riser is not None else real(graph, riser, feeders, params)

    monkeypatch.setattr(drafts, "route_feeders", fail)
    svc.routing_run()
    assert [r.riser_id for r in latest(svc).risers] == [placed.riser_id]
    assert not svc.latest()["validation"]["valid"]
    monkeypatch.undo()
    svc.routing_run()  # đi lại được: vẫn dùng trục kỹ sư, vẫn khóa
    route = next(r for r in latest(svc).routes if r.owner_id == "f-t2")
    assert route.riser_id == placed.riser_id and "riser_id" in route.meta.locked_fields


def test_choosing_a_candidate_replaces_the_placed_riser():
    svc = service()
    svc.routing_run()
    place(svc, 1.0, 5.0)
    route = next(r for r in latest(svc).routes if r.owner_id == "f-t2")
    op = {
        "op": "set",
        "entity_type": "route",
        "entity_id": route.route_id,
        "path": "riser_id",
        "value": "riser-best",
        "reason": "đổi",
    }
    svc.modify(2, [op], "engineer")
    assert [r.riser_id for r in latest(svc).risers] == ["riser-best"]


class RiserEditor:
    def __init__(self, svc):
        self.svc = svc

    def place_riser(self, project_id, request, actor="engineer"):  # noqa: ANN001, ANN201
        return self.svc.place_riser(request, actor)


def test_orchestrator_places_riser_on_any_routing_draft_but_not_while_running(env):  # noqa: F811
    approve_through(env, Stage.PANELS)
    svc = service(revisions=env.revisions)
    svc.project_id = env.pid
    env.orch.editors[Stage.ROUTING] = RiserEditor(svc)
    request = PlaceRiserInput(x_m=1.0, y_m=5.0, expected_version=1)
    with pytest.raises(KeyError):
        asyncio.run(env.orch.place_riser(env.pid, request))
    svc.routing_run()
    env.revisions.set_stage_status(env.pid, Stage.ROUTING, "running", expected="not_started")
    with pytest.raises(TransitionError):
        asyncio.run(env.orch.place_riser(env.pid, request))
    env.revisions.set_stage_status(env.pid, Stage.ROUTING, "in_review", expected="running")
    result = asyncio.run(env.orch.place_riser(env.pid, request))
    assert result.saved and svc.latest()["version"] == 2
    placed = latest(svc).risers[0].riser_id
    asyncio.run(env.orch.restore_draft(env.pid, Stage.ROUTING, 2, "undo"))
    assert [r.kind for r in latest(svc).risers] == ["wall_chase"]
    asyncio.run(env.orch.restore_draft(env.pid, Stage.ROUTING, 3, "redo"))
    assert latest(svc).risers[0].riser_id == placed


def test_riser_endpoint_is_for_routing_only():
    class FakeOrchestrator:
        async def place_riser(self, project_id, request):  # noqa: ANN001, ANN202
            return PlaceRiserOutput(check=RiserCheck(fits=True), saved=not request.dry_run)

    app = FastAPI()
    app.include_router(create_stage_router())
    install_error_handlers(app)
    app.state.orchestrator = FakeOrchestrator()
    app.state.projects = SimpleNamespace(get_state=lambda project_id: {})
    client = TestClient(app)
    body = {"x_m": 1.0, "y_m": 5.0, "expected_version": 1, "dry_run": True}
    ok = client.post("/projects/p/stages/routing/riser", json=body)
    assert ok.status_code == 200 and ok.json()["saved"] is False
    assert client.post("/projects/p/stages/panels/riser", json=body).status_code == 422
