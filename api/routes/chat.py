"""Chat với agent thiết kế (docs/agent-flow.md §6.4, §8, M46). Lượt chạy nền; chữ và tiến độ đi qua WebSocket."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from agent_core.context import is_nudge
from agent_core.conversation import RESUME_TEXT, AgentRunner, open_question, openings
from agent_core.tools import ASK_ENGINEER, effect_of, review_of
from contracts.agent import ChatMessage, Conversation, StoredMessage
from contracts.common import Contract
from database.conversation_store import ConversationStore

MAX_TEXT = 4_000
MAX_TOKEN_LIMIT = 5_000_000

# Chữ của sự kiện do server viết, không nhận từ trình duyệt, và không bao giờ là lời kỹ sư để trích.
EVENTS: dict[str, str] = {
    "agreed": "Kỹ sư đã bấm Đồng ý, đi tiếp. Engine đã dừng: có thể đã chạy xong giai đoạn hiện tại, cũng có "
    "thể gặp lỗi hoặc còn thiếu đầu vào (last_error, blockers). Xem tình trạng rồi báo kết quả cho kỹ sư.",
    "questionnaire_submitted": "Kỹ sư đã nộp bảng hỏi. Bắt đầu giai đoạn thiết bị.",
}

# Kỹ sư chỉ cần thấy mình vừa bấm gì, không cần câu dặn agent.
SHOWN_EVENTS: dict[str, str] = {
    # câu của các hội thoại lưu trước M51
    "Kỹ sư đã bấm Đồng ý, đi tiếp. Engine đã chạy xong các giai đoạn cần chạy. Xem giai đoạn hiện "
    "tại rồi báo kết quả cho kỹ sư.": "Bạn đã bấm Đồng ý, đi tiếp",
    EVENTS["agreed"]: "Bạn đã bấm Đồng ý, đi tiếp",
    EVENTS["questionnaire_submitted"]: "Bạn đã nộp bảng hỏi",
    RESUME_TEXT: "Bạn đã bấm Tiếp tục",
}


class SendInput(Contract):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    new_conversation: bool = False


class AnswerInput(Contract):
    """Kỹ sư bấm một nút trả lời (M63). Chỉ gửi vị trí nút; chữ lấy từ hội thoại đã lưu."""

    conversation_id: str
    seq: int
    option: int = Field(ge=0)


class EventInput(Contract):
    kind: Literal["agreed", "questionnaire_submitted"]


class LimitInput(Contract):
    token_limit: int = Field(ge=1_000, le=MAX_TOKEN_LIMIT)


def _runner(request: Request) -> AgentRunner:
    runner: AgentRunner | None = request.app.state.agent
    if runner is None:
        raise HTTPException(
            503,
            {
                "code": "LLM_NOT_CONFIGURED",
                "message": "Chưa có khóa model: đặt LLM_BASE_URL, LLM_API_KEY, LLM_MODEL trong .env",
            },
        )
    # Agent và API dùng chung Orchestrator: khóa của nó phải nằm trên đúng một event loop.
    runner.loop.host.use_loop(asyncio.get_running_loop())
    return runner


def _shown(stored: StoredMessage) -> dict[str, Any] | None:
    """Một dòng trong chat. Kết quả tool chỉ còn một câu; nội dung đầy đủ không cần tới trình duyệt."""
    message = stored.message
    row: dict[str, Any] = {"seq": stored.seq, "at": stored.created_at}
    if message.role == "tool":
        if message.tool_name == ASK_ENGINEER and message.ok:
            return None  # đã thấy câu hỏi và nút
        review = review_of(message)
        if review is not None:
            return {**row, "role": "review", "review": review}
        return {
            **row,
            "role": "tool",
            "name": message.tool_name,
            "ok": message.ok,
            "text": message.summary or "",
            "effect": effect_of(message),
        }
    if not message.content or is_nudge(message):
        return None
    role = "assistant" if message.role == "assistant" else message.origin
    text = (
        SHOWN_EVENTS.get(message.content, message.content) if role == "event" else message.content
    )
    return {**row, "role": role, "text": text}


def _question(
    conversation: Conversation | None, rows: Sequence[StoredMessage]
) -> dict[str, Any] | None:
    """Các nút trả lời đang bấm được; ``None`` khi agent không hỏi gì hoặc câu hỏi đã qua."""
    found = open_question(conversation, rows)
    if conversation is None or found is None or found.message.ask is None:
        return None
    return {
        "conversation_id": conversation.conversation_id,
        "seq": found.seq,
        **found.message.ask.model_dump(),
    }


def _elapsed_s(conversation: Conversation | None, rows: Sequence[StoredMessage]) -> float | None:
    """Lượt đang chạy đã được bao lâu, để trang vừa tải lại đếm tiếp. Tính ở server: đồng hồ máy khách có
    thể lệch."""
    opened = openings(rows)
    if conversation is None or conversation.status != "running" or not opened:
        return None
    since = datetime.now(UTC) - datetime.fromisoformat(opened[-1])
    return round(max(since.total_seconds(), 0.0), 1)


def create_chat_router() -> APIRouter:
    router = APIRouter(prefix="/projects/{project_id}/agent", tags=["agent"])

    def known(project_id: str, request: Request) -> None:
        request.app.state.projects.get_state(project_id)  # 404 nếu project không tồn tại

    @router.get("")
    def read(project_id: str, request: Request) -> dict[str, Any]:
        """Hội thoại gần nhất. Đọc được cả khi chưa có khóa."""
        known(project_id, request)
        store = ConversationStore(request.app.state.backend.client)
        found = store.latest(project_id)
        rows = [] if found is None else store.messages(found.conversation_id)
        return {
            "configured": request.app.state.agent is not None,
            "model": None if request.app.state.agent is None else request.app.state.agent.model,
            "conversation": found,
            "turn_elapsed_s": _elapsed_s(found, rows),
            "question": _question(found, rows),
            "items": [row for row in map(_shown, rows) if row is not None],
        }

    @router.post("/messages", status_code=202)
    async def send(project_id: str, body: SendInput, request: Request) -> Conversation:
        known(project_id, request)
        text = body.text.strip()
        if not text:
            raise ValueError("Tin nhắn trống")
        message = ChatMessage(role="user", origin="engineer", content=text)
        return await _runner(request).send(
            project_id, message, new_conversation=body.new_conversation
        )

    @router.post("/answers", status_code=202)
    async def answer(project_id: str, body: AnswerInput, request: Request) -> Conversation:
        """Bấm nút trả lời: chữ trên nút thành tin nhắn của kỹ sư. Không phải duyệt cuối."""
        known(project_id, request)
        runner = _runner(request)
        found = await asyncio.to_thread(runner.store.latest, project_id)
        rows = (
            []
            if found is None
            else await asyncio.to_thread(runner.store.messages, found.conversation_id)
        )
        current = _question(found, rows)
        if (
            current is None
            or (current["conversation_id"], current["seq"]) != (body.conversation_id, body.seq)
            or body.option >= len(current["options"])
        ):
            raise HTTPException(
                409,
                {
                    "code": "QUESTION_CLOSED",
                    "message": "Câu hỏi này đã qua nên nút không còn dùng được. Bạn nhắn trực tiếp cho trợ lý.",
                },
            )
        text = current["options"][body.option]
        message = ChatMessage(role="user", origin="engineer", content=text)
        return await runner.send(project_id, message)

    @router.post("/events", status_code=202)
    async def event(project_id: str, body: EventInput, request: Request) -> dict[str, Any]:
        """Kỹ sư vừa bấm một nút mà agent cần làm tiếp. Engine của "Đồng ý, đi tiếp" còn chạy nền thì
        ``started=false``: trang hỏi lại sau."""
        known(project_id, request)
        if request.app.state.orchestrator.is_proceeding(project_id):
            return {"started": False, "conversation": None}
        message = ChatMessage(role="user", origin="event", content=EVENTS[body.kind])
        return {
            "started": True,
            "conversation": await _runner(request).send(project_id, message),
        }

    @router.post("/resume", status_code=202)
    async def resume(project_id: str, request: Request) -> Conversation:
        known(project_id, request)
        return await _runner(request).resume(project_id)

    @router.post("/stop")
    async def stop(project_id: str, request: Request) -> dict[str, bool]:
        known(project_id, request)
        return {"stopping": await _runner(request).stop(project_id)}

    @router.post("/limit")
    def limit(project_id: str, body: LimitInput, request: Request) -> Conversation:
        """Kỹ sư nâng trần token của hội thoại hiện tại."""
        known(project_id, request)
        store = ConversationStore(request.app.state.backend.client)
        found = store.latest(project_id)
        if found is None:
            raise HTTPException(404, "Chưa có hội thoại nào")
        return store.set_limit(found.conversation_id, body.token_limit)

    return router
