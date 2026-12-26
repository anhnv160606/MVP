"""Chạy lõi agent bằng LLM giả trên HostTools thật (M44). Không test nào gọi mạng."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import ifcopenshell
from fastapi.testclient import TestClient

from agent_core.budget import TokenBudget
from agent_core.loop import AgentLoop, Recorder, Turn
from agent_core.providers.scripted import ScriptedProvider, Step
from agent_core.trace import Scrubber, Trace
from api.app import create_app
from contracts.agent import AgentEvent, ChatMessage, TokenUsage, TurnOutcome
from tests.support.mcp_harness import SAMPLE_IFC, create_project, full_playbook_backend
from tests.support.mcp_harness import submit_survey as submit_answers
from workflow.host_tools import HostTools

FAKE_KEY = "khoa-gia-cua-vllm-123456"  # không giống mẫu sk-…, chỉ Scrubber mới che được


class Heard(Recorder):
    def __init__(self) -> None:
        self.messages: list[ChatMessage] = []
        self.events: list[AgentEvent] = []
        self.used: list[TokenUsage] = []

    async def message(self, message: ChatMessage) -> None:
        self.messages.append(message)

    async def event(self, event: AgentEvent) -> None:
        self.events.append(event)

    async def usage(self, usage: TokenUsage) -> None:
        self.used.append(usage)

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e.payload for e in self.events if e.type == kind]

    def results(self) -> list[tuple[str | None, dict[str, Any]]]:
        return [(m.tool_name, json.loads(m.content)) for m in self.messages if m.role == "tool"]


class Steps:
    def __init__(self) -> None:
        self.rows: list[tuple[str, dict[str, Any]]] = []

    def step(self, kind: str, content: dict[str, Any]) -> None:
        self.rows.append((kind, content))


def said(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=text, origin="engineer")


class World:
    """Một project có bản nháp thiết bị, kèm mọi thứ để chạy một lượt agent."""

    def __init__(self, settings: Any, backend: Any, project_id: str):
        self.settings, self.backend, self.project_id = settings, backend, project_id
        self.host = HostTools(backend, settings)
        self.trace = Steps()

    def api(self) -> TestClient:
        return TestClient(create_app(self.settings, backend=self.backend))

    def draft(self, stage: str = "devices") -> dict[str, Any]:
        found = self.backend.revisions.latest(self.project_id, stage)
        assert found is not None
        return dict(found)

    def turn(self, *history: ChatMessage, **changes: Any) -> Turn:
        budget = changes.pop("budget", None) or TokenBudget(200_000)
        return Turn(self.project_id, list(history), budget, **changes)

    def run(
        self, steps: list[Step] | Any, turn: Turn, heard: Heard | None = None, **options: Any
    ) -> tuple[TurnOutcome, Heard, Any]:
        provider = ScriptedProvider(steps) if isinstance(steps, list) else steps
        heard = heard or Heard()

        async def no_wait(_seconds: float) -> None: ...

        loop = AgentLoop(
            provider, self.host, **{"scrubber": Scrubber([FAKE_KEY]), "sleep": no_wait, **options}
        )
        outcome = asyncio.run(loop.run(turn, heard, Trace(self.trace, loop.scrubber)))
        return outcome, heard, provider


def ifc_with_room_name(path: Path, name: str) -> Path:
    model = ifcopenshell.open(str(SAMPLE_IFC))
    for space in model.by_type("IfcSpace"):
        space.LongName = name
        break
    model.write(str(path))
    return path


def devices_world(tmp_path: Path, room_name: str | None = None) -> World:
    settings, _client, backend = full_playbook_backend(tmp_path)
    ifc = SAMPLE_IFC
    if room_name is not None:
        ifc = ifc_with_room_name(tmp_path / "phong.ifc", room_name)
    project_id = create_project(settings, backend, ifc)
    world = World(settings, backend, project_id)
    with world.api() as api:
        submit_answers(api, project_id)
    for tool in (world.host.stage_start, world.host.stage_submit):
        result = tool(project_id, "devices")
        assert result.status == "ok", result.issues
    return world


def set_form(device_id: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "op": "set",
        "entity_type": "device",
        "entity_id": device_id,
        "path": "form",
        "value": value,
        "reason": "thử",
    }
