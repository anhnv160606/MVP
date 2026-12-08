"""Chế độ dev/test: ứng viên ổ cắm (docs/architecture.md §10.9, F044). Chỉ gắn khi
``DEV_TOOLS_ENABLED=1``.

- ``GET /dev/devices/rooms?project_id=``: danh sách phòng.
- ``GET /dev/devices/candidates?project_id=&space_id=``: mặt bằng phòng, ứng viên giữ/bị loại, thiết
  bị trong draft mới nhất (ổ cắm theo slot ``O*`` = LLM đã chọn).
"""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request


def create_dev_devices_router():
    router = APIRouter(prefix="/dev/devices", tags=["dev"])

    def candidates(request: Request):
        return request.app.state.dev_candidates

    @router.get("/rooms")
    def rooms(request: Request, project_id: UUID = Query(...)):
        return {"items": candidates(request).rooms(str(project_id))}

    @router.get("/candidates")
    def view(request: Request, project_id: UUID = Query(...), space_id: str = Query(...)):
        try:
            return candidates(request).view(str(project_id), space_id)
        except ValueError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    return router
