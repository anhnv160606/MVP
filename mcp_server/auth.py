"""Xác thực ``/mcp`` khi server ra ngoài localhost (M08, docs/mcp-architecture.md §6, §7).

- ``MCP_AUTH_TOKEN`` đặt: mọi request tới ``/mcp`` phải có ``Authorization: Bearer <token>``; thiếu
  hoặc sai → 401 kèm ``WWW-Authenticate: Bearer``. So sánh hằng thời gian. Đường dẫn khác ``/mcp``
  không bị chặn ở đây: app MCP không có route nào khác nên trả 404 (Workbench không ra tunnel).
- Server "ra ngoài" khi bind host không phải loopback, hoặc khi ``MCP_PUBLIC_URL`` (URL quảng bá qua
  tunnel HTTPS) trỏ tới host không phải loopback. Khi đó thiếu token (hoặc token ngắn hơn
  ``MIN_TOKEN_LENGTH``) thì ``electrical-mcp serve`` từ chối khởi động.
- Secure MCP Tunnel của OpenAI chạy ``tunnel-client`` ngay trên máy và nối tới
  ``http://127.0.0.1:8001/mcp``: server vẫn là localhost, không quảng bá URL công khai.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
from typing import Any
from urllib.parse import urlsplit

from config.settings import Settings

MIN_TOKEN_LENGTH = 32
LOOPBACK_NAMES = {"localhost"}


def is_loopback(host: str) -> bool:
    if host.lower() in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def public_host(settings: Settings) -> str | None:
    """Tên host của ``MCP_PUBLIC_URL`` (không kèm cổng), hoặc ``None``."""
    if not settings.mcp_public_url:
        return None
    return urlsplit(settings.mcp_public_url).hostname or None


def exposed(settings: Settings) -> bool:
    """Server nhận kết nối hoặc được quảng bá ra ngoài localhost."""
    host = public_host(settings)
    return not is_loopback(settings.mcp_host) or (host is not None and not is_loopback(host))


def token_of(settings: Settings) -> str | None:
    token = settings.mcp_auth_token
    value = token.get_secret_value().strip() if token is not None else ""
    return value or None


def auth_problem(settings: Settings) -> str | None:
    """Lý do không được khởi động, hoặc ``None`` khi cấu hình an toàn."""
    token = token_of(settings)
    if token is not None and len(token) < MIN_TOKEN_LENGTH:
        return f"MCP_AUTH_TOKEN phải dài ít nhất {MIN_TOKEN_LENGTH} ký tự."
    if exposed(settings) and token is None:
        where = settings.mcp_public_url or settings.mcp_host
        return (
            f"MCP server ra ngoài localhost ({where}) mà chưa đặt MCP_AUTH_TOKEN. "
            "Tạo token bằng: uv run electrical-mcp token"
        )
    return None


def allowed_host_names(settings: Settings) -> list[str]:
    """Tên host nhận ở header Host/Origin: ``ALLOWED_HOSTS`` + host của ``MCP_PUBLIC_URL``."""
    names = [name.lower() for name in settings.allowed_hosts]
    host = public_host(settings)
    if host and host.lower() not in names:
        names.append(host.lower())
    return names


class BearerAuthMiddleware:
    """ASGI: chặn request tới ``path`` (và con của nó) thiếu ``Authorization: Bearer <token>``."""

    def __init__(self, app: Any, *, token: str, path: str = "/mcp") -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode()
        self.path = path.rstrip("/")

    def _guarded(self, path: str) -> bool:
        path = path.rstrip("/")
        return path == self.path or path.startswith(self.path + "/")

    def _authorized(self, scope: dict[str, Any]) -> bool:
        for name, value in scope.get("headers") or []:
            if name.lower() == b"authorization":
                return hmac.compare_digest(value.strip(), self.expected)
        return False

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not self._guarded(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        if self._authorized(scope):
            await self.app(scope, receive, send)
            return
        body = json.dumps(
            {"error": "unauthorized", "message": "Thiếu hoặc sai Authorization: Bearer <token>."}
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"www-authenticate", b'Bearer realm="electrical-mcp"'),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
