"""FastAPI application factory for a single engineering workspace."""

import hmac
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import HTTPError
from postgrest.exceptions import APIError
from storage3.exceptions import StorageException

from agent.orchestrator import Orchestrator
from agent.runtime import DevicesApplier, DevicesEditor, DevicesRunner, PlacementBackend
from agent.runtime_export import ProjectExporter
from agent.runtime_panels import PanelBackend, PanelsApplier, PanelsEditor, PanelsRunner
from agent.runtime_routing import RoutingBackend, RoutingEditor, RoutingRunner
from agent.runtime_sizing import SizingApplier, SizingBackend, SizingEditor, SizingRunner
from api.frontend import attach_frontend
from api.routes.agent import create_agent_router
from api.routes.project import create_project_router
from api.routes.proposals import create_proposal_router
from api.routes.questionnaire import create_questionnaire_router
from api.routes.review import create_review_router
from api.websocket import create_websocket_router
from config.settings import Settings
from contracts.common import Stage
from database.errors import StoreConflict
from database.event_store import EventStore
from database.project_store import ProjectStore
from database.proposal_store import ProposalStore
from database.questionnaire_store import QuestionnaireStore
from database.revision_store import RevisionStore
from database.supabase_client import get_supabase_client
from ifc_engine.reader import BuildingReader

log = logging.getLogger(__name__)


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

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.method in {"GET", "HEAD"} and (
            request.url.path == "/" or request.url.path.startswith("/demo-assets/")
        ):
            return await call_next(request)
        if settings.api_token and not hmac.compare_digest(
            request.headers.get("x-api-key", ""), settings.api_token.get_secret_value()
        ):
            return JSONResponse({"detail": "Invalid API key"}, status_code=401)
        return await call_next(request)

    @app.exception_handler(KeyError)
    async def not_found(request, error):
        return JSONResponse({"detail": "Project or resource not found"}, status_code=404)

    @app.exception_handler(StoreConflict)
    async def store_conflict(request, error):
        return JSONResponse(
            {"error": {"code": error.code, "message": str(error), "details": error.details}},
            status_code=409,
        )

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse(
            {"error": {"code": "INVALID_TOOL_CALL", "message": str(error)}, "detail": str(error)},
            status_code=422,
        )

    @app.exception_handler(APIError)
    async def database_error(request, error):
        log.error("Supabase database request failed: code=%s", error.code)
        if error.code in {"42P01", "PGRST205", "42703", "PGRST204"}:
            detail = {
                "code": "SUPABASE_SCHEMA_MISSING",
                "message": "Apply the missing project/questionnaire/placement migrations on this Supabase project.",
            }
        elif error.code == "42501":
            detail = {
                "code": "SUPABASE_PERMISSION_DENIED",
                "message": "Use a backend secret/service_role SUPABASE_KEY and verify migration grants.",
            }
        else:
            detail = {
                "code": "SUPABASE_DATABASE_ERROR",
                "message": "Database request failed; inspect backend logs and migration constraints.",
            }
        return JSONResponse({"detail": {**detail, "database_code": error.code}}, status_code=503)

    @app.exception_handler(StorageException)
    async def storage_api_error(request, error):
        log.error("Supabase storage request failed: code=%s", getattr(error, "code", "unknown"))
        return JSONResponse(
            {
                "detail": {
                    "code": "SUPABASE_STORAGE_UNAVAILABLE",
                    "message": "Verify the private ifc-files bucket exists and SUPABASE_KEY is a backend secret/service_role key.",
                }
            },
            status_code=503,
        )

    @app.exception_handler(HTTPError)
    async def network_error(request, error):
        log.error("Backend network dependency failed: %s", type(error).__name__)
        return JSONResponse(
            {
                "detail": {
                    "code": "BACKEND_NETWORK_ERROR",
                    "message": "Cannot reach a backend service; check network connectivity.",
                }
            },
            status_code=503,
        )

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
