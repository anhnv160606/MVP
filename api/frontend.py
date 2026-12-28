"""Frontend tối giản (§16.2) phục vụ tĩnh từ ``api/static/`` + endpoint hiển thị chỉ đọc."""

import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from database.readiness import check_backend
from ifc_engine.reader import IfcReader
from workflow.floor_plan_cache import load_floor_plan

log = logging.getLogger(__name__)

WEB_ROOT = Path(__file__).resolve().parent / "static"


class RevalidatedStaticFiles(StaticFiles):
    """Tĩnh với ``Cache-Control: no-cache``: trình duyệt luôn hỏi lại (ETag → 304 nếu không đổi), nên
    sửa JS/CSS có hiệu lực ngay khi tải lại trang thay vì dùng bản cache cũ theo heuristic."""

    def file_response(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def page(name: str) -> FileResponse:
    """Trang HTML cũng ``no-cache`` như ``/static``: HTML cũ trong cache đi cùng JS mới làm thiếu phần
    tử DOM mà JS cần → lỗi khởi động, danh sách project trống."""
    return FileResponse(WEB_ROOT / name, headers={"Cache-Control": "no-cache"})


def warm_geometry(backend: Any, state: dict[str, Any]) -> None:
    """Chỉ là tăng tốc: lỗi thì ghi log, stage tự đọc IFC khi cần."""
    architecture, playbook = (getattr(backend, name, None) for name in ("architecture", "playbook"))
    if architecture is None or playbook is None:
        return
    try:
        snapshot = playbook.snapshot(state["project_id"])
        architecture.warm({**state, "playbook_revision": snapshot.playbook_revision}, snapshot)
    except Exception:  # noqa: BLE001
        log.warning("geometry warm-up failed", exc_info=True)


def attach_frontend(app: FastAPI, *, preview_only: bool = False):
    """Assets are public; project data and diagnostics retain API authentication."""
    app.mount("/static", RevalidatedStaticFiles(directory=WEB_ROOT), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return page("index.html")

    router = APIRouter(tags=["demo"])

    @router.get("/demo/status")
    def status(request: Request, check_dependencies: bool = False):
        if preview_only:
            return {
                "backend_available": False,
                "message": "Đang xem giao diện độc lập. Chạy lệnh serve để sử dụng backend thật.",
            }
        settings = request.app.state.settings
        result = {
            "backend_available": True,
            "llm_configured": bool(settings.llm_model),
            "provider": settings.llm_provider,
        }
        if check_dependencies:
            result["dependencies"] = check_backend(
                settings, client=request.app.state.backend.client
            )
        return result

    if not preview_only:

        @router.get("/projects/{project_id}/spaces/{space_id}/geometry")
        def room_geometry(project_id: str, space_id: str, request: Request):
            state = request.app.state.backend.runtime_state(project_id)
            reader = IfcReader(Path(state["ifc_path"]))
            return reader.get_space_geometry(space_id)

        @router.get("/projects/{project_id}/architecture-ifc")
        def architecture_ifc(project_id: str, request: Request) -> FileResponse:
            """IFC kiến trúc gốc cho trình xem 3D. Khác ``/ifc``: không có layer thiết bị đã duyệt, vì
            thiết bị được vẽ từ bản nháp."""
            state = request.app.state.backend.runtime_state(project_id)
            return FileResponse(state["architecture_path"], media_type="application/x-step")

        @router.get("/projects/{project_id}/device-shapes")
        def device_shapes(project_id: str, request: Request) -> dict[str, Any]:
            """Lưới, hướng và độ dời của thiết bị trong draft, cùng nguồn với file IFC (§6.5)."""
            request.app.state.projects.get_state(project_id)
            return request.app.state.orchestrator.device_shapes(project_id)

        @router.get("/projects/{project_id}/floor-plan")
        def floor_plan(
            project_id: str, request: Request, background: BackgroundTasks
        ) -> dict[str, Any]:
            """Mặt bằng 2D theo tầng của IFC kiến trúc (chỉ đọc): kiến trúc + thiết bị điện có sẵn."""
            state = request.app.state.backend.runtime_state(project_id)
            plan, _ = load_floor_plan(state["architecture_path"], state["model_revision"])
            # M34: mở bản vẽ là lúc đọc trước hình học cho panels/routing (IFC lớn mất hai phút).
            background.add_task(warm_geometry, request.app.state.backend, state)
            return {**plan, "model_revision": state["model_revision"]}

        @router.get("/projects/{project_id}/floor-plan/properties/{global_id}")
        def floor_plan_properties(project_id: str, global_id: str, request: Request):
            """Property set đầy đủ của một phần tử IFC (frontend tải khi bấm)."""
            state = request.app.state.backend.runtime_state(project_id)
            _, props = load_floor_plan(state["architecture_path"], state["model_revision"])
            if global_id not in props:
                raise KeyError(global_id)
            return props[global_id]

    app.include_router(router)


def create_preview_app() -> FastAPI:
    """Preview UI without Supabase credentials or any write endpoints."""
    app = FastAPI(title="Electrical design UI preview")
    attach_frontend(app, preview_only=True)
    return app
