"""Chặn ``Host``/``Origin`` lạ ở Workbench (docs/mcp-architecture.md §6, M01).

Trang web khác (hoặc DNS rebinding) không được gọi vào Workbench trên localhost: ``Host`` phải là
một tên trong ``Settings.allowed_hosts`` (mọi cổng); ``Origin``, nếu có, phải là ``http(s)://`` tới
một tên đó. Áp dụng cho cả HTTP và WebSocket. Là middleware ASGI ngoài cùng, chạy trước xác thực.
"""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from api.errors import error_response


def _host_name(value: str) -> str:
    """``"127.0.0.1:8000"`` → ``"127.0.0.1"``; ``"[::1]:8000"`` → ``"[::1]"``."""
    value = value.strip().lower()
    if value.startswith("["):
        return value[: value.find("]") + 1] if "]" in value else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def _origin_name(value: str) -> str | None:
    parts = urlsplit(value.strip().lower())
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path not in ("", "/"):
        return None
    return _host_name(parts.netloc)


class HostOriginGuard:
    """Middleware ASGI: 421 khi ``Host`` lạ, 403 khi ``Origin`` lạ (WebSocket: đóng mã 1008)."""

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str]):
        self.app = app
        self.allowed = {name.strip().lower() for name in allowed_hosts}

    def check(self, headers: Headers) -> tuple[int, str, str] | None:
        hosts = headers.getlist("host")
        if len(hosts) != 1 or _host_name(hosts[0]) not in self.allowed:
            return 421, "INVALID_HOST", "Header Host không được phép"
        origins = headers.getlist("origin")
        if len(origins) > 1 or (origins and _origin_name(origins[0]) not in self.allowed):
            return 403, "INVALID_ORIGIN", "Header Origin không được phép"
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        rejected = self.check(Headers(scope=scope))
        if rejected is None:
            await self.app(scope, receive, send)
            return
        status, code, message = rejected
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": code})
            return
        await error_response(status, code, message)(scope, receive, send)
