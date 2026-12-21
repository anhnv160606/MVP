"""Lệnh ``electrical-mcp`` (docs/mcp-architecture.md §7).

- ``electrical-mcp serve``: MCP Streamable HTTP ở ``http://127.0.0.1:8001/mcp`` (Claude Code nối
  thẳng). Chỉ bind localhost: xác thực cho host ngoài máy thuộc M08.
- ``electrical-mcp stdio``: cầu nối mỏng stdin/stdout ↔ ``/mcp`` của server đang chạy (Claude
  Desktop). Mọi lệnh vẫn đi qua một server nên khóa theo project có tác dụng. stdout chỉ chứa thông
  điệp JSON-RPC; log ra stderr.
"""

from __future__ import annotations

import argparse
import ipaddress
import logging
import sys
from collections.abc import Sequence
from typing import Any

import anyio
import mcp_types as types
from mcp.client.streamable_http import streamable_http_client
from mcp.server.stdio import stdio_server
from mcp.shared.inbound import MCP_PROTOCOL_VERSION_HEADER
from mcp.shared.message import ClientMessageMetadata, SessionMessage

from config.settings import Settings

log = logging.getLogger("mcp_server.cli")

LOOPBACK_NAMES = {"localhost"}


def is_loopback(host: str) -> bool:
    if host.lower() in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


# --- serve -----------------------------------------------------------------------------------


def serve(settings: Settings) -> int:
    import uvicorn

    from config.logging import configure_logging
    from mcp_server.server import build_adapter, create_http_app, create_server

    configure_logging(settings)
    if not is_loopback(settings.mcp_host):
        log.error(
            "MCP_HOST=%s không phải localhost. Chưa có xác thực (M08) nên server chỉ bind 127.0.0.1.",
            settings.mcp_host,
        )
        return 2
    app = create_http_app(create_server(build_adapter(settings)), settings)
    log.info("MCP server: %s", settings.mcp_url)
    uvicorn.run(app, host=settings.mcp_host, port=settings.mcp_port, log_config=None)
    return 0


# --- stdio bridge ----------------------------------------------------------------------------


class _ProtocolVersion:
    """Phiên bản giao thức đã thỏa thuận, đọc từ kết quả ``initialize`` của server.

    Client HTTP của SDK chỉ gửi header ``MCP-Protocol-Version`` khi thông điệp mang metadata; cầu
    nối tự gắn để server không coi phiên là bản mặc định cũ (mất ``structuredContent``).
    """

    def __init__(self) -> None:
        self.value: str | None = None
        self.initialize_ids: set[Any] = set()

    def outgoing(self, message: SessionMessage) -> SessionMessage:
        inner = message.message
        if isinstance(inner, types.JSONRPCRequest) and inner.method == "initialize":
            self.initialize_ids.add(inner.id)
            return message
        if self.value is None:
            return message
        return SessionMessage(
            inner, metadata=ClientMessageMetadata(headers={MCP_PROTOCOL_VERSION_HEADER: self.value})
        )

    def incoming(self, message: SessionMessage) -> None:
        inner = message.message
        if isinstance(inner, types.JSONRPCResponse) and inner.id in self.initialize_ids:
            self.initialize_ids.discard(inner.id)
            version = (inner.result or {}).get("protocolVersion")
            if isinstance(version, str):
                self.value = version


async def bridge(url: str) -> None:
    """Chuyển thông điệp giữa stdio và ``url`` tới khi stdin đóng."""
    version = _ProtocolVersion()
    # Đóng ``stdio_write`` khi xong, nếu không luồng ghi stdout của stdio_server chờ mãi (không thoát).
    async with (
        stdio_server() as (stdio_read, stdio_write),
        stdio_write,
        streamable_http_client(url, keep_open_on_network_error=True) as (http_read, http_write),
    ):

        async def to_server() -> None:
            async for item in stdio_read:
                if isinstance(item, Exception):  # dòng JSON sai: stdio_server đã trả lỗi
                    log.warning("Bỏ qua thông điệp stdio không hợp lệ: %s", item)
                    continue
                await http_write.send(version.outgoing(item))
            tg.cancel_scope.cancel()

        async def to_client() -> None:
            async for item in http_read:
                if isinstance(item, Exception):
                    log.error("Lỗi kết nối tới %s: %s", url, item)
                    continue
                version.incoming(item)
                await stdio_write.send(item)

        async with anyio.create_task_group() as tg:
            tg.start_soon(to_server)
            tg.start_soon(to_client)


def stdio(url: str) -> int:
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    log.info("Cầu nối stdio → %s", url)
    try:
        anyio.run(bridge, url)
    except KeyboardInterrupt:  # pragma: no cover
        pass
    return 0


# --- entry -----------------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="electrical-mcp", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="Chạy MCP Streamable HTTP (mặc định 127.0.0.1:8001/mcp)")
    stdio_parser = commands.add_parser("stdio", help="Cầu nối stdio tới server HTTP đang chạy")
    stdio_parser.add_argument("--url", help="URL /mcp của server (mặc định MCP_HOST/MCP_PORT)")
    args = parser.parse_args(argv)
    settings = Settings()
    if args.command == "serve":
        return serve(settings)
    return stdio(args.url or settings.mcp_url)


if __name__ == "__main__":
    sys.exit(main())
