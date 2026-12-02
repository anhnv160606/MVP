"""FastAPI application factory for a single engineering workspace."""

import hmac
import logging

from fastapi import FastAPI, Request

from agent.orchestrator import Orchestrator
from agent.runtime import DevicesApplier, DevicesEditor, DevicesRunner, PlacementBackend
from agent.runtime_artifacts import ArtifactRetrier
from agent.runtime_export import ProjectExporter
from agent.runtime_panels import PanelBackend, PanelsApplier, PanelsEditor, PanelsRunner
from agent.runtime_routing import RoutingBackend, RoutingEditor, RoutingRunner
from agent.runtime_sizing import SizingApplier, SizingBackend, SizingEditor, SizingRunner
from api.errors import error_response, install_error_handlers
from api.events import EventBus
from api.frontend import attach_frontend
from api.routes.agent import create_agent_router
from api.routes.artifacts import create_artifact_router
from api.routes.project import create_project_router
from api.routes.proposals import create_proposal_router
from api.routes.questionnaire import create_questionnaire_router
from api.routes.review import create_review_router
from api.routes.stages import create_stage_router
from api.websocket import create_websocket_router
from config.settings import Settings
from contracts.common import Stage
from database.event_store import EventStore
from database.project_store import ProjectStore
from database.proposal_store import ProposalStore
from database.questionnaire_store import QuestionnaireStore
from database.revision_store import RevisionStore
from database.supabase_client import get_supabase_client
from ifc_engine.reader import BuildingReader

log = logging.getLogger(__name__)

PUBLIC_PATHS = {"/", "/health", "/favicon.ico"}
PUBLIC_PREFIXES = ("/static/",)


def create_app(
    settings: Settings | None = None, *, backend=None, panel_service_factory=None
) -> FastAPI:
    settings = settings or Settings()
    if settings.app_env == "prod" and settings.api_token is None:
        raise ValueError("API_TOKEN is required in production")
    if backend is None:
        if not settings.supabase_server_key_configured:
            raise ValueError(
                "SUPABASE_KEY must be a backend sb_secret_ key or legacy service_role key; publishable/anon keys cannot run this backend."
            )
        client = get_supabase_client(settings)
        backend = PlacementBackend(
            settings,
            client,
            QuestionnaireStore(client),
            projects=ProjectStore(client),
            revisions=RevisionStore(client),
            events=EventStore(client),
        )
    app = FastAPI(title="Electrical device placement backend", version="0.3.0")
    app.state.settings, app.state.backend = settings, backend
    app.state.projects = backend.projects
    devices_applier = DevicesApplier(backend)
    panels = PanelBackend(backend)
    app.state.panels = panels
    routing = RoutingBackend(backend)
    app.state.routing = routing
    sizing = SizingBackend(backend)
    app.state.sizing = sizing
    app.state.orchestrator = Orchestrator(
        backend.projects,
        backend.revisions,
        events=backend.events,
        proposals=getattr(backend, "proposals", None) or ProposalStore(backend.client),
        runners={
            Stage.DEVICES: DevicesRunner(backend),
            Stage.PANELS: PanelsRunner(panels),
            Stage.ROUTING: RoutingRunner(routing),
            Stage.SIZING: SizingRunner(sizing),
        },
        # routing: duyệt chỉ ghi DB (§12.4) → không có applier; sizing: design_apply (§12.6)
        appliers={
            Stage.DEVICES: devices_applier,
            Stage.PANELS: PanelsApplier(panels),
            Stage.SIZING: SizingApplier(sizing),
        },
        editors={
            Stage.DEVICES: DevicesEditor(backend),
            Stage.PANELS: PanelsEditor(panels),
            Stage.ROUTING: RoutingEditor(routing),
            Stage.SIZING: SizingEditor(sizing),
        },
        exporter=ProjectExporter(sizing),  # export_build (§12.6)
        questionnaire_source=devices_applier.questionnaire_revision,
        playbook_source=None
        if getattr(backend, "playbook", None) is None
        else lambda project_id: backend.playbook.snapshot(project_id).playbook_revision,
    )

    install_error_handlers(app)
    bus = EventBus()
    app.state.event_bus = bus
    app.state.orchestrator.event_sink = bus.publish
    app.state.artifact_retrier = ArtifactRetrier(backend.client, backend.revisions)

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        """§16.1: ``Authorization: Bearer <API_TOKEN>`` (tùy chọn; ``X-API-Key`` giữ cho client cũ).
        Trang tĩnh và ``/health`` không cần token."""
        path = request.url.path
        if request.method in {"GET", "HEAD"} and (
            path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)
        ):
            return await call_next(request)
        if settings.api_token:
            header = request.headers.get("authorization", "")
            supplied = (
                header[7:].strip()
                if header.lower().startswith("bearer ")
                else request.headers.get("x-api-key", "")
            )
            if not hmac.compare_digest(
                supplied.encode("utf-8"), settings.api_token.get_secret_value().encode("utf-8")
            ):
                return error_response(401, "UNAUTHORIZED", "Thiếu hoặc sai API token")
        return await call_next(request)

    @app.get("/health")
    def health():
        return {"status": "ok", "scope": "device_placement"}

    def resolve_model(project_id):
        """Phòng của IFC kiến trúc (bảng hỏi gắn với model gốc) + model_revision."""
        try:
            state = backend.runtime_state(project_id)
        except KeyError:
            return None
        playbook = getattr(backend, "playbook", None)
        rules = playbook.snapshot(project_id).object_rules if playbook is not None else []
        reader = BuildingReader(state["architecture_path"], state["model_revision"], rules)
        return reader.spaces(), state["model_revision"]

    app.include_router(create_project_router())
    app.include_router(create_stage_router())
    app.include_router(create_artifact_router())
    app.include_router(create_agent_router())
    app.include_router(create_review_router())
    app.include_router(create_proposal_router())
    panel_service_factory = panel_service_factory or getattr(backend, "panel_service_factory", None)
    app.state.panel_service_factory = panel_service_factory
    if panel_service_factory is not None:
        from api.routes.panels import create_panel_router

        app.include_router(create_panel_router(panel_service_factory))
    app.include_router(create_websocket_router())
    if hasattr(backend, "questionnaires"):
        app.include_router(
            create_questionnaire_router(
                backend.questionnaires,
                resolve_model,
                getattr(backend, "playbook", None),
                on_submitted=lambda project_id, out: app.state.orchestrator.sync_questionnaire(
                    project_id, supply_profile_id=out.supply_profile_id
                ),
            )
        )
    attach_frontend(app)
    return app
