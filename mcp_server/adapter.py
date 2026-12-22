"""Chuyển ``ToolRegistry`` thành tool MCP (docs/mcp-architecture.md §5).

- ``tools/list``: lấy đúng schema của registry (``ToolRegistry.schemas()``) làm ``inputSchema``; không
  sinh lại schema từ hàm vỏ nên hai bên không lệch nhau.
- ``tools/call``: ``ToolRegistry.execute()`` chạy trong thread (I/O Supabase, đọc IFC) và luôn trả
  ``ToolResult``. Kết quả MCP: ``structuredContent`` = ``ToolResult`` (giữ mã lỗi §8.5),
  ``content`` = một dòng tóm tắt + JSON của ``ToolResult`` (đặc tả MCP khuyên gửi kèm JSON cho
  client chỉ đọc ``content``), ``isError`` khi ``status == "error"``.
- Annotation chỉ là gợi ý cho host, không phải lớp bảo vệ (§5, §6).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Iterable
from typing import Any

import anyio.to_thread
import mcp_types as types

from mcp_server.apps import tool_meta
from tools.registry import ToolRegistry, is_forbidden_agent_tool

log = logging.getLogger(__name__)


def tool_annotations(read_only: bool) -> types.ToolAnnotations:
    """§5: tool đọc ``readOnlyHint=true``; tool ghi ``readOnlyHint=false, destructiveHint=false,
    openWorldHint=false``."""
    if read_only:
        return types.ToolAnnotations(read_only_hint=True, open_world_hint=False)
    return types.ToolAnnotations(
        read_only_hint=False, destructive_hint=False, open_world_hint=False
    )


def summary_line(name: str, result: dict[str, Any]) -> str:
    """Một dòng chữ ngắn cho ``content``: trạng thái, số mục, lỗi đầu tiên."""
    status = result.get("status", "error")
    issues = result.get("issues") or []
    errors = [i for i in issues if i.get("severity") == "error"]
    if status == "error" and errors:
        first = errors[0]
        return f"{name}: lỗi {first.get('code')} — {first.get('message')}"
    data = result.get("data")
    parts = [f"{name}: {status}"]
    if isinstance(data, list):
        parts.append(f"{len(data)} mục")
    if issues:
        parts.append(f"{len(issues)} issue")
    line = ", ".join(parts)
    if isinstance(data, dict) and isinstance(data.get("summary"), str):  # design_view (M09)
        line += "\n" + data["summary"]
    return line


class RegistryAdapter:
    """Handler ``tools/list`` và ``tools/call`` của low-level ``mcp.server.Server`` trên một registry."""

    def __init__(self, registry: ToolRegistry, *, read_only: Iterable[str] = ()):
        schemas = registry.schemas()
        forbidden = sorted(s["name"] for s in schemas if is_forbidden_agent_tool(s["name"]))
        if forbidden:  # ToolRegistry.add() đã chặn; kiểm lại vì đây là ranh giới ra ngoài (§6)
            raise ValueError(f"Tool đặc quyền không được lộ qua MCP: {', '.join(forbidden)}")
        self.registry = registry
        self._serial = threading.Lock()
        read_only = frozenset(read_only)
        self.tools = [
            types.Tool(
                name=schema["name"],
                description=schema["description"],
                input_schema=schema["parameters"],
                annotations=tool_annotations(schema["name"] in read_only),
                meta=tool_meta(schema["name"]),
            )
            for schema in schemas
        ]

    async def list_tools(
        self, _ctx: Any, _params: types.PaginatedRequestParams | None
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=list(self.tools))

    def call(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        """Gọi đồng bộ (dùng cho test và thread worker).

        Các lần gọi chạy tuần tự: client Supabase (httpx HTTP/2) dùng chung giữa nhiều thread gây
        ``LocalProtocolError`` (``database/playbook_store.py``), mà host có thể gọi tool song song.
        """
        started = time.perf_counter()
        with self._serial:
            result = self.registry.execute(name, arguments if arguments is not None else {})
        errors = [i for i in result.get("issues") or [] if i.get("severity") == "error"]
        project_id = (arguments or {}).get("project_id")
        log.info(
            "mcp tool call",
            extra={
                "tool": name,
                "status": result.get("status"),
                "duration_ms": round((time.perf_counter() - started) * 1000),
                # M10: đo theo project (scripts/measure_run.py đọc data/logs/app.jsonl)
                "project_id": project_id if isinstance(project_id, str) else None,
                "error_code": errors[0].get("code") if errors else None,
            },
        )
        return result

    async def call_tool(
        self, _ctx: Any, params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        result = await anyio.to_thread.run_sync(self.call, params.name, params.arguments)
        return to_call_tool_result(params.name, result)


def to_call_tool_result(name: str, result: dict[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[
            types.TextContent(type="text", text=summary_line(name, result)),
            types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False)),
        ],
        structured_content=result,
        is_error=result.get("status") == "error",
    )
