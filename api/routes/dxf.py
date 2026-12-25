"""Tạo project từ mặt bằng DXF (docs/dxf-import-plan.md §3–§4)."""

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from api.errors import error_response
from api.routes.project import load_architecture
from contracts.building_draft import DxfAnalysis, DxfConfirmation
from database.project_store import ensure_project
from dxf_engine.reading import DxfError
from tools.phase0.dxf_import import dxf_analyze, dxf_build, project_id_of, store_dxf_sources
from tools.phase0.ifc_upload import check_ifc_file

MAX_FILES = 10
MAX_DXF_BYTES = 50 * 1024 * 1024


def _read(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    if len(files) > MAX_FILES:
        raise HTTPException(413, f"Tối đa {MAX_FILES} file DXF")
    out = []
    for f in files:
        data = f.file.read(MAX_DXF_BYTES + 1)
        if len(data) > MAX_DXF_BYTES:
            raise HTTPException(413, "File DXF vượt giới hạn 50 MiB")
        out.append((Path(f.filename or "mat_bang.dxf").name, data))
    return out


def _confirmation(text: str) -> DxfConfirmation:
    try:
        return DxfConfirmation.model_validate_json(text)
    except ValidationError as error:
        raise DxfError(
            "CONFIRMATION_INVALID", f"Phần xác nhận không hợp lệ ({error.error_count()} lỗi)."
        ) from error


def create_dxf_router() -> APIRouter:
    router = APIRouter(tags=["dxf"])

    @router.post("/dxf/analyze", response_model=DxfAnalysis)
    def analyze(files: list[UploadFile] = File(...), confirmation: str = Form("{}")):
        """Nhận dạng mặt bằng; không ghi database, không lưu file."""
        try:
            return dxf_analyze(_read(files), _confirmation(confirmation))
        except DxfError as error:
            return error_response(422, error.code, error.message)

    @router.post("/projects/from-dxf", status_code=201)
    def create(
        request: Request,
        name: str = Form(...),
        request_id: UUID = Form(...),
        files: list[UploadFile] = File(...),
        confirmation: str = Form("{}"),
    ):
        """Dựng IFC4 rồi đi đúng đường upload IFC. Gửi lại cùng ``request_id`` → cùng project."""
        name = name.strip()
        if not name:
            raise ValueError("Project name cannot be empty")
        client = request.app.state.backend.client
        sources = _read(files)
        with TemporaryDirectory(prefix="mvp-dxf-") as location:
            built = Path(location) / "source.ifc"
            try:
                answer = _confirmation(confirmation)
                dxf_build(sources, answer, built, name)
            except DxfError as error:
                return error_response(422, error.code, error.message)
            rejected = check_ifc_file(built)
            if rejected is not None:
                issue = rejected.issues[0]
                return error_response(422, str(issue.code), issue.message)
            project_id = project_id_of(str(request_id))
            ensure_project(client, project_id, name)
            loaded = load_architecture(request, project_id, built, f"{name}.ifc")
            if not isinstance(loaded, JSONResponse):
                store_dxf_sources(client, project_id, sources, answer)
            return loaded

    return router
