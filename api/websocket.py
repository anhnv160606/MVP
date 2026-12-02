"""WebSocket progress events with cancellation and project-scoped orchestration."""

import asyncio
import base64
import hmac
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api.routes.agent import AgentRequest
from contracts.common import Stage

log = logging.getLogger(__name__)


def _supplied_token(websocket: WebSocket) -> str:
    """Token từ ``Authorization: Bearer``/``X-API-Key`` hoặc subprotocol ``volt-token.<base64url>``
    (trình duyệt không đặt được header cho WebSocket; không đưa token vào query string/log)."""
    header = websocket.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    supplied = websocket.headers.get("x-api-key", "")
    if supplied:
        return supplied
    protocols = websocket.scope.get("subprotocols", [])
    encoded = next((p[11:] for p in protocols if p.startswith("volt-token.")), "")
    if encoded and len(encoded) <= 8192:
        try:
            return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return ""
    return ""


async def _admit(websocket: WebSocket, project_id: str) -> bool:
    token = websocket.app.state.settings.api_token
    if token and not hmac.compare_digest(
        _supplied_token(websocket).encode("utf-8"), token.get_secret_value().encode("utf-8")
    ):
        await websocket.close(code=1008)
        return False
    try:
        websocket.app.state.projects.get_state(project_id)
    except KeyError:
        await websocket.close(code=1008)
        return False
    protocols = websocket.scope.get("subprotocols", [])
    await websocket.accept(subprotocol="volt-demo" if "volt-demo" in protocols else None)
    return True


def create_websocket_router():
    router = APIRouter()

    @router.websocket("/projects/{project_id}/events")
    async def events(
        websocket: WebSocket, project_id: str, run_id: str | None = None, after_seq: int = -1
    ):
        """§16.1: gửi lại sự kiện đã lưu (``pipeline_events``; một run từ ``after_seq`` hoặc gần
        nhất của project) rồi đẩy ``PipelineEvent`` mới. Mỗi sự kiện có ``run_id`` + ``seq`` tăng
        dần; client lưu cặp cuối cùng để nối lại sau reload."""
        if not await _admit(websocket, project_id):
            return
        bus = websocket.app.state.event_bus
        queue = bus.subscribe(project_id)
        seen: set[tuple[str, int]] = set()
        try:
            store = websocket.app.state.backend.events
            stored = (
                []
                if store is None
                else await asyncio.to_thread(
                    store.replay, project_id, run_id=run_id, after_seq=after_seq
                )
            )
            for row in stored:
                event = {
                    "project_id": str(row["project_id"]),
                    "run_id": str(row["run_id"]),
                    "seq": int(row["seq"]),
                    "type": row["type"],
                    "payload": row.get("payload") or {},
                    "created_at": str(row.get("created_at") or ""),
                    "replayed": True,
                }
                seen.add((event["run_id"], event["seq"]))
                await websocket.send_json(event)

            async def forward() -> None:
                while True:
                    event = await queue.get()
                    if (str(event["run_id"]), int(event["seq"])) in seen:
                        continue
                    await websocket.send_json(event)

            sender = asyncio.create_task(forward())
            try:
                while True:  # client chỉ gửi ping; đọc để phát hiện ngắt kết nối
                    message = await websocket.receive_text()
                    if message == "ping":
                        await websocket.send_json({"type": "pong"})
            finally:
                sender.cancel()
                await asyncio.gather(sender, return_exceptions=True)
        except WebSocketDisconnect:
            pass
        finally:
            bus.unsubscribe(project_id, queue)

    @router.websocket("/projects/{project_id}/agent/ws")
    async def stream(websocket: WebSocket, project_id: str):
        """Đường cũ của Phase 1 (chạy ``devices`` qua WebSocket); API chuẩn là ``/stages`` + ``/events``."""
        if not await _admit(websocket, project_id):
            return
        task = None

        async def run(payload):
            try:
                request = AgentRequest.model_validate(payload)
                result = await websocket.app.state.orchestrator.run_stage(
                    project_id,
                    Stage.DEVICES,
                    request.message,
                    feedback=request.feedback,
                    on_event=websocket.send_json,
                )
                await websocket.send_json({"type": "done", **result})
            except asyncio.CancelledError:
                await websocket.send_json({"type": "cancelled"})
                raise
            except Exception as error:
                log.exception("Agent WebSocket run failed")
                await websocket.send_json({"type": "error", "code": type(error).__name__})

        try:
            while True:
                payload = await websocket.receive_json()
                if not isinstance(payload, dict):
                    await websocket.send_json({"type": "error", "code": "INVALID_REQUEST"})
                    continue
                if payload.get("action") == "cancel":
                    if task and not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                elif task and not task.done():
                    await websocket.send_json({"type": "error", "code": "AGENT_BUSY"})
                else:
                    task = asyncio.create_task(run(payload))
        except WebSocketDisconnect:
            pass
        finally:
            if task and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    return router
