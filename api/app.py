"""FastAPI application factory for a single engineering workspace."""

import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request

from agent_core.providers.base import ChatProvider
from api.agent import build_agent
from api.errors import error_response, install_error_handlers
from api.events import EventBus
from api.frontend import attach_frontend
from api.host_guard import HostOriginGuard
from api.routes.approval import create_approval_router
from api.routes.artifacts import create_artifact_router
from api.routes.changes import create_change_router
from api.routes.chat import create_chat_router
from api.routes.dev import create_dev_router
from api.routes.dxf import create_dxf_router
from api.routes.project import create_project_router
from api.routes.proposals import create_proposal_router
from api.routes.questionnaire import create_questionnaire_router
from api.routes.stages import create_stage_router
from api.websocket import create_websocket_router
from config.settings import Settings
from database.event_store import EventStore
from database.project_store import ProjectStore
from database.questionnaire_store import QuestionnaireStore
from database.revision_store import RevisionStore
from database.supabase_client import get_supabase_client
from ifc_engine.inventory import read_inventory
from ifc_engine.reader import BuildingReader
from workflow.assembly import build_runtime
from workflow.runtime import PlacementBackend
from workflow.runtime_artifacts import ArtifactRetrier

log = logging.getLogger(__name__)

PUBLIC_PATHS = {"/", "/health", "/favicon.ico"}
PUBLIC_PREFIXES = ("/static/",)


def create_app(
    settings: Settings | None = None, *, backend=None, agent_provider: ChatProvider | None = None
) -> FastAPI:
    """``agent_provider``: LLM giả của test; mặc định đọc khóa trong settings."""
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

    @asynccontextmanager
    async def lifespan(running: FastAPI) -> AsyncIterator[None]:
        yield
        if running.state.agent is not None:  # lượt đang chạy thành "bị ngắt", tiếp tục được sau
            await running.state.agent.close()

    app = FastAPI(title="Electrical device placement backend", version="0.3.0", lifespan=lifespan)
    app.state.settings, app.state.backend = settings, backend
    app.state.projects = backend.projects
    runtime = build_runtime(backend)
    app.state.runtime = runtime
    app.state.panels = runtime.panels
    app.state.routing = runtime.routing
    app.state.sizing = runtime.sizing
    app.state.orchestrator = runtime.orchestrator

    install_error_handlers(app)
    bus = EventBus()
    app.state.event_bus = bus
    app.state.orchestrator.event_sink = bus.publish
    app.state.agent = build_agent(settings, backend, runtime, bus, agent_provider)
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
        # Chỉ cần quy tắc nhận diện: đọc một bảng thay vì cả snapshot (38 bảng). Route nào cần
        # ghim playbook tự gọi ``snapshot()``.
        rules = playbook.object_rules() if playbook is not None else []
        reader = BuildingReader(state["architecture_path"], state["model_revision"], rules)
        return reader.spaces(), state["model_revision"]

    inventories: dict[str, object] = {}  # model_revision → ModelInventory (cache tái tạo được)

    def resolve_inventory(project_id):
        """Kiểm kê phần tử IFC kiến trúc để điền sẵn phiếu khảo sát (§9.4), cache theo revision."""
        try:
            state = backend.runtime_state(project_id)
        except KeyError:
            return None
        revision = state["model_revision"]
        if revision not in inventories:
            reader = BuildingReader(state["architecture_path"], revision, [])
            inventories[revision] = read_inventory(reader, reader.spaces())
            while len(inventories) > 8:
                inventories.pop(next(iter(inventories)))
        return inventories[revision]

    @app.get("/projects/{project_id}/rooms", tags=["demo"])
    def rooms(project_id: str):
        """Chỉ đọc, phục vụ hiển thị: tên phòng + tầng của IFC kiến trúc theo ``space_id``."""
        try:
            state = backend.runtime_state(project_id)
        except KeyError as exc:
            raise HTTPException(404, f"Unknown project_id: {project_id}") from exc
        reader = BuildingReader(state["architecture_path"], state["model_revision"], [])
        storeys = {s.storey_id: s.name for s in reader.storeys()}
        return [
            {
                "space_id": space.space_id,
                "name": space.name,
                "long_name": space.long_name,
                "storey_name": storeys.get(space.storey_id),
            }
            for space in reader.spaces()
        ]

    app.include_router(create_project_router())
    app.include_router(create_dxf_router())
    app.include_router(create_stage_router())
    app.include_router(create_change_router())
    app.include_router(create_approval_router())
    app.include_router(create_artifact_router())
    app.include_router(create_proposal_router())
    app.include_router(create_chat_router())
    app.include_router(create_dev_router())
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
                resolve_inventory=resolve_inventory,
            )
        )
    attach_frontend(app)
    # Đăng ký cuối → middleware ngoài cùng: Host/Origin lạ bị chặn trước cả xác thực (§6 MCP).
    app.add_middleware(HostOriginGuard, allowed_hosts=settings.allowed_hosts)
    return app
