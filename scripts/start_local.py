"""Bật Workbench (cổng 8000) và MCP server (cổng 8001) cùng lúc để thử với host AI (M08).

Chạy: ``uv run python scripts/start_local.py``. Ctrl+C tắt cả hai. Log: ``data/logs/workbench.out``,
``data/logs/mcp.out``. Hai tiến trình riêng (docs/mcp-architecture.md §2): phiên stage ở Supabase.
"""

from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.settings import Settings  # noqa: E402

LOGS = ROOT / "data" / "logs"


def wait_port(url: str, timeout_s: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2)  # noqa: S310 - chỉ localhost
            return True
        except urllib.error.HTTPError:
            return True  # server trả lời (401/404/405 đều là đang chạy)
        except OSError:
            time.sleep(0.5)
    return False


def main() -> int:
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    settings = Settings()
    LOGS.mkdir(parents=True, exist_ok=True)
    port = settings.workbench_url.rsplit(":", 1)[-1].strip("/") or "8000"
    commands = {
        "workbench": [
            sys.executable, "-m", "uvicorn", "api.app:create_app", "--factory",
            "--host", "127.0.0.1", "--port", port, "--workers", "1",
            *(["--loop", "asyncio:SelectorEventLoop"] if sys.platform == "win32" else []),
        ],
        "mcp": [sys.executable, "-m", "mcp_server", "serve"],
    }  # fmt: skip
    procs: dict[str, subprocess.Popen[bytes]] = {}
    try:
        for name, command in commands.items():
            out = (LOGS / f"{name}.out").open("wb")
            procs[name] = subprocess.Popen(command, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
        ok_wb = wait_port(settings.workbench_url)
        ok_mcp = wait_port(settings.mcp_url)
        for name, proc in procs.items():
            if proc.poll() is not None:
                print(f"{name} đã dừng (mã {proc.returncode}); xem {LOGS / (name + '.out')}")
                return 1
        print(f"Workbench: {settings.workbench_url}  {'sẵn sàng' if ok_wb else 'chưa trả lời'}")
        print(f"MCP:       {settings.mcp_url}  {'sẵn sàng' if ok_mcp else 'chưa trả lời'}")
        if settings.mcp_public_url:
            print(f"MCP công khai: {settings.mcp_public_url}")
        print("Ctrl+C để tắt cả hai.")
        while all(proc.poll() is None for proc in procs.values()):
            time.sleep(1)
        for name, proc in procs.items():
            if proc.poll() is not None:
                print(f"{name} đã dừng (mã {proc.returncode}); xem {LOGS / (name + '.out')}")
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for proc in procs.values():
            if proc.poll() is None:
                proc.terminate()
        for proc in procs.values():
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
