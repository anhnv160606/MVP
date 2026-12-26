"""Vòng lặp một lượt của agent (docs/agent-flow.md §6.2).

Lõi chỉ thấy ``HostTools``. Duyệt cuối, ghi IFC, xuất nằm ở ``Orchestrator`` mà package này không được import.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from agent_core.budget import TokenBudget
from agent_core.context import REVIEW_TEXT, compact, is_nudge, situation, system_prompt
from agent_core.providers.base import (
    ChatProvider,
    ChatRequest,
    Finished,
    ProviderError,
    TextDelta,
    ToolCallReady,
    UsageReport,
)
from agent_core.tools import (
    STAGES,
    Toolbox,
    ToolOutput,
    fail,
    reviewed_versions,
    unclosed_sessions,
)
from agent_core.trace import Scrubber, Trace
from contracts.agent import AgentEvent, ChatMessage, TokenUsage, ToolCall, TurnOutcome, TurnStatus
from contracts.common import ErrorCode
from workflow.host_tools import HostTools

log = logging.getLogger(__name__)

MAX_ROUNDS = 16
MAX_SAME_ERROR = 3
MAX_CALLS_PER_ROUND = 8
MAX_ATTEMPTS = 3  # một lần gọi model, kể cả lần đầu
RETRY_DELAY_S = 2.0
PROGRESS_EVERY_S = 15.0
CHANGES_READ = 20
RESUME_TEXT = "Kỹ sư bấm Tiếp tục. Lượt trước dừng giữa chừng: đọc lại tình trạng rồi làm nốt việc kỹ sư đã yêu cầu."
RUNS_ENGINE = frozenset({"stage_start", "stage_continue"})
STAGE_TEXT = {
    "devices": "thiết bị",
    "panels": "tủ điện",
    "routing": "đi tuyến",
    "sizing": "chọn cáp, CB",
}

# Model chạm max_output_tokens: chữ hoặc tham số tool dừng giữa chừng.
CUT_TEXT = "Câu trả lời trên bị cắt vì quá dài. Bấm Tiếp tục để tôi làm nốt."
CUT_CALL_TEXT = (
    "Lời gọi bị cắt giữa chừng vì quá dài nên không chạy. Gọi lại với ít thao tác hơn, "
    "chia thành nhiều lần."
)

MESSAGES: dict[str, str] = {
    ErrorCode.LLM_QUOTA_EXHAUSTED: "Nhà cung cấp model báo đã hết hạn mức. Bản nháp vẫn còn nguyên; bạn vẫn sửa, "
    "tính lại và duyệt được trên Workbench.",
    ErrorCode.LLM_AUTH_FAILED: "Nhà cung cấp model từ chối khóa. Kiểm tra LLM_API_KEY và LLM_BASE_URL trong .env rồi "
    "khởi động lại Workbench.",
    ErrorCode.LLM_BAD_REQUEST: "Nhà cung cấp model không nhận yêu cầu này. Kiểm tra LLM_MODEL trong .env, hoặc bắt "
    "đầu hội thoại mới.",
    ErrorCode.LLM_UNAVAILABLE: "Không gọi được model sau vài lần thử. Bản nháp vẫn còn nguyên; bấm Tiếp tục để thử lại.",
}


class Recorder:
    """Nơi nhận tin nhắn và sự kiện của lượt. Bản gốc không làm gì; kho hội thoại và WebSocket ghi đè."""

    async def message(self, message: ChatMessage) -> None: ...

    async def event(self, event: AgentEvent) -> None: ...

    async def usage(self, usage: TokenUsage) -> None: ...


@dataclass
class Turn:
    project_id: str
    history: list[ChatMessage]  # đã gồm tin nhắn mới
    budget: TokenBudget
    since: str | None = (
        None  # thời điểm mở lượt trước: nêu thay đổi kỹ sư làm từ đó, kể cả trong lúc lượt chạy
    )
    cancel: asyncio.Event = field(default_factory=asyncio.Event)


class _Stop(Exception):
    def __init__(self, status: TurnStatus, text: str, code: str | None = None):
        super().__init__(status)
        self.status, self.text, self.code = status, text, code


@dataclass
class _Reply:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    usage: TokenUsage | None = None
    reason: str = "stop"

    @property
    def cut(self) -> bool:
        return self.reason == "length"


class AgentLoop:
    def __init__(
        self,
        provider: ChatProvider,
        host: HostTools,
        *,
        scrubber: Scrubber | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        progress_every_s: float = PROGRESS_EVERY_S,
        max_rounds: int = MAX_ROUNDS,
    ):
        self.provider, self.host = provider, host
        self.scrubber = scrubber or Scrubber()
        self._sleep, self._progress_every_s = sleep, progress_every_s
        self._max_rounds = max_rounds

    async def run(self, turn: Turn, recorder: Recorder, trace: Trace | None = None) -> TurnOutcome:
        run = _Run(self, turn, recorder, trace or Trace(None, self.scrubber))
        return await run.go()


def _opening(history: Sequence[ChatMessage]) -> int | None:
    """Tin nhắn mở việc của lượt này. "Tiếp tục" làm nốt việc của lượt bị ngắt nên không tính."""
    found = [
        i
        for i, m in enumerate(history)
        if m.role == "user" and m.content != RESUME_TEXT and not is_nudge(m)
    ]
    return found[-1] if found else None


def _needs_review(history: Sequence[ChatMessage]) -> bool:
    """Lượt "Tiếp tục" theo việc của lượt bị ngắt: chỉ rà khi lượt đó do nút bấm mở hoặc đã chạy engine."""
    start = _opening(history)
    if start is None:
        return False
    ran = {c.name for m in history[start:] for c in m.tool_calls}
    return history[start].origin == "event" or bool(ran & RUNS_ENGINE)


def _spoken(history: Sequence[ChatMessage]) -> tuple[ChatMessage | None, bool]:
    """Tin nhắn kỹ sư đã mở lượt (``None`` nếu do nút bấm), và lời đó đã dùng để đi tiếp chưa."""
    start = _opening(history)
    if start is None or history[start].origin != "engineer":
        return None, False
    went_on = any(m.tool_name == "stage_continue" and m.ok for m in history[start:])
    return history[start], went_on


def _complete(call: ToolCall) -> bool:
    """Tham số đã nhận đủ: object JSON chỉ đọc được khi có dấu đóng cuối cùng."""
    try:
        json.loads(call.arguments)
    except ValueError:
        return False
    return True


class _Run:
    def __init__(self, loop: AgentLoop, turn: Turn, recorder: Recorder, trace: Trace):
        self.loop, self.turn, self.recorder, self.trace = loop, turn, recorder, trace
        self.budget = turn.budget
        self.messages = list(turn.history)
        self.done: list[str] = []  # việc đã làm, để nêu khi phải dừng giữa chừng
        self.failures: dict[tuple[str, str], int] = {}
        self.rounds = self.calls = 0
        self.stage = "questionnaire"
        self.context = ""
        self.outdated = (
            False  # có ghi hoặc xung đột version: tình trạng phải đọc lại trước vòng sau
        )
        self.toolbox: Toolbox | None = None
        # lượt do nút bấm mở, hoặc có chạy engine, thì phải rà xong mới báo kỹ sư
        self.must_review = _needs_review(turn.history)
        self.reminded = False

    async def go(self) -> TurnOutcome:
        try:
            await self._prepare()
            text = await self._converse()
            outcome = self._outcome("done", text)
        except _Stop as stop:
            outcome = self._outcome(stop.status, stop.text, stop.code)
            await self._record(ChatMessage(role="assistant", content=stop.text))
        finally:
            await self._settle()
        await self._emit("finished", **outcome.model_dump(mode="json"))
        self.trace.step("outcome", outcome=outcome)
        return outcome

    def _outcome(self, status: TurnStatus, text: str, code: str | None = None) -> TurnOutcome:
        return TurnOutcome(
            status=status,
            text=text,
            code=code,
            rounds=self.rounds,
            tool_calls=self.calls,
            used_tokens=self.budget.used,
            token_limit=self.budget.limit,
        )

    # --- chuẩn bị -----------------------------------------------------------------------------

    async def _prepare(self) -> None:
        overview = await self._refresh()
        speaking, went_on = _spoken(self.messages)
        self.toolbox = await asyncio.to_thread(
            lambda: Toolbox(
                self.loop.host, self.turn.project_id, self.stage, speaking, went_on=went_on
            )
        )
        # lượt trước bị ngắt khi phiên còn mở: lượt này nhận lại, cuối lượt sẽ nộp
        opened = set(overview.get("open_sessions") or [])
        self.toolbox.open_sessions |= unclosed_sessions(self.messages) & opened

    async def _refresh(self) -> dict[str, Any]:
        """Đọc lại tình trạng: version, giai đoạn đang làm và việc kỹ sư vừa sửa."""
        overview = await asyncio.to_thread(self.loop.host.overview, self.turn.project_id)
        stage = str(overview.get("current_stage") or "questionnaire")
        if self.toolbox is not None and stage != self.stage:
            self.toolbox.focus(stage)
        self.stage = stage
        self.context = situation(overview, await asyncio.to_thread(self._engineer_changes))
        self.outdated = False
        return overview

    def _engineer_changes(self) -> list[dict[str, Any]]:
        """Việc kỹ sư tự làm trên Workbench từ lượt trước (kéo thả, sửa form, áp dụng đề xuất)."""
        if self.turn.since is None:
            return []
        result = self.loop.host.design_changes(self.turn.project_id, CHANGES_READ)
        rows = result.model_dump(mode="json")["data"] or []
        since = datetime.fromisoformat(self.turn.since)
        return [
            r
            for r in rows
            if r["actor"] == "engineer" and datetime.fromisoformat(str(r["created_at"])) > since
        ]

    # --- vòng lặp -----------------------------------------------------------------------------

    async def _converse(self) -> str:
        assert self.toolbox is not None
        while True:
            if self.turn.cancel.is_set():
                raise _Stop("cancelled", self._progress("Đã dừng theo yêu cầu."))
            if self.rounds >= self.loop._max_rounds:
                raise _Stop(
                    "limit",
                    self._progress(
                        "Lượt này đã quá nhiều bước nên tôi dừng. Bạn nhắn tiếp để tôi làm nốt."
                    ),
                )
            if self.outdated:
                await self._refresh()
            request = ChatRequest(
                system=system_prompt(*self.toolbox.stages),
                messages=self._with_context(compact(self.messages)),
                tools=self.toolbox.schemas(),
            )
            if not self.budget.allows(request):
                raise _Stop(
                    "budget",
                    self._progress(
                        f"Hội thoại đã dùng {self.budget.used:,} trên trần {self.budget.limit:,} token "
                        "nên tôi dừng trước khi gọi tiếp. Bạn có thể nâng trần hoặc mở hội thoại mới; "
                        "bản nháp không mất."
                    ),
                    ErrorCode.AGENT_BUDGET_EXCEEDED,
                )
            self.rounds += 1
            reply = await self._ask(request)
            await self._record(
                ChatMessage(role="assistant", content=reply.text, tool_calls=reply.calls)
            )
            if not reply.calls:
                missing = await self._review_missing()
                if not missing or self.reminded:
                    text = reply.text
                    if missing:
                        text += "\n\n" + await self._own_up()
                    if reply.cut:
                        raise _Stop("limit", self._progress(CUT_TEXT))
                    return text
                self.reminded = True
                await self._record(ChatMessage(role="user", origin="event", content=REVIEW_TEXT))
                continue
            await self._run_calls(reply.calls, cut=reply.cut)

    async def _review_missing(self) -> bool:
        """Code tự kiểm agent đã rà đúng bản nháp hiện tại chưa, không dựa vào lời model."""
        if not self.must_review:
            return False
        overview = await self._refresh()
        stage = self.stage
        entry = next((s for s in overview.get("stages") or [] if s["stage"] == stage), None)
        if entry is None or entry["version"] is None or entry["needs_update"]:
            return False
        if (stage, int(entry["version"])) in reviewed_versions(self.messages):
            return False
        assert self.toolbox is not None
        if stage in STAGES:
            self.toolbox.open_stage(stage)
        return True

    async def _own_up(self) -> str:
        text = (
            f"Tôi chưa rà đủ danh sách của giai đoạn {STAGE_TEXT.get(self.stage, self.stage)}. "
            "Bạn xem kỹ bản nháp trước khi đi tiếp."
        )
        await self._record(ChatMessage(role="assistant", content=text))
        return text

    def _with_context(self, messages: list[ChatMessage]) -> list[ChatMessage]:
        """Tình trạng đứng ngay trước tin nhắn mới nhất của lượt, không lưu vào lịch sử."""
        index = max((i for i, m in enumerate(messages) if m.role == "user"), default=0)
        note = ChatMessage(role="user", origin="event", content=self.context)
        return [*messages[:index], note, *messages[index:]]

    async def _ask(self, request: ChatRequest) -> _Reply:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            reply = _Reply()
            started = time.perf_counter()
            error: ProviderError | None = None
            stopped = False
            try:
                stopped = await self._stream(request, reply)
            except ProviderError as found:
                error = found
            # lần gọi hỏng trước khi có chữ nào thì không tính token: nhà cung cấp chưa làm gì
            if error is None or reply.text or reply.usage:
                await self._count(request, reply)
            self.trace.step(
                "llm",
                round=self.rounds,
                attempt=attempt,
                request={
                    "messages": len(request.messages),
                    "tools": [t["name"] for t in request.tools],
                    "estimated_tokens": self.budget.estimate_input(request),
                },
                text=reply.text,
                calls=reply.calls,
                usage=reply.usage,
                reason=reply.reason,
                code=str(error.code) if error else None,
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
            if stopped:
                if reply.text:
                    await self._record(ChatMessage(role="assistant", content=reply.text + " […]"))
                raise _Stop("cancelled", self._progress("Đã dừng theo yêu cầu."))
            if error is None:
                return reply
            log.warning("llm call failed", extra={"error_code": str(error.code)})
            if not error.retryable or reply.text or attempt == MAX_ATTEMPTS:
                raise _Stop("error", self._progress(MESSAGES[error.code]), error.code)
            await self.loop._sleep(RETRY_DELAY_S * attempt)
        raise AssertionError("unreachable")  # pragma: no cover

    async def _stream(self, request: ChatRequest, reply: _Reply) -> bool:
        """Đọc dòng trả lời; ``True`` khi kỹ sư bấm Dừng giữa chừng."""

        async def read() -> None:
            async for event in self.loop.provider.complete(request):
                if isinstance(event, TextDelta):
                    reply.text += event.text
                    await self._emit("text_delta", text=event.text)
                elif isinstance(event, ToolCallReady):
                    call = event.call
                    if not call.call_id:
                        call = call.model_copy(update={"call_id": f"call_{uuid.uuid4().hex[:12]}"})
                    reply.calls.append(call)
                elif isinstance(event, UsageReport):
                    reply.usage = event.usage
                elif isinstance(event, Finished):
                    reply.reason = event.reason

        reading = asyncio.create_task(read())
        stopping = asyncio.create_task(self.turn.cancel.wait())
        try:
            await asyncio.wait({reading, stopping}, return_when=asyncio.FIRST_COMPLETED)
            if not reading.done():
                return True
            reading.result()
            return False
        finally:
            for task in (reading, stopping):
                task.cancel()
            await asyncio.gather(reading, stopping, return_exceptions=True)

    async def _count(self, request: ChatRequest, reply: _Reply) -> None:
        output = len(reply.text) + sum(len(c.arguments) for c in reply.calls)
        reply.usage = self.budget.add(request, reply.usage, output)
        await self.recorder.usage(reply.usage)
        await self._emit(
            "usage",
            used=self.budget.used,
            limit=self.budget.limit,
            estimated=reply.usage.estimated,
            warning=self.budget.crossed_warning(),
        )

    # --- tool ---------------------------------------------------------------------------------

    async def _run_calls(self, calls: Sequence[ToolCall], *, cut: bool = False) -> None:
        """Chạy tuần tự. Dừng giữa chừng thì lời gọi chưa chạy vẫn có kết quả, để lịch sử không bị hỏng."""
        stop: _Stop | None = None
        for order, call in enumerate(calls):
            if stop is None and self.turn.cancel.is_set():
                stop = _Stop("cancelled", self._progress("Đã dừng theo yêu cầu."))
            if stop is not None or order >= MAX_CALLS_PER_ROUND:
                skipped = "Chưa chạy: lượt đã dừng." if stop else "Chưa chạy: quá nhiều lời gọi."
                await self._record(self._tool_message(call, ToolOutput(False, skipped, skipped)))
                continue
            # chỉ lời gọi cuối có thể dở dang; các lời gọi trước đã nhận đủ
            broken = cut and order == len(calls) - 1 and not _complete(call)
            stop = await self._run_call(call, broken=broken)
        if stop is not None:
            raise stop

    @staticmethod
    def _tool_message(call: ToolCall, output: ToolOutput) -> ChatMessage:
        return ChatMessage(
            role="tool",
            content=output.content,
            tool_call_id=call.call_id,
            tool_name=call.name,
            ok=output.ok,
            summary=output.summary,
        )

    async def _run_call(self, call: ToolCall, *, broken: bool = False) -> _Stop | None:
        assert self.toolbox is not None
        self.calls += 1
        started = time.perf_counter()
        await self._emit(
            "tool_start", call_id=call.call_id, name=call.name, stage=self.toolbox.stage_of(call)
        )
        # Lượt ghi DB đang chạy luôn được chờ xong, kể cả khi kỹ sư bấm Dừng (§6.4).
        # Lời gọi dở dang không được chạy: tham số rỗng sẽ bị hiểu là "không có tham số".
        working = asyncio.create_task(
            asyncio.to_thread(fail, ErrorCode.INVALID_TOOL_CALL, CUT_CALL_TEXT)
            if broken
            else asyncio.to_thread(self.toolbox.run, call)
        )
        while not (await asyncio.wait({working}, timeout=self.loop._progress_every_s))[0]:
            await self._emit(
                "tool_progress",
                call_id=call.call_id,
                name=call.name,
                elapsed_s=round(time.perf_counter() - started),
            )
        output = working.result()
        duration_ms = round((time.perf_counter() - started) * 1000)
        self.trace.step(
            "tool",
            round=self.rounds,
            name=call.name,
            arguments=call.arguments,
            result=output.content,
            code=output.code,
            duration_ms=duration_ms,
        )
        await self._record(self._tool_message(call, output))
        await self._emit(
            "tool_result",
            call_id=call.call_id,
            name=call.name,
            ok=output.ok,
            code=output.code,
            summary=output.summary,
            duration_ms=duration_ms,
        )
        if self.toolbox.is_write(call.name) or output.code == ErrorCode.VERSION_CONFLICT:
            self.outdated = True
        if output.ok:
            if call.name in RUNS_ENGINE:
                self.must_review = True
            if self.toolbox.is_write(call.name):
                self.done.append(f"{call.name} ({output.summary})")
            return None
        return self._count_failure(call, output)

    def _count_failure(self, call: ToolCall, output: ToolOutput) -> _Stop | None:
        try:
            same = json.dumps(json.loads(call.arguments), sort_keys=True)
        except ValueError:
            same = call.arguments
        key = (call.name, same)
        self.failures[key] = self.failures.get(key, 0) + 1
        if self.failures[key] < MAX_SAME_ERROR:
            return None
        text = (
            f"Tôi thử một việc {MAX_SAME_ERROR} lần đều không được nên dừng lại: {output.summary}"
        )
        return _Stop(
            "needs_engineer", self._progress(text + " Bạn muốn tôi làm thế nào?"), output.code
        )

    def _progress(self, text: str) -> str:
        return text + (" Đã làm trong lượt này: " + "; ".join(self.done) + "." if self.done else "")

    # --- cuối lượt ----------------------------------------------------------------------------

    async def _settle(self) -> None:
        """Nộp phiên còn mở và cập nhật giai đoạn cũ. Lỗi ở đây không được che kết quả của lượt."""
        if self.toolbox is None or not (self.toolbox.changed or self.toolbox.open_sessions):
            return
        try:
            await asyncio.to_thread(self.toolbox.close_sessions)
            if self.turn.cancel.is_set():
                return  # kỹ sư muốn dừng: để nút Cập nhật cho kỹ sư
            result = await asyncio.to_thread(self.toolbox.recompute)
        except Exception as error:  # noqa: BLE001
            log.warning("agent settle failed", extra={"error_type": type(error).__name__})
            return
        if result is not None:
            await self._emit(
                "recomputed",
                result=result.get("result"),
                message=result.get("message"),
                changes=result.get("changes"),
            )

    async def _record(self, message: ChatMessage) -> None:
        self.messages.append(message)
        await self.recorder.message(message)
        if message.role == "assistant" and message.content:
            await self._emit("message", text=message.content)

    async def _emit(self, kind: Any, **payload: Any) -> None:
        await self.recorder.event(AgentEvent(type=kind, payload=payload))
