"""Dựng lõi agent cho Workbench (docs/agent-flow.md §6.1, §8): khóa đọc từ settings, sự kiện ra WebSocket."""

from __future__ import annotations

from typing import Any

from pydantic import SecretStr

from agent_core.conversation import AgentRunner
from agent_core.loop import AgentLoop
from agent_core.providers.base import ChatProvider
from agent_core.providers.openai_compatible import OpenAICompatibleProvider
from agent_core.trace import Scrubber
from api.events import EventBus
from config.settings import Settings
from database.conversation_store import ConversationStore
from workflow.host_tools import HostTools
from workflow.runtime import PlacementBackend


def _provider(settings: Settings) -> ChatProvider | None:
    if not (settings.llm_base_url and settings.llm_api_key and settings.llm_model):
        return None
    return OpenAICompatibleProvider(
        str(settings.llm_base_url), settings.llm_api_key, settings.llm_model
    )


def build_agent(
    settings: Settings,
    backend: PlacementBackend,
    runtime: Any,
    bus: EventBus,
    provider: ChatProvider | None = None,
) -> AgentRunner | None:
    """``None`` khi chưa có khóa model: chat hiện cách cấu hình, phần còn lại của Workbench vẫn chạy."""
    provider = provider or _provider(settings)
    if provider is None:
        return None
    secrets = (settings.llm_api_key, settings.supabase_key, settings.api_token)
    scrubber = Scrubber([s.get_secret_value() for s in secrets if isinstance(s, SecretStr)])
    loop = AgentLoop(
        provider,
        HostTools(backend, settings, runtime=runtime, earlier_edits_as_cards=True),
        scrubber=scrubber,
    )

    def publish(project_id: str, event: dict[str, Any]) -> None:
        bus.publish({"type": "agent", "project_id": project_id, "payload": event})

    return AgentRunner(
        loop,
        ConversationStore(backend.client),
        token_limit=settings.agent_max_session_tokens,
        turn_token_limit=settings.agent_max_turn_tokens,
        model=settings.llm_model,
        publish=publish,
    )
