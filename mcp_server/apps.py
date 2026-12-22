"""MCP App chỉ đọc trong chat (M09, docs/mcp-architecture.md §3; extension ``io.modelcontextprotocol/ui``).

- Resource ``ui://electrical-design/viewer.html`` (mime ``text/html;profile=mcp-app``): mặt bằng theo
  tầng, SLD, danh sách lỗi; một nút mở Workbench (``ui/open-link``). Không có thao tác ghi hay duyệt:
  trang chỉ gọi lại ``design_view`` (chỉ đọc) để đổi tầng.
- Tool ``design_view`` mang ``_meta.ui.resourceUri``; host không hỗ trợ UI vẫn nhận ``content`` chữ.
- Không khai ``csp``: host dùng mặc định chặt (không ``connect-src``); trang không tải gì từ ngoài.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import mcp_types as types

VIEWER_URI = "ui://electrical-design/viewer.html"
APP_MIME = "text/html;profile=mcp-app"
UI_TOOLS: dict[str, str] = {"design_view": VIEWER_URI}
_FILES = {VIEWER_URI: Path(__file__).with_name("viewer.html")}


@cache
def app_html(uri: str) -> str:
    return _FILES[uri].read_text(encoding="utf-8")


def tool_meta(name: str) -> dict[str, Any] | None:
    uri = UI_TOOLS.get(name)
    return {"ui": {"resourceUri": uri}} if uri else None


async def list_resources(
    _ctx: Any, _params: types.PaginatedRequestParams | None
) -> types.ListResourcesResult:
    return types.ListResourcesResult(
        resources=[
            types.Resource(
                uri=VIEWER_URI,
                name="electrical-design-viewer",
                title="Xem thiết kế điện (chỉ đọc)",
                description="Mặt bằng theo tầng, SLD và lỗi của bản nháp; nút mở Workbench.",
                mime_type=APP_MIME,
            )
        ]
    )


async def read_resource(
    _ctx: Any, params: types.ReadResourceRequestParams
) -> types.ReadResourceResult:
    uri = str(params.uri)
    if uri not in _FILES:
        raise ValueError(f"Không có resource {uri}")
    return types.ReadResourceResult(
        contents=[types.TextResourceContents(uri=uri, mime_type=APP_MIME, text=app_html(uri))]
    )
