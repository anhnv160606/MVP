"""Lõi agent trong Workbench (docs/agent-flow.md §6): tin nhắn, lượt chạy, sự kiện, token."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from contracts.common import Contract

# engineer: lời kỹ sư gõ. event: việc kỹ sư làm bằng nút, hoặc dữ liệu do code ghi; không được trích
# làm request_quote. agent: chữ của model và kết quả tool.
MessageOrigin = Literal["engineer", "event", "agent"]
TurnStatus = Literal[
    "done",  # model trả lời xong
    "cancelled",  # kỹ sư bấm Dừng
    "budget",  # chạm trần token của hội thoại
    "limit",  # quá số vòng của một lượt
    "needs_engineer",  # cùng một lời gọi lỗi nhiều lần: dừng và hỏi
    "error",  # không gọi được model, hoặc lỗi chương trình
    "interrupted",  # server tắt giữa chừng: bấm Tiếp tục
]
ConversationStatus = Literal["idle", "running", "interrupted"]
AgentEventType = Literal[
    "model_start",  # bắt đầu một lần gọi model; input_tokens: ước tính
    "text_delta",
    "call_delta",  # model đang soạn lời gọi tool: chỉ có số ký tự, không có tham số dở dang
    "retrying",  # gọi model lỗi, sẽ gọi lại: bỏ phần chữ đã phát của lần hỏng
    "text_dropped",  # bỏ phần chữ đã phát của lần gọi này: model tự viết ra kết quả tool
    "message",
    "tool_start",
    "tool_progress",
    "tool_result",
    "usage",
    "recomputed",  # đã cập nhật giai đoạn cũ; new_errors: lỗi do lượt này, reviewing: model xem lại
    "finished",
]


class ToolCall(Contract):
    call_id: str
    name: str
    arguments: str  # JSON thô model gửi; có thể sai cú pháp


class RoomPicture(Contract):
    """Ảnh một phòng đã đưa cho model (M59): chỉ lưu tham chiếu, cần thì vẽ lại."""

    space_id: str
    versions: dict[str, int]  # version bản nháp của từng giai đoạn lúc vẽ


class EngineerQuestion(Contract):
    """Câu agent hỏi kỹ sư kèm các nút trả lời (M63). Bấm nút là gửi đúng chữ trên nút."""

    question: str = Field(min_length=1, max_length=500)
    options: list[str] = Field(min_length=1, max_length=4)


class ChatMessage(Contract):
    role: Literal["user", "assistant", "tool"]
    content: str = ""
    origin: MessageOrigin = "agent"
    message_id: str | None = None  # server cấp cho tin nhắn kỹ sư; ghi vào danh sách thay đổi
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None
    ok: bool | None = None  # vai tool: lời gọi thành công
    summary: str | None = None  # vai tool: một dòng thay cho kết quả khi rút gọn lịch sử
    images: list[str] = Field(default_factory=list)  # data URL, chỉ vai user, chỉ để hiểu bố cục
    ask: EngineerQuestion | None = None  # vai assistant: câu hỏi có nút trả lời
    room: RoomPicture | None = None  # lõi vẽ ảnh này vào images ngay trước khi gọi model


class TokenUsage(Contract):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)  # gồm cả token suy luận
    reasoning_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    estimated: bool = False  # API không trả usage: ước tính theo số ký tự

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


class AgentEvent(Contract):
    type: AgentEventType
    payload: dict[str, Any] = Field(default_factory=dict)


class TurnOutcome(Contract):
    status: TurnStatus
    text: str  # câu cuối cho kỹ sư, do model hoặc do code viết
    code: str | None = None
    rounds: int = 0
    tool_calls: int = 0
    used_tokens: int = 0  # cộng dồn cả hội thoại
    token_limit: int = 0
    # Riêng lượt này (M58); None: lượt lưu trước khi có các trường này
    turn_tokens: int | None = None
    tokens_estimated: bool = False  # có lần gọi mà API không trả số
    duration_s: float | None = None


class Conversation(Contract):
    conversation_id: str
    project_id: str
    status: ConversationStatus
    run_id: str | None = None
    cancel_requested: bool = False
    used_tokens: int = 0
    token_limit: int
    last_outcome: TurnOutcome | None = None
    last_finished_at: str | None = None
    created_at: str


class StoredMessage(Contract):
    seq: int
    created_at: str
    message: ChatMessage


class PromptPart(Contract):
    """Một đoạn chữ model nhận, cho tab Dev (M60). ``tokens`` là ước tính."""

    title: str
    text: str
    chars: int
    tokens: int


class PromptTool(Contract):
    name: str
    description: str
    parameters: dict[str, Any]
    chars: int  # cả schema
    tokens: int


class PromptView(Contract):
    stage: str
    stages: list[str]
    system: list[PromptPart]  # ghép lại là system prompt
    tools: list[PromptTool]
    reminders: list[PromptPart]  # lõi chỉ gửi khi cần
    guides: list[PromptPart]  # theo mã lỗi; chỉ gửi mã vừa phát sinh
    tokens_each_call: int  # system prompt và tool: phần cố định của mọi lần gọi
