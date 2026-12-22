"""API stage chuẩn (docs/architecture.md §16.1): chạy nền, huỷ, đọc/sửa draft, duyệt, mở lại,
đối soát, lịch sử revision. Duyệt/áp dụng chỉ là hành động của kỹ sư, không bao giờ là tool Agent.
"""

from __future__ import annotations

import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from contracts.common import ModifyDraftInput, Stage
from contracts.editing import RestoreDraftInput
from contracts.panels import PanelTreeMode, PlaceMainPanelInput


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(default="", max_length=20000)
    feedback: str = Field(default="", max_length=20000)
    panel_tree_mode: PanelTreeMode | None = None  # chỉ stage panels (M20); bỏ trống = auto


class StageApproveRequest(BaseModel):
    """Người duyệt lấy từ ``settings.local_reviewer_id`` (§16.1), không do client gửi."""

    model_config = ConfigDict(extra="forbid")
    plan_id: UUID
    version: int = Field(ge=1, strict=True)


class StageReopenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_version: int | None = Field(default=None, ge=1, strict=True)
    reason: str = Field(default="", max_length=500)


class ReconcileRequest(BaseModel):
    """``partial``: đối soát giữ phần không đổi (§5.4); ``full``: chạy lại stage từ đầu."""

    model_config = ConfigDict(extra="forbid")
    mode: Literal["partial", "full"] = "partial"
    message: str = Field(default="", max_length=20000)


class EntityFormRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_type: str | None = Field(
        default=None, max_length=40
    )  # stage có nhiều loại phần tử (M11)
    entity_id: str | None = Field(default=None, max_length=200)
    values: dict[str, JsonValue] = Field(default_factory=dict)


ID_FIELDS = (
    "device_id",
    "proposed_id",
    "panel_id",
    "circuit_id",
    "feeder_id",
    "rcd_group_id",
    "route_id",
    "owner_id",
    "containment_id",
    "sizing_id",
    "riser_id",
)


def _draft_view(row: dict, stage_status: str) -> dict:
    payload = row.get("payload") or {}
    return {
        "plan_id": str(row["plan_id"]),
        "version": row["version"],
        "review_status": row["review_status"],
        "created_by": row.get("created_by"),
        "created_at": row.get("created_at"),
        "stage_status": stage_status,
        "validation": row.get("validation"),
        "diff": row.get("diff"),
        "source_refs": row.get("source_refs"),
        "sections": {key: len(value) for key, value in payload.items() if isinstance(value, list)},
    }


def create_stage_router() -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}/stages/{stage}", tags=["stages"])

    def orchestrator(request: Request):  # noqa: ANN202
        return request.app.state.orchestrator

    @router.post("/run", status_code=202)
    async def run(project_id: str, stage: Stage, payload: RunRequest, request: Request):
        """Chạy engine nền; tiến trình qua WebSocket ``/projects/{id}/events``."""
        if payload.panel_tree_mode is not None and stage != Stage.PANELS:
            raise HTTPException(422, "Chỉ stage panels có kiểu tủ")
        options = {"panel_tree_mode": payload.panel_tree_mode or "auto"}
        request.app.state.projects.get_state(project_id)
        run_id = orchestrator(request).start_stage(
            project_id,
            stage,
            payload.message or f"Chạy stage {stage}",
            feedback=payload.feedback,
            options=options if stage == Stage.PANELS else None,
        )
        return {"run_id": run_id, "project_id": project_id, "stage": str(stage)}

    @router.post("/main-panel")
    async def main_panel(
        project_id: str, stage: Stage, payload: PlaceMainPanelInput, request: Request
    ):
        """Kỹ sư đặt hoặc dời tủ tổng (M20); ``dry_run`` chỉ kiểm tra điểm vừa bấm."""
        if stage != Stage.PANELS:
            raise HTTPException(422, "Chỉ stage panels có tủ tổng")
        request.app.state.projects.get_state(project_id)
        return await orchestrator(request).place_main_panel(project_id, payload)

    @router.post("/cancel")
    async def cancel(project_id: str, stage: Stage, request: Request):
        return await orchestrator(request).cancel(project_id, stage)

    @router.get("/draft")
    def draft(
        project_id: str,
        stage: Stage,
        request: Request,
        section: str | None = None,
        offset: int = Query(0, ge=0),
        limit: int = Query(100, ge=1, le=1000),
        sections: str | None = None,
        entity_ids: str | None = None,
    ):
        """Draft mới nhất; ``section`` = khóa danh sách trong payload (phân trang). ``sections`` =
        nhiều khóa, cách nhau dấu phẩy: trả đủ các danh sách đó trong ``items_by_section`` bằng một
        lần đọc revision (mặt bằng tải lại sau mỗi lần sửa; trước đây mỗi danh sách một request,
        mỗi request ba lần hỏi Supabase)."""
        backend = request.app.state.backend
        request.app.state.projects.get_state(project_id)
        row = backend.revisions.latest(project_id, stage)
        if row is None:
            raise KeyError(f"{stage}: chưa có draft")
        status = backend.revisions.stage_state(project_id, stage).status
        view = _draft_view(row, status)
        payload = row.get("payload") or {}
        if sections is not None:
            # section không có trong draft (bản cũ) → danh sách rỗng, không lỗi
            names = [s for s in (x.strip() for x in sections.split(",")) if s in view["sections"]]
            view["payload"] = {k: v for k, v in payload.items() if not isinstance(v, list)}
            view["history"] = (
                orchestrator(request).draft_history(project_id, stage).model_dump(mode="json")
            )
            view["items_by_section"] = {s: payload[s] for s in names}
            return view
        if section is None:
            view["payload"] = {k: v for k, v in payload.items() if not isinstance(v, list)}
            view["history"] = (
                orchestrator(request).draft_history(project_id, stage).model_dump(mode="json")
            )
            return view
        if section not in view["sections"]:
            raise HTTPException(400, f"Không có section {section!r} trong draft {stage}")
        items = payload[section]
        if entity_ids:  # L9: lọc theo id (cách nhau dấu phẩy) trên mọi trường id của dòng
            wanted = {x.strip() for x in entity_ids.split(",") if x.strip()}
            items = [i for i in items if wanted & {str(i.get(k)) for k in ID_FIELDS if k in i}]
        return {
            **view,
            "section": section,
            "offset": offset,
            "limit": limit,
            "total": len(items),
            "items": items[offset : offset + limit],
        }

    @router.post("/draft/operations")
    async def operations(
        project_id: str, stage: Stage, payload: ModifyDraftInput, request: Request
    ):
        """Kỹ sư sửa draft hiện tại (§8.3); trường được sửa bị khóa."""
        latest = request.app.state.backend.revisions.latest(project_id, stage)
        if latest is None:
            raise KeyError(f"{stage}: chưa có draft")
        return await orchestrator(request).modify_draft(
            project_id,
            stage,
            str(latest["plan_id"]),
            payload.expected_version,
            [op.model_dump(mode="json") for op in payload.operations],
            actor="engineer",
        )

    @router.post("/draft/form")
    async def form(project_id: str, stage: Stage, payload: EntityFormRequest, request: Request):
        """Form thêm (``entity_id=null``) / sửa phần tử: ô nhập, lựa chọn, giá trị điền sẵn (§8.3.1).
        Chỉ đọc; ``values`` là giá trị đang nhập."""
        return await asyncio.to_thread(
            orchestrator(request).edit_form,
            project_id,
            stage,
            payload.entity_id,
            payload.values,
            payload.entity_type,
        )

    @router.post("/draft/undo")
    async def undo(project_id: str, stage: Stage, payload: RestoreDraftInput, request: Request):
        """Hoàn tác lần kỹ sư sửa gần nhất: tạo version mới từ bản trước (§8.3.2)."""
        return await orchestrator(request).restore_draft(
            project_id, stage, payload.expected_version, "undo"
        )

    @router.post("/draft/redo")
    async def redo(project_id: str, stage: Stage, payload: RestoreDraftInput, request: Request):
        return await orchestrator(request).restore_draft(
            project_id, stage, payload.expected_version, "redo"
        )

    @router.post("/approve")
    async def approve(
        project_id: str, stage: Stage, payload: StageApproveRequest, request: Request
    ):
        reviewer = str(request.app.state.settings.local_reviewer_id)
        return await orchestrator(request).approve(
            project_id, stage, str(payload.plan_id), payload.version, reviewer
        )

    @router.post("/reopen")
    async def reopen(project_id: str, stage: Stage, payload: StageReopenRequest, request: Request):
        return await orchestrator(request).reopen(
            project_id, stage, payload.from_version, payload.reason
        )

    @router.post("/reconcile", status_code=202)
    async def reconcile(project_id: str, stage: Stage, payload: ReconcileRequest, request: Request):
        request.app.state.projects.get_state(project_id)
        run_id = orchestrator(request).start_stage(
            project_id,
            stage,
            payload.message or f"Đối soát stage {stage}",
            reconcile=payload.mode == "partial",
        )
        return {"run_id": run_id, "project_id": project_id, "stage": str(stage)}

    @router.get("/revisions")
    def revisions(project_id: str, stage: Stage, request: Request):
        request.app.state.projects.get_state(project_id)
        return {"items": request.app.state.backend.revisions.history(project_id, stage)}

    @router.get("/revisions/{version}")
    def revision(project_id: str, stage: Stage, version: int, request: Request):
        row = request.app.state.backend.revisions.get(project_id, stage, version)
        if row is None:
            raise KeyError(f"{stage} v{version}")
        return row

    return router
