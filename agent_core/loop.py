"""Vòng lặp một lượt của agent (docs/agent-flow.md §6.2).

Lõi chỉ thấy ``HostTools``. Duyệt cuối, ghi IFC, xuất nằm ở ``Orchestrator`` mà package này không được import.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from agent_core.budget import TokenBudget
from agent_core.context import (
    ASK_AGAIN,
    BUTTONS_TEXT,
    CARDS_TEXT,
    FAKED_TEXT,
    FAKED_TOLD,
    FOUND_TEXT,
    NO_PICTURE,
    NUDGE,
    REVIEW_LOOK_TEXT,
    REVIEW_TEXT,
    ROOM_TEXT,
    STALE_PICTURE,
    WRITTEN_CALL_TEXT,
    asks,
    compact,
    is_nudge,
    own_words,
    situation,
    system_prompt,
    with_question,
    writes_call,
)
from agent_core.new_warnings import NewWarnings, named_in_reviews
from agent_core.providers.base import (
    ChatProvider,
    ChatRequest,
    Finished,
    ProviderError,
    TextDelta,
    ToolCallDelta,
    ToolCallReady,
    UsageReport,
)
from agent_core.repairs import MAX_REPAIRS, STAGE_TEXT, NewErrors
from agent_core.tools import (
    ASK_ENGINEER,
    ASK_SCHEMA,
    MAX_RESULT_CHARS,
    STAGES,
    Toolbox,
    ToolOutput,
    effect_of,
    fail,
    read_question,
    reviewed_versions,
    unclosed_sessions,
)
from agent_core.trace import Scrubber, Trace
from contracts.agent import (
    AgentEvent,
    ChatMessage,
    EngineerQuestion,
    RoomPicture,
    TokenUsage,
    ToolCall,
    TurnOutcome,
    TurnStatus,
)
from contracts.common import ErrorCode
from workflow.host_tools import ROOM_VIEW, HostTools

log = logging.getLogger(__name__)

MAX_ROUNDS = 16
MAX_SAME_ERROR = 3
MAX_FAILED_IN_ROW = 6  # các việc khác nhau, nhưng không việc nào được
MAX_SAME_READ = 3  # đọc đúng một thứ, bản nháp không đổi
MAX_CALLS_PER_ROUND = 8
MOVE_TOOL = "placement_modify_draft"
WANTS_PROPOSAL = re.compile(r"đề xuất|gợi ý|cải thiện", re.IGNORECASE)
MAX_ROUND_CHARS = 24_000  # tổng kết quả tool của một vòng
MIN_RESULT_CHARS = 3_000  # lời gọi cuối vòng vẫn còn chừng này
MAX_ATTEMPTS = 3  # một lần gọi model, kể cả lần đầu
RETRY_DELAY_S = 2.0
RATE_DELAY_S = 20.0  # giới hạn theo phút: hai lần chờ cộng lại đủ một phút
MAX_RATE_DELAY_S = 60.0
PROGRESS_EVERY_S = 15.0
CALL_DELTA_CHARS = 40  # gộp các mẩu tham số tool cho đỡ dày sự kiện
CHANGES_READ = 20
RESUME_TEXT = "Kỹ sư bấm Tiếp tục. Lượt trước dừng giữa chừng: đọc lại tình trạng rồi làm nốt việc kỹ sư đã yêu cầu."
DRAWN_STAGES = ("devices", "panels", "routing")  # bản nháp có mặt trên ảnh phòng
NO_IMAGES_TEXT = (
    "Model đang dùng không nhận ảnh nên tôi làm bằng số liệu chữ, không nhìn được mặt bằng."
)
RUNS_ENGINE = frozenset({"stage_start", "stage_continue"})

ASKED = "Đã hiện câu hỏi và các nút cho kỹ sư. Kỹ sư trả lời bằng tin nhắn kế tiếp."
# Code tự hỏi khi model thử mãi không được.
STUCK = EngineerQuestion(
    question="Bạn muốn tôi làm thế nào?", options=["Thử cách khác", "Bỏ qua việc này"]
)

SAME_READ_TEXT = (
    f"Đã đọc đúng nội dung này {MAX_SAME_READ} lần mà bản nháp không đổi. Trả lời kỹ sư bằng những gì đã "
    "biết, hoặc hỏi kỹ sư chỗ chưa rõ."
)
FILTERED_TEXT = "Nhà cung cấp model chặn câu trả lời này theo bộ lọc nội dung của họ. Bạn thử nói lại theo cách khác."
CUT_CALL_TEXT = (
    "Lời gọi bị cắt giữa chừng vì quá dài nên không chạy. Gọi lại với ít thao tác hơn, "
    "chia thành nhiều lần."
)

MESSAGES: dict[str, str] = {
    ErrorCode.LLM_QUOTA_EXHAUSTED: "Nhà cung cấp model báo đã hết hạn mức. Bản nháp vẫn còn nguyên; bạn vẫn sửa, "
    "tính lại và duyệt được trên Workbench.",
    ErrorCode.LLM_RATE_LIMITED: "Nhà cung cấp model báo gọi quá nhanh hoặc vượt hạn mức, chờ rồi thử lại vẫn "
    "vậy. Đợi khoảng một phút rồi bấm Tiếp tục; vẫn lỗi thì xem hạn mức ở trang quản lý của nhà cung cấp.",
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
    lost: asyncio.Event = field(default_factory=asyncio.Event)  # mất giữ chỗ: không ghi gì nữa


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
        self.images_refused = False  # model đã từ chối ảnh: không thử lại ở các lượt sau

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


def _same(call: ToolCall) -> str:
    """Tham số ở dạng so sánh được, không phụ thuộc thứ tự khóa."""
    try:
        return json.dumps(json.loads(call.arguments), sort_keys=True)
    except ValueError:
        return call.arguments


def _trouble(result: dict[str, Any]) -> str:
    why = str(result.get("message") or "").strip()
    return (
        "Các giai đoạn sau chưa được cập nhật theo thay đổi vừa rồi"
        + (f" ({why.rstrip('.')})" if why else "")
        + ". Bản nháp đã sửa vẫn còn; bấm Cập nhật trên Workbench để thử lại."
    )


def _question(calls: Sequence[ToolCall]) -> EngineerQuestion | None:
    """Câu hỏi kết thúc lượt: ``ask_engineer`` hợp lệ và đứng một mình."""
    if len(calls) != 1 or calls[0].name != ASK_ENGINEER:
        return None
    found = read_question(calls[0])
    return found if isinstance(found, EngineerQuestion) else None


def _retry_delay(error: ProviderError, attempt: int) -> float:
    if error.code != ErrorCode.LLM_RATE_LIMITED:
        return RETRY_DELAY_S * attempt
    return min(error.retry_after_s or RATE_DELAY_S * attempt, MAX_RATE_DELAY_S)


def _without_images(message: ChatMessage) -> ChatMessage:
    if not message.images:
        return message
    kept = NO_PICTURE if message.content == ROOM_TEXT else message.content
    return message.model_copy(update={"images": [], "content": kept})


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
        self.failed_in_row = 0
        self.reads: dict[tuple[str, str], int] = {}  # đọc thành công, tính từ lần ghi gần nhất
        self.rounds = self.calls = 0
        self.stage = "questionnaire"
        self.context = ""
        self.rooms: dict[str, Any] | None = None  # IFC không đổi trong lượt nên chỉ đọc một lần
        # có ghi hoặc xung đột version: tình trạng phải đọc lại trước vòng sau
        self.outdated = False
        self.new_errors = NewErrors()
        self.checked = False  # danh sách lỗi mới khớp với bản nháp hiện tại
        self.repairs = 0  # số lần đã gửi lỗi mới cho model sửa
        self.asked = False  # đã gửi lỗi mới, model chưa ghi gì từ đó
        self.new_warnings: NewWarnings | None = None  # mốc lấy ngay trước lần ghi đầu tiên
        self.trouble = ""  # cập nhật cuối lượt không xong: phải nói với kỹ sư
        self.versions: dict[str, int] = {}  # bản nháp hiện tại, để biết ảnh nào đã cũ
        self.pictures: dict[str, tuple[dict[str, int], str]] = {}  # phòng → (version, data URL)
        self.blocked: dict[str, dict[str, Any]] = {}  # ổ cắm server thấy vướng mà chưa có thẻ
        self.outlets: dict[str, int] = {}  # phòng đã xem → số ổ cắm server kiểm, không ổ nào vướng
        self.carded = False  # đã nhắc tạo thẻ
        self.no_images = ""  # câu báo khi model vừa từ chối ảnh
        self.toolbox: Toolbox | None = None
        # lượt do nút bấm mở, hoặc có chạy engine, thì phải rà xong mới báo kỹ sư
        self.must_review = _needs_review(turn.history)
        self.faked = False  # đã nhắc model đừng tự viết ra kết quả hay lời gọi tool
        self.reminded = False  # lời nhắc rà và cập nhật hỏng, chung một lần

    async def go(self) -> TurnOutcome:
        try:
            await self._prepare()
            text = await self._converse()
            outcome = self._outcome("done", text)
        except _Stop as stop:
            # kỹ sư muốn dừng: để nút Cập nhật cho kỹ sư
            await self._settle(recompute=stop.status != "cancelled")
            warned = "" if stop.status == "cancelled" else await self._warned()
            told = (stop.text, self.no_images, self.new_errors.for_engineer(), self.trouble, warned)
            text = " ".join(filter(None, told))
            outcome = self._outcome(stop.status, text, stop.code)
            ask = STUCK if stop.status == "needs_engineer" else None
            await self._record(ChatMessage(role="assistant", content=text, ask=ask))
        except BaseException as error:
            # Server tắt hoặc lỗi chương trình: chỉ đóng phiên. Mất giữ chỗ: tiến trình khác đang làm tiếp
            # hội thoại này nên không ghi gì nữa.
            if getattr(error, "code", None) != ErrorCode.AGENT_TURN_LOST:
                await self._settle(recompute=False)
            raise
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
        if self.loop.images_refused:
            self.toolbox.pictures = False
        # lượt trước bị ngắt khi phiên còn mở: lượt này nhận lại, cuối lượt sẽ nộp
        opened = set(overview.get("open_sessions") or [])
        self.toolbox.open_sessions |= unclosed_sessions(self.messages) & opened
        await self._check_errors()

    async def _refresh(self) -> dict[str, Any]:
        """Đọc lại tình trạng: version, giai đoạn đang làm và việc kỹ sư vừa sửa."""
        overview = await asyncio.to_thread(self.loop.host.overview, self.turn.project_id)
        stage = str(overview.get("current_stage") or "questionnaire")
        if self.toolbox is not None and stage != self.stage:
            self.toolbox.focus(stage)
        self.stage = stage
        self.versions = {
            s["stage"]: int(s["version"])
            for s in overview.get("stages") or []
            if s["stage"] in DRAWN_STAGES and s["version"] is not None
        }
        if self.rooms is None:
            self.rooms = await asyncio.to_thread(self.loop.host.room_list, self.turn.project_id)
        changes = await asyncio.to_thread(self._engineer_changes)
        self.context = situation(overview, changes, self.rooms)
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
            first = not self.calls  # chưa gọi tool nào: phải gọi rồi mới được trả lời (§6.13)
            request = ChatRequest(
                system=system_prompt(*self.toolbox.stages, pictures=self.toolbox.pictures),
                messages=await self._with_pictures(self._with_context(compact(self.messages))),
                tools=self.toolbox.first_schemas() if first else self.toolbox.schemas(),
                must_call=first,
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
            if not self.budget.turn_allows(request):
                raise _Stop(
                    "limit",
                    self._progress(
                        f"Lượt này đã dùng {self.budget.turn_used:,} token, gần trần "
                        f"{self.budget.turn_limit:,} mỗi lượt nên tôi dừng. Bấm Tiếp tục để tôi làm nốt."
                    ),
                )
            self.rounds += 1
            reply = await self._ask(request)
            if reply.reason == "content_filter":
                raise _Stop("error", self._progress(FILTERED_TEXT), ErrorCode.LLM_BAD_REQUEST)
            question = _question(reply.calls)
            finishing = not reply.calls or question is not None
            words = own_words(reply.text)
            if words != reply.text:
                await self._emit("text_dropped")  # chữ đã chảy ra màn hình nhưng không có thật
                if finishing and not reply.cut and not self.faked:
                    self.faked = True
                    await self._nudge(WRITTEN_CALL_TEXT if writes_call(reply.text) else FAKED_TEXT)
                    continue
                if finishing and (not self.calls or not words):
                    words = f"{words}\n\n{FAKED_TOLD}".strip()
                reply.text = words
            if first and not finishing and reply.text:
                await self._emit("text_dropped")  # viết trước khi đọc dữ liệu nên chỉ là đoán
                reply.text = ""
            if question is not None:
                reply.text = with_question(reply.text, question.question)
            await self._say(reply, question)
            if finishing:
                # Cập nhật các giai đoạn sau trước khi coi câu trả lời là xong, để model kịp nói đúng kết quả.
                await self._settle(answering=True)
                if self._may_repair():
                    self.repairs += 1
                    self.asked = True
                    guides = await asyncio.to_thread(
                        self.loop.host.issue_guides, self.new_errors.codes()
                    )
                    text = self.new_errors.for_model(self.repairs, guides)
                    again = f"\n{ASK_AGAIN}" if question is not None else ""
                    await self._nudge(f"{NUDGE} {text}{again}")
                    continue
                missing = await self._review_missing()
                if not self.reminded and (self.trouble or missing):
                    self.reminded = True
                    parts = [f"{NUDGE} {self.trouble}"] if self.trouble else []
                    parts += [REVIEW_TEXT] * missing
                    parts += [REVIEW_LOOK_TEXT] * (missing and self.toolbox.pictures)
                    parts += [ASK_AGAIN] * (question is not None)
                    await self._nudge("\n".join(parts))
                    continue
                due = "" if self.carded else await self._cards_due()
                if due:
                    self.carded = True
                    self.toolbox.open_stage("devices")
                    await self._nudge(f"{due}\n{ASK_AGAIN}" if question is not None else due)
                    continue
                text = reply.text
                if missing:
                    text += "\n\n" + await self._own_up()
                if told := await self._make_card():
                    text += "\n\n" + told
                if question is None and asks(reply.text):
                    await self._add_buttons()
                warned = await self._warned()
                told_last = (self.no_images, self.new_errors.for_engineer(), self.trouble, warned)
                for told in filter(None, told_last):
                    await self._record(ChatMessage(role="assistant", content=told))
                    text += "\n\n" + told
                return text
            await self._run_calls(reply.calls, cut=reply.cut)
            self._note_blocked(reply.calls)
            await self._show_rooms(reply.calls)

    async def _say(self, reply: _Reply, question: EngineerQuestion | None) -> None:
        await self._record(
            ChatMessage(role="assistant", content=reply.text, tool_calls=reply.calls, ask=question)
        )
        if (
            question is not None
        ):  # lời gọi vẫn nằm trong lịch sử, để model thấy mình đã hỏi bằng tool
            shown = ToolOutput(True, ASKED, "đã hỏi kỹ sư")
            await self._record(self._tool_message(reply.calls[0], shown))

    def _note_blocked(self, calls: Sequence[ToolCall]) -> None:
        """Nhớ ổ cắm ``room_view`` báo vướng; ổ đã được dời hoặc đã có thẻ thì thôi."""
        results = {m.tool_call_id: m for m in self.messages if m.role == "tool" and m.ok}
        for call in calls:
            message = results.get(call.call_id)
            if message is None:
                continue
            if call.name == ROOM_VIEW:
                data = json.loads(message.content).get("data") or {}
                found = data.get("outlet_check") or {}
                if found.get("checked") and not found.get("problems"):
                    self.outlets[str(data.get("space_id"))] = int(found["checked"])
                for row in found.get("problems") or []:
                    if isinstance(row, dict) and row.get("move_to_m"):
                        self.blocked[str(row["entity_id"])] = row
            elif call.name == MOVE_TOOL:
                for operation in json.loads(call.arguments).get("operations") or []:
                    self.blocked.pop(str(operation.get("entity_id")), None)
        if self.blocked and self.toolbox is not None:
            self.toolbox.open_stage("devices")  # để model tạo thẻ được ngay ở bước sau

    async def _cards_due(self) -> str:
        """Lời nhắc khi kỹ sư hỏi về bố trí mà lượt này chỉ có nhận xét, chưa có thẻ hay lần sửa nào."""
        assert self.toolbox is not None
        speaking = self.toolbox.speaking
        if speaking is None:
            return ""
        done = {effect_of(m) for m in self.messages[len(self.turn.history) :] if m.role == "tool"}
        looked = "room" in done or WANTS_PROPOSAL.search(speaking.content) is not None
        if not (self.blocked or (looked and not done & {"card", "edit"})):
            return ""
        if not await self._cards_on():
            return ""
        if not self.blocked:
            return CARDS_TEXT
        listed = json.dumps(self._moves(), ensure_ascii=False)
        return f"{CARDS_TEXT}\n{FOUND_TEXT}\n{listed}"

    async def _cards_on(self) -> bool:
        return await asyncio.to_thread(
            self.loop.host.edits_as_cards, self.turn.project_id, "devices"
        )

    def _moves(self) -> list[dict[str, Any]]:
        return [
            {
                "op": "set",
                "entity_type": "device",
                "entity_id": key,
                "path": "form",
                "value": row["move_to_m"],
                "reason": f"{row['name']} {row['problem']}",
            }
            for key, row in self.blocked.items()
        ]

    async def _make_card(self) -> str:
        """Đã nhắc mà model vẫn không tạo thẻ cho ổ cắm server thấy vướng: code gọi tool đó thay. An toàn vì
        chỉ là thẻ: bản nháp không đổi tới khi kỹ sư bấm Đồng ý."""
        if not self.carded or self.turn.cancel.is_set():
            return ""
        if not self.blocked:
            return await self._say_clear()
        if "devices" not in self.versions or not await self._cards_on():
            return ""
        assert self.toolbox is not None
        self.toolbox.open_stage("devices")
        names = ", ".join(str(row["name"]) for row in self.blocked.values())
        arguments = {"expected_version": self.versions["devices"], "operations": self._moves()}
        call = ToolCall(
            call_id=f"card-{uuid.uuid4().hex[:12]}",
            name=MOVE_TOOL,
            arguments=json.dumps(arguments, ensure_ascii=False),
        )
        await self._record(ChatMessage(role="assistant", content="", tool_calls=[call]))
        await self._run_calls([call])
        result = self.messages[-1]
        if result.ok:
            told = f"Đã đưa thẻ dời {names}. Bạn xem vị trí cũ và mới rồi bấm Đồng ý trên thẻ thì mới sửa."
        else:
            told = f"{names} đang bị vướng nhưng chưa tạo được thẻ: {result.summary}"
        await self._record(ChatMessage(role="assistant", content=told))
        return told

    async def _say_clear(self) -> str:
        """Model vẫn không tạo thẻ và server không thấy ổ nào vướng: nói kết quả kiểm, để nhận xét chung chung
        từ ảnh không bị hiểu là vấn đề có thật."""
        done = {effect_of(m) for m in self.messages[len(self.turn.history) :] if m.role == "tool"}
        if not self.outlets or done & {"card", "edit"}:
            return ""
        told = (
            f"Kết quả kiểm bằng hình học: {sum(self.outlets.values())} ổ cắm ở {len(self.outlets)} phòng vừa "
            "xem không vướng cửa, nội thất hay vùng ướt, nên không có thẻ dời ổ cắm."
        )
        await self._record(ChatMessage(role="assistant", content=told))
        return told

    async def _add_buttons(self) -> None:
        """Model hỏi kỹ sư mà quên đưa nút: xin nút đúng một lần. Câu trả lời đã xong và đã lưu, nên bước
        này hỏng thì thôi, không làm hỏng lượt."""
        if self.rounds >= self.loop._max_rounds or self.turn.cancel.is_set():
            return
        assert self.toolbox is not None
        nudge = ChatMessage(role="user", origin="event", content=BUTTONS_TEXT)
        request = ChatRequest(
            system=system_prompt(*self.toolbox.stages, pictures=self.toolbox.pictures),
            messages=await self._with_pictures(
                self._with_context(compact([*self.messages, nudge]))
            ),
            tools=[ASK_SCHEMA],
        )
        if not self.budget.allows(request) or not self.budget.turn_allows(request):
            return
        self.rounds += 1
        try:
            reply = await self._ask(request, keep_partial=False)
        except _Stop:
            await self._emit("text_dropped")
            return
        await self._emit("text_dropped")  # chỉ lấy nút, không lấy chữ
        question = _question(reply.calls)
        if question is None:
            return
        await self._nudge(BUTTONS_TEXT)
        await self._say(_Reply(calls=reply.calls), question)

    def _may_repair(self) -> bool:
        """Còn lỗi mới và còn lượt sửa. Đã gửi mà model không ghi gì là nó chọn báo kỹ sư."""
        return (
            self.checked and bool(self.new_errors) and not self.asked and self.repairs < MAX_REPAIRS
        )

    async def _nudge(self, text: str) -> None:
        await self._record(ChatMessage(role="user", origin="event", content=text))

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

    async def _show_rooms(self, calls: Sequence[ToolCall]) -> None:
        """Ảnh của các phòng vừa hỏi, sau khi mọi kết quả tool của vòng đã ghi: xen vào giữa thì cặp gọi/kết
        quả bị tách. Chỉ lưu tham chiếu."""
        asked = {c.call_id for c in calls if c.name == ROOM_VIEW}
        for message in [m for m in self.messages[-len(calls) :] if m.tool_call_id in asked]:
            if not message.ok:
                continue
            data = json.loads(message.content).get("data")
            if not isinstance(data, dict) or "versions" not in data:
                continue  # kết quả bị cắt cụt: không có bảng số thì ảnh vô nghĩa
            room = RoomPicture(space_id=data["space_id"], versions=data["versions"])
            self.versions = dict(room.versions)  # vừa đọc: mới hơn lần đọc tình trạng
            await self._record(
                ChatMessage(role="user", origin="event", content=ROOM_TEXT, room=room)
            )

    async def _with_pictures(self, messages: list[ChatMessage]) -> list[ChatMessage]:
        """Vẽ ảnh vào các tin nhắn có tham chiếu phòng. Bản nháp đã đổi thì ảnh cũ không được gửi như ảnh
        hiện tại."""
        shown = []
        for message in messages:
            if message.room is not None:
                url = None if self.loop.images_refused else await self._picture(message.room)
                without = NO_PICTURE if self.loop.images_refused else STALE_PICTURE
                message = message.model_copy(
                    update={"room": None}
                    | ({"content": without} if url is None else {"images": [url]})
                )
            shown.append(message)
        return shown

    async def _picture(self, room: RoomPicture) -> str | None:
        if room.versions != self.versions:
            return None
        drawn = self.pictures.get(room.space_id)
        if drawn is None or drawn[0] != room.versions:
            try:
                png, versions = await asyncio.to_thread(
                    self.loop.host.room_image, self.turn.project_id, room.space_id
                )
            except Exception as error:  # noqa: BLE001 — thiếu ảnh thì vẫn còn số liệu chữ
                log.warning("room not drawn", extra={"error_type": type(error).__name__})
                return None
            url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
            drawn = self.pictures[room.space_id] = (versions, url)
        return drawn[1] if drawn[0] == room.versions else None

    async def _ask(self, request: ChatRequest, *, keep_partial: bool = True) -> _Reply:
        """``keep_partial``: chữ viết dở của lần gọi hỏng được lưu vào hội thoại."""
        pictured = any(m.images for m in request.messages)
        for attempt in range(1, MAX_ATTEMPTS + 1):
            reply = _Reply()
            started = time.perf_counter()
            error: ProviderError | None = None
            stopped = False
            await self._emit(
                "model_start",
                input_tokens=self.budget.estimate_input(request),
                turn_used=self.budget.turn_used,
                estimated=self.budget.turn_estimated,
            )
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
                if reply.text and keep_partial:
                    await self._record(ChatMessage(role="assistant", content=reply.text + " […]"))
                raise _Stop("cancelled", self._progress("Đã dừng theo yêu cầu."))
            if error is None:
                if pictured and not any(m.images for m in request.messages):
                    self._refuse_images()
                return reply
            if error.code == ErrorCode.LLM_BAD_REQUEST and request.must_call:
                # có thể vì nhà cung cấp không nhận tool_choice="required": thử lại, không ép
                request = replace(request, must_call=False)
                if attempt < MAX_ATTEMPTS:
                    continue
            elif error.code == ErrorCode.LLM_BAD_REQUEST and any(
                m.images for m in request.messages
            ):
                # có thể vì ảnh: thử lại đúng yêu cầu đó, chỉ bỏ ảnh. Được thì đúng là vì ảnh.
                request = replace(request, messages=[_without_images(m) for m in request.messages])
                if attempt < MAX_ATTEMPTS:
                    continue
            log.warning("llm call failed", extra={"error_code": str(error.code)})
            if not error.retryable or attempt == MAX_ATTEMPTS:
                if reply.text and keep_partial:
                    await self._record(ChatMessage(role="assistant", content=reply.text + " […]"))
                raise _Stop("error", self._progress(MESSAGES[error.code]), error.code)
            wait_s = _retry_delay(error, attempt)
            await self._emit("retrying", code=str(error.code), wait_s=round(wait_s))
            await self._pause(wait_s)
        raise AssertionError("unreachable")  # pragma: no cover

    def _refuse_images(self) -> None:
        self.loop.images_refused = True
        self.no_images = NO_IMAGES_TEXT
        if self.toolbox is not None:
            self.toolbox.pictures = False

    async def _pause(self, seconds: float) -> None:
        """Chờ rồi gọi lại; nút Dừng có tác dụng ngay cả khi đang chờ."""
        waiting = asyncio.ensure_future(self.loop._sleep(seconds))
        stopping = asyncio.create_task(self.turn.cancel.wait())
        try:
            await asyncio.wait({waiting, stopping}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (waiting, stopping):
                task.cancel()
            await asyncio.gather(waiting, stopping, return_exceptions=True)
        if self.turn.cancel.is_set():
            raise _Stop("cancelled", self._progress("Đã dừng theo yêu cầu."))

    async def _stream(self, request: ChatRequest, reply: _Reply) -> bool:
        """Đọc dòng trả lời; ``True`` khi kỹ sư bấm Dừng giữa chừng."""

        async def read() -> None:
            composed = 0
            async for event in self.loop.provider.complete(request):
                if isinstance(event, TextDelta):
                    reply.text += event.text
                    await self._emit("text_delta", text=event.text)
                elif isinstance(event, ToolCallDelta):
                    composed += event.chars
                    if composed >= CALL_DELTA_CHARS:
                        await self._emit("call_delta", chars=composed)
                        composed = 0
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
            estimated=self.budget.turn_estimated,
            turn_used=self.budget.turn_used,
            warning=self.budget.crossed_warning(),
        )

    # --- tool ---------------------------------------------------------------------------------

    async def _run_calls(self, calls: Sequence[ToolCall], *, cut: bool = False) -> None:
        """Chạy tuần tự. Dừng giữa chừng thì lời gọi chưa chạy vẫn có kết quả, để lịch sử không bị hỏng."""
        assert self.toolbox is not None
        stop: _Stop | None = None
        room = MAX_ROUND_CHARS
        for order, call in enumerate(calls):
            if stop is None and self.turn.cancel.is_set():
                stop = _Stop("cancelled", self._progress("Đã dừng theo yêu cầu."))
            if stop is not None or order >= MAX_CALLS_PER_ROUND:
                skipped = "Chưa chạy: lượt đã dừng." if stop else "Chưa chạy: quá nhiều lời gọi."
                await self._record(self._tool_message(call, ToolOutput(False, skipped, skipped)))
                continue
            # chỉ lời gọi cuối có thể dở dang; các lời gọi trước đã nhận đủ
            broken = cut and order == len(calls) - 1 and not _complete(call)
            self.toolbox.room = max(MIN_RESULT_CHARS, min(MAX_RESULT_CHARS, room))
            stop = await self._run_call(call, broken=broken)
            room -= len(self.messages[-1].content)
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
        refused = CUT_CALL_TEXT if broken else SAME_READ_TEXT if self._read_enough(call) else None
        if refused is None and self.toolbox.is_write(call.name):
            await self._watch_warnings()
        working = asyncio.create_task(
            asyncio.to_thread(self.toolbox.run, call)
            if refused is None
            else asyncio.to_thread(fail, ErrorCode.INVALID_TOOL_CALL, refused)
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
            self.failed_in_row = 0
            if call.name in RUNS_ENGINE:
                self.must_review = True
            if not self.toolbox.is_write(call.name):
                key = (call.name, _same(call))
                self.reads[key] = self.reads.get(key, 0) + 1
            else:
                self.reads.clear()  # bản nháp đã đổi: đọc lại là đúng
                self.done.append(f"{call.name} ({output.summary})")
            return None
        return self._count_failure(call, output)

    def _read_enough(self, call: ToolCall) -> bool:
        return self.reads.get((call.name, _same(call)), 0) >= MAX_SAME_READ

    def _count_failure(self, call: ToolCall, output: ToolOutput) -> _Stop | None:
        key = (call.name, _same(call))
        self.failures[key] = self.failures.get(key, 0) + 1
        self.failed_in_row += 1
        if self.failures[key] < MAX_SAME_ERROR and self.failed_in_row < MAX_FAILED_IN_ROW:
            return None
        tried = (
            f"Tôi thử một việc {MAX_SAME_ERROR} lần"
            if self.failures[key] >= MAX_SAME_ERROR
            else f"{self.failed_in_row} việc liên tiếp"
        )
        text = f"{tried} đều không được nên dừng lại: {output.summary}"
        return _Stop(
            "needs_engineer", self._progress(text + " Bạn muốn tôi làm thế nào?"), output.code
        )

    def _progress(self, text: str) -> str:
        return text + (" Đã làm trong lượt này: " + "; ".join(self.done) + "." if self.done else "")

    # --- cuối lượt ----------------------------------------------------------------------------

    async def _settle(self, *, recompute: bool = True, answering: bool = False) -> None:
        """Nộp phiên còn mở, cập nhật giai đoạn cũ, rồi xem lượt này có gây lỗi mới không.

        Không xong thì ``self.trouble`` giữ lời báo, còn lỗi thì ở ``self.new_errors``: code tự nói với
        kỹ sư khi lượt kết thúc. ``answering``: model vừa trả lời xong nên còn nhắc được."""
        toolbox = self.toolbox
        if toolbox is None or not (toolbox.changed or toolbox.open_sessions):
            return
        if self.turn.lost.is_set():
            self.trouble = ""
            return
        self.outdated = True
        self.trouble = ""
        self.checked = False
        if toolbox.changed:
            self.asked = False
        try:
            await asyncio.to_thread(toolbox.close_sessions)
            if not recompute or self.turn.cancel.is_set():
                return
            result = await asyncio.to_thread(toolbox.recompute)
        except Exception as error:  # noqa: BLE001 — lỗi ở đây không được che kết quả của lượt
            log.warning("agent settle failed", extra={"error_type": type(error).__name__})
            result = {"result": "failed"}
        toolbox.changed = False
        if result is not None and result.get("result") not in ("updated", "current"):
            self.trouble = _trouble(result)
        else:
            try:
                await self._check_errors()
            except Exception as error:  # noqa: BLE001
                log.warning("agent errors not read", extra={"error_type": type(error).__name__})
        found = self.new_errors.summary() if self.checked else ""
        if result is None and not found:
            return
        result = result or {"result": "current"}
        await self._emit(
            "recomputed",
            result=result.get("result"),
            message=result.get("message"),
            changes=result.get("changes"),
            new_errors=found or None,
            reviewing=answering
            and (self._may_repair() or bool(self.trouble and not self.reminded)),
        )

    async def _check_errors(self) -> None:
        self.new_errors.check(
            await asyncio.to_thread(self.loop.host.draft_errors, self.turn.project_id)
        )
        self.checked = True
        if self.new_errors:
            try:
                self.new_errors.labels = await asyncio.to_thread(
                    self.loop.host.entity_labels, self.turn.project_id
                )
            except Exception as error:  # noqa: BLE001 — thiếu tên thì vẫn còn id và nội dung lỗi
                log.warning("agent labels not read", extra={"error_type": type(error).__name__})

    async def _read_warnings(self, watched: NewWarnings) -> bool:
        try:
            watched.check(
                await asyncio.to_thread(self.loop.host.draft_warnings, self.turn.project_id)
            )
        except Exception as error:  # noqa: BLE001 — thiếu lời báo này không được làm hỏng lượt
            log.warning("agent warnings not read", extra={"error_type": type(error).__name__})
            return False
        return True

    async def _watch_warnings(self) -> None:
        """Lấy mốc cảnh báo. Lượt chỉ đọc thì không phải đo gì."""
        if self.new_warnings is None:
            watched = NewWarnings()
            if await self._read_warnings(watched):
                self.new_warnings = watched

    async def _warned(self) -> str:
        """Câu báo cảnh báo mới (M56). Chỉ so được khi bản nháp đã tính lại xong."""
        if self.new_warnings is None or not self.checked or self.trouble:
            return ""
        if not await self._read_warnings(self.new_warnings):
            return ""
        named = named_in_reviews(self.messages[len(self.turn.history) :])
        if not self.new_warnings.for_engineer(named, {}):
            return ""
        try:
            labels = await asyncio.to_thread(self.loop.host.entity_labels, self.turn.project_id)
        except Exception as error:  # noqa: BLE001 — thiếu tên thì vẫn còn nội dung cảnh báo
            log.warning("agent labels not read", extra={"error_type": type(error).__name__})
            labels = {}
        return self.new_warnings.for_engineer(named, labels)

    async def _record(self, message: ChatMessage) -> None:
        self.messages.append(message)
        await self.recorder.message(message)
        if message.role == "assistant" and message.content:
            await self._emit("message", text=message.content)

    async def _emit(self, kind: Any, **payload: Any) -> None:
        await self.recorder.event(AgentEvent(type=kind, payload=payload))
