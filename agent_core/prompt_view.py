"""Đúng những gì model nhận ở một giai đoạn, để đọc trong tab Dev (docs/agent-flow.md §6.10, M60).

Dựng bằng chính các hàm của vòng lặp, không chép lại chữ. Không có tình trạng project, lịch sử chat hay khóa.
"""

from __future__ import annotations

import json

from agent_core.budget import TokenBudget, estimate_tokens
from agent_core.context import (
    BUTTONS_TEXT,
    GENERAL_SKILL,
    REVIEW_LOOK_TEXT,
    REVIEW_TEXT,
    ROOM_TEXT,
    STAGE_SKILL,
    prompt_parts,
    system_prompt,
)
from agent_core.loop import CUT_CALL_TEXT, SAME_READ_TEXT
from agent_core.providers.base import ChatRequest
from agent_core.repairs import NewErrors
from agent_core.tools import STAGES, Toolbox
from contracts.agent import PromptPart, PromptTool, PromptView
from workflow.host_tools import HostTools

SAMPLE_ERROR = {"code": "MA_LOI", "message": "(ví dụ) nội dung lỗi mới của lượt"}


def _part(title: str, text: str) -> PromptPart:
    return PromptPart(title=title, text=text, chars=len(text), tokens=estimate_tokens(text))


def _repair_text(stage: str) -> str:
    """Lời nhắc sửa lỗi với một lỗi ví dụ; phần chữ quanh nó là chữ thật."""
    errors = NewErrors()
    errors.check({stage: []})
    errors.check({stage: [SAMPLE_ERROR]})
    return errors.for_model(1)


def prompt_view(host: HostTools, stage: str) -> PromptView:
    toolbox = Toolbox(host, "", stage)
    schemas = toolbox.schemas()
    tools = []
    for schema in schemas:
        size = json.dumps(schema, ensure_ascii=False)
        tools.append(PromptTool(**schema, chars=len(size), tokens=estimate_tokens(size)))
    reminders = [
        _part(
            "Nhắc rà bản nháp",
            f"{REVIEW_TEXT}\n{REVIEW_LOOK_TEXT}" if toolbox.pictures else REVIEW_TEXT,
        ),
        _part("Nhắc sửa lỗi mới (một lỗi ví dụ)", _repair_text(stage)),
        _part("Hỏi kỹ sư mà quên đưa nút", BUTTONS_TEXT),
        _part("Đọc lại một nội dung quá nhiều lần", SAME_READ_TEXT),
        _part("Lời gọi tool bị cắt", CUT_CALL_TEXT),
    ]
    if toolbox.pictures:
        reminders.append(_part("Đi kèm ảnh phòng", ROOM_TEXT))
    skills = [GENERAL_SKILL, *([STAGE_SKILL[stage]] if stage in STAGE_SKILL else [])]
    request = ChatRequest(
        system=system_prompt(*toolbox.stages, pictures=toolbox.pictures), messages=[], tools=schemas
    )
    return PromptView(
        stage=stage,
        stages=list(STAGES),
        system=[
            _part(name, text)
            for name, text in prompt_parts(*toolbox.stages, pictures=toolbox.pictures)
        ],
        tools=tools,
        reminders=reminders,
        guides=[_part(code, text) for code, text in host.skill_guides(skills).items()],
        tokens_each_call=TokenBudget(1).estimate_input(request),
    )
