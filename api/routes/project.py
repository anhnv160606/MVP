"""Project IFC upload, state and reviewed IFC download endpoints."""

import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from contracts.project import IfcUploadInput
from database.project_store import create_project, mark_ifc_loaded
from database.readiness import check_backend
from tools.phase0.ifc_upload import check_ifc_file, ifc_upload_architecture

log = logging.getLogger(__name__)


def _rejected(result) -> JSONResponse:
    """IFC bị từ chối → 422 với mã §8.5 (``IFC_SCHEMA_UNSUPPORTED``/``IFC_VALIDATION_FAILED``)."""
    issue = result.issues[0]
    return JSONResponse(
        {"error": {"code": issue.code, "message": issue.message, "details": issue.data}},
        status_code=422,
    )


def load_architecture(request: Request, project_id: str, source: Path, original_name: str):
    """``ifc_upload_architecture`` cho project đã có → trạng thái project kèm kết quả upload."""
    backend = request.app.state.backend
    playbook = getattr(backend, "playbook", None)
    rules = playbook.snapshot(project_id).object_rules if playbook is not None else []
    result = ifc_upload_architecture(
        IfcUploadInput(project_id=project_id, local_path=str(source), original_name=original_name),
        client=backend.client,
        projects=backend.projects,
        object_rules=rules,
    )
    if result.status == "error":
        return _rejected(result)
    mark_ifc_loaded(backend.client, project_id)
    view = request.app.state.orchestrator.state_view(project_id)
    return {**view, "upload": result.model_dump(mode="json")["data"]}


def create_project_router() -> APIRouter:
    router = APIRouter(tags=["projects"])

    @router.post("/projects", status_code=201)
    def upload(request: Request, name: str = Form(...), file: UploadFile = File(...)):
        """Tạo project + ``ifc_upload_architecture`` (§9.2). Kiểm tra IFC4 trước khi tạo project."""
        backend = request.app.state.backend
        if not name.strip():
            raise ValueError("Project name cannot be empty")
        with TemporaryDirectory(prefix="mvp-upload-") as location:
            source = Path(location) / "source.ifc"
            with source.open("wb") as output:
                total = 0
                while chunk := file.file.read(1024 * 1024):
                    total += len(chunk)
                    if total > 250 * 1024 * 1024:
                        raise HTTPException(413, "IFC exceeds 250 MiB upload limit")
                    output.write(chunk)
            rejected = check_ifc_file(source)
            if rejected is not None:
                return _rejected(rejected)
            project = create_project(backend.client, name)
            return load_architecture(
                request, project["id"], source, file.filename or "architecture.ifc"
            )

    @router.get("/projects")
    def list_projects(request: Request):
        return {"items": request.app.state.projects.list_projects()}

    @router.get("/readiness")
    def readiness(request: Request):
        """Kiểm tra chỉ đọc: bảng runtime và bucket Supabase (§16.1)."""
        return check_backend(request.app.state.settings, client=request.app.state.backend.client)

    @router.get("/projects/{project_id}")
    def get_state(project_id: str, request: Request):
        return request.app.state.orchestrator.state_view(project_id)

    @router.post("/projects/{project_id}/export")
    async def export(project_id: str, request: Request):
        """``export`` (§16.1): ``export_build`` sau khi duyệt sizing; trả state + ``ExportManifest``."""
        return await request.app.state.orchestrator.export(project_id)

    @router.get("/projects/{project_id}/ifc")
    def download(project_id: str, request: Request):
        state = request.app.state.backend.runtime_state(project_id)
        return FileResponse(
            state["ifc_path"], media_type="application/x-step", filename=f"{project_id}.ifc"
        )

    return router
