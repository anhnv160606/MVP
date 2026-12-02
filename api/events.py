"""Phát ``PipelineEvent`` thời gian thực tới WebSocket ``/projects/{id}/events`` (§16.1).

Bộ nhớ trong tiến trình (một workspace, một server). Nguồn đọc lại sau reload là
``pipeline_events``; bus chỉ đẩy sự kiện mới.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

QUEUE_SIZE = 1000


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def subscribe(self, project_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers.setdefault(project_id, set()).add(queue)
        return queue

    def unsubscribe(self, project_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        queues = self._subscribers.get(project_id)
        if queues is not None:
            queues.discard(queue)
            if not queues:
                self._subscribers.pop(project_id, None)

    def publish(self, event: Mapping[str, Any]) -> None:
        for queue in list(self._subscribers.get(str(event.get("project_id")), ())):
            if queue.full():  # client chậm: bỏ sự kiện cũ nhất, client đọc lại từ pipeline_events
                queue.get_nowait()
            queue.put_nowait(dict(event))
