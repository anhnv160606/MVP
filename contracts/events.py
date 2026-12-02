"""Sự kiện pipeline (docs/architecture.md §16.1): phát qua WebSocket và lưu ``pipeline_events``."""

from __future__ import annotations

from typing import Literal

from pydantic import JsonValue

from contracts.common import Contract

EventType = Literal[
    "phase",
    "stage_status",
    "message",
    "tool_start",
    "tool_result",
    "draft_saved",
    "artifact",
    "issue",
    "proposal",
    "error",
    "done",
]


class PipelineEvent(Contract):
    project_id: str
    run_id: str
    seq: int
    type: EventType
    payload: dict[str, JsonValue]
    created_at: str
