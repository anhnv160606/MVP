"""Chạy và lưu hội thoại (docs/agent-flow.md §6.4): mỗi project một lượt, dừng được, tiếp tục được.

Trạng thái nằm ở kho (Supabase); RAM chỉ giữ task đang chạy của tiến trình này. Lượt giữ chỗ có hạn, gia hạn
theo nhịp: server chết thì hạn hết, chat hiện "Tiếp tục". Khi tiếp tục, lời gọi không rõ kết quả không được
chạy lại; model đọc lại tình trạng, và ``expected_version`` chặn việc ghi lần hai.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from agent_core.budget import TokenBudget
from agent_core.context import is_nudge
from agent_core.loop import RESUME_TEXT, AgentLoop, Recorder, Turn
from agent_core.trace import Trace
from contracts.agent import (
    AgentEvent,
    ChatMessage,
    Conversation,
    StoredMessage,
    TokenUsage,
    TurnOutcome,
)
from contracts.common import ErrorCode

log = logging.getLogger(__name__)

LEASE_S = 45
BEAT_S = 5.0  # gia hạn và đọc yêu cầu dừng
CRASH_TEXT = (
    "Có lỗi trong chương trình nên lượt này dừng. Bản nháp đã lưu vẫn còn; bấm Tiếp tục để thử lại."
)
SHUTDOWN_TEXT = "Workbench tắt khi lượt này đang chạy. Bấm Tiếp tục để làm nốt."

Publish = Callable[[str, dict[str, Any]], None]


class ConversationLog(Protocol):
    """Kho hội thoại; bản thật là ``database.conversation_store.ConversationStore``."""

    def latest(self, project_id: str) -> Conversation | None: ...

    def messages(self, conversation_id: str, after_seq: int = 0) -> list[StoredMessage]: ...

    def begin(
        self,
        project_id: str,
        conversation_id: str | None,
        *,
        run_id: str,
        message: ChatMessage,
        lease_s: int,
        token_limit: int,
        stage: str,
        model: str | None,
    ) -> Conversation: ...

    def touch(self, run_id: str, lease_s: int) -> Conversation: ...

    def append(self, run_id: str, message: ChatMessage | None, tokens: int = 0) -> int: ...

    def end(self, run_id: str, outcome: TurnOutcome) -> Conversation: ...

    def request_cancel(self, project_id: str) -> bool: ...

    def trace(self, project_id: str, run_id: str, seq: int, step: dict[str, Any]) -> None: ...


def openings(history: Sequence[StoredMessage]) -> list[str]:
    """Lúc mở từng lượt, cũ trước."""
    return [m.created_at for m in history if m.message.role == "user" and not is_nudge(m.message)]


def open_question(
    conversation: Conversation | None, rows: Sequence[StoredMessage]
) -> StoredMessage | None:
    """Câu hỏi có nút còn chờ kỹ sư trả lời, đọc từ kho. Có tin nhắn hay lời nhắc nào sau nó, hoặc lượt
    đang chạy, thì nút hết hiệu lực."""
    if conversation is None or conversation.status == "running":
        return None
    for stored in reversed(rows):
        if stored.message.role == "user":
            return None
        if stored.message.ask is not None:
            return stored
    return None


def _previous_opening(history: Sequence[StoredMessage]) -> str | None:
    """Lúc mở lượt trước. Tính từ lúc mở, không phải lúc xong: kỹ sư vẫn sửa được khi agent đang chạy."""
    opened = openings(history)
    return opened[-2] if len(opened) > 1 else None


class _StoreRecorder(Recorder):
    """Tin nhắn vào kho trước, rồi mới phát ra giao diện."""

    def __init__(self, store: ConversationLog, project_id: str, run_id: str, publish: Publish):
        self.store, self.project_id, self.run_id = store, project_id, run_id
        self.publish = publish

    async def message(self, message: ChatMessage) -> None:
        await asyncio.to_thread(self.store.append, self.run_id, message)

    async def usage(self, usage: TokenUsage) -> None:
        await asyncio.to_thread(self.store.append, self.run_id, None, usage.total)

    async def event(self, event: AgentEvent) -> None:
        self.publish(self.project_id, {"run_id": self.run_id, **event.model_dump(mode="json")})


class _StoreTrace:
    """Vết xếp hàng và được ghi ở luồng nền theo đúng thứ tự: ghi DB trên event loop thì cả Workbench đứng chờ."""

    def __init__(self, store: ConversationLog, project_id: str, run_id: str):
        self.store, self.project_id, self.run_id = store, project_id, run_id
        self.seq = 0
        self._waiting: asyncio.Queue[tuple[int, dict[str, Any]] | None] = asyncio.Queue()
        self._writer = asyncio.create_task(self._write())

    def step(self, kind: str, content: dict[str, Any]) -> None:
        if kind == "outcome":
            return  # đã nằm trong agent_runs
        self._waiting.put_nowait((self.seq, {"kind": kind, **content}))
        self.seq += 1

    async def _write(self) -> None:
        while (item := await self._waiting.get()) is not None:
            try:
                await asyncio.to_thread(self.store.trace, self.project_id, self.run_id, *item)
            except Exception as error:  # noqa: BLE001 — vết không được làm hỏng lượt chạy
                log.warning("agent trace failed", extra={"error_type": type(error).__name__})

    async def close(self) -> None:
        self._waiting.put_nowait(None)
        await self._writer


class AgentRunner:
    def __init__(
        self,
        loop: AgentLoop,
        store: ConversationLog,
        *,
        token_limit: int,
        turn_token_limit: int | None = None,
        model: str | None = None,
        publish: Publish | None = None,
        lease_s: int = LEASE_S,
        beat_s: float = BEAT_S,
    ):
        self.loop, self.store = loop, store
        self.token_limit, self.turn_token_limit, self.model = token_limit, turn_token_limit, model
        self.publish: Publish = publish or (lambda _project_id, _event: None)
        self._lease_s, self._beat_s = lease_s, beat_s
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cancels: dict[str, asyncio.Event] = {}

    async def send(
        self, project_id: str, message: ChatMessage, *, new_conversation: bool = False
    ) -> Conversation:
        """Mở một lượt chạy nền. Đang có lượt khác thì ``AGENT_BUSY``, tin nhắn không được ghi."""
        current = (
            None if new_conversation else await asyncio.to_thread(self.store.latest, project_id)
        )
        overview = await asyncio.to_thread(self.loop.host.overview, project_id)
        run_id = str(uuid.uuid4())
        if message.origin == "engineer":
            message = message.model_copy(update={"message_id": str(uuid.uuid4())})
        started = await asyncio.to_thread(
            lambda: self.store.begin(
                project_id,
                None if current is None else current.conversation_id,
                run_id=run_id,
                message=message,
                lease_s=self._lease_s,
                token_limit=self.token_limit,
                stage=str(overview.get("current_stage") or "questionnaire"),
                model=self.model,
            )
        )
        cancel = self._cancels[project_id] = asyncio.Event()
        self._tasks[project_id] = asyncio.create_task(self._work(started, run_id, cancel))
        return started

    async def resume(self, project_id: str) -> Conversation:
        return await self.send(
            project_id, ChatMessage(role="user", origin="event", content=RESUME_TEXT)
        )

    async def stop(self, project_id: str) -> bool:
        """Dừng lượt đang chạy, kể cả lượt ở tiến trình khác (đọc được ở nhịp gia hạn kế)."""
        running = await asyncio.to_thread(self.store.request_cancel, project_id)
        if running and project_id in self._cancels:
            self._cancels[project_id].set()
        return running

    async def wait(self, project_id: str) -> None:
        task = self._tasks.get(project_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)

    async def close(self) -> None:
        """Server tắt: lượt đang chạy được ghi là bị ngắt để tiếp tục sau."""
        tasks = [t for t in self._tasks.values() if not t.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # --- một lượt ------------------------------------------------------------------------------

    async def _work(self, started: Conversation, run_id: str, cancel: asyncio.Event) -> None:
        project_id = started.project_id
        recorder = _StoreRecorder(self.store, project_id, run_id, self.publish)
        lost = asyncio.Event()
        beat = asyncio.create_task(self._beat(run_id, cancel, lost))
        steps = _StoreTrace(self.store, project_id, run_id)
        budget = TokenBudget(started.token_limit, started.used_tokens, self.turn_token_limit)
        outcome: TurnOutcome | None = None
        began = time.monotonic()
        try:
            history = await asyncio.to_thread(self.store.messages, started.conversation_id)
            turn = Turn(
                project_id,
                [m.message for m in history],
                budget,
                _previous_opening(history),
                cancel,
                lost,
            )
            outcome = await self.loop.run(turn, recorder, Trace(steps, self.loop.scrubber))
        except asyncio.CancelledError:
            outcome = self._broken("interrupted", SHUTDOWN_TEXT, budget)
            raise
        except Exception as error:  # noqa: BLE001 — lượt chạy nền: lỗi phải thành trạng thái, không mất tích
            if getattr(error, "code", None) == ErrorCode.AGENT_TURN_LOST:
                log.warning("agent turn lost its lease", extra={"run_id": run_id})
                return
            log.error(
                "agent turn crashed",
                exc_info=True,
                extra={"run_id": run_id, "error_type": type(error).__name__},
            )
            outcome = self._broken("interrupted", CRASH_TEXT, budget)
        finally:
            beat.cancel()
            await asyncio.gather(beat, return_exceptions=True)
            if outcome is not None:
                spent = {
                    "turn_tokens": budget.turn_used,
                    "tokens_estimated": budget.turn_estimated,
                    "duration_s": round(time.monotonic() - began, 1),
                }
                await self._finish(project_id, run_id, outcome.model_copy(update=spent))
            await steps.close()

    @staticmethod
    def _broken(status: Any, text: str, budget: TokenBudget) -> TurnOutcome:
        return TurnOutcome(
            status=status, text=text, used_tokens=budget.used, token_limit=budget.limit
        )

    async def _finish(self, project_id: str, run_id: str, outcome: TurnOutcome) -> None:
        try:
            await asyncio.shield(asyncio.to_thread(self.store.end, run_id, outcome))
        except Exception as error:  # noqa: BLE001 — hạn giữ chỗ sẽ tự hết
            log.warning("agent turn end not saved", extra={"error_type": type(error).__name__})
        self.publish(
            project_id,
            {
                "run_id": run_id,
                "type": "turn_ended",
                "payload": outcome.model_dump(mode="json"),
            },
        )

    async def _beat(self, run_id: str, cancel: asyncio.Event, lost: asyncio.Event) -> None:
        while True:
            await asyncio.sleep(self._beat_s)
            try:
                found = await asyncio.to_thread(self.store.touch, run_id, self._lease_s)
            except Exception as error:  # noqa: BLE001 — mạng chập chờn: thử lại ở nhịp sau
                if getattr(error, "code", None) == ErrorCode.AGENT_TURN_LOST:
                    lost.set()
                    cancel.set()
                    return
                log.warning("agent lease not renewed", extra={"error_type": type(error).__name__})
                continue
            if found.cancel_requested:
                cancel.set()
