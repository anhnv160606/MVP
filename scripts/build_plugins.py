"""Đóng gói plugin cho Claude và ChatGPT từ một nguồn ``plugin/`` (M08, docs/mcp-architecture.md §7).

Nguồn duy nhất của skill là ``plugin/skills/``. Lệnh này không sửa nguồn, chỉ sinh vào ``dist/plugins/``:

- ``claude-code``: không cần sinh. ``plugin/`` đã là plugin Claude Code (``.claude-plugin/plugin.json``,
  ``.mcp.json``, ``skills/``); repo là marketplace ``mvp-electrical`` (``.claude-plugin/marketplace.json``).
- ``claude-desktop/``: mỗi skill một file zip để tải lên (Settings → Capabilities → Skills) và
  ``claude_desktop_config.snippet.json`` chạy cầu nối ``electrical-mcp stdio`` bằng ``uv`` của máy này.
  ``--install-claude-desktop`` ghép đoạn đó vào ``claude_desktop_config.json`` (sao lưu file cũ).
- ``chatgpt/``: marketplace cục bộ ``.agents/plugins/marketplace.json`` + ``plugins/electrical-design/``
  (``plugin.json`` + ``skills/``). Server MCP thêm riêng trong ChatGPT (Secure MCP Tunnel); có
  ``--chatgpt-app-id`` thì ghi ``.app.json`` và ``.codex-plugin/plugin.json`` trỏ tới nó.

Chạy: ``uv run python scripts/build_plugins.py [--install-claude-desktop] [--chatgpt-app-id ID]``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin"
SKILLS = PLUGIN / "skills"
DIST = ROOT / "dist" / "plugins"
SERVER_NAME = "electrical-design"
# zip cố định thời gian để hai lần đóng gói cho cùng byte.
ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def skill_names(skills: Path = SKILLS) -> list[str]:
    return sorted(p.name for p in skills.iterdir() if (p / "SKILL.md").is_file())


def skill_files(skills: Path, name: str) -> list[Path]:
    return sorted(
        p for p in (skills / name).rglob("*") if p.is_file() and "__pycache__" not in p.parts
    )


def write_skill_zip(skills: Path, name: str, target: Path) -> Path:
    """Zip một skill: ``<name>/SKILL.md`` (+ file kèm), đường dẫn POSIX, thời gian cố định."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in skill_files(skills, name):
            arcname = f"{name}/{path.relative_to(skills / name).as_posix()}"
            info = zipfile.ZipInfo(arcname, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return target


def uv_command() -> str:
    return shutil.which("uv") or "uv"


def desktop_server_entry(repo: Path = ROOT, uv: str | None = None) -> dict:
    """Mục ``mcpServers`` cho Claude Desktop: cầu nối stdio tới server HTTP đang chạy.

    Token (nếu có) đọc từ ``.env`` của repo khi cầu nối khởi động, không chép vào cấu hình.
    """
    return {
        "command": uv or uv_command(),
        "args": ["run", "--directory", str(repo), "electrical-mcp", "stdio"],
    }


def claude_desktop_config_path() -> Path:
    if sys.platform == "win32":
        # Bản mới: dữ liệu ở %LOCALAPPDATA%\Claude-Data\<gói> (README.txt của thư mục đó).
        local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        for found in sorted((local / "Claude-Data").glob("*/claude_desktop_config.json")):
            return found
        # Bản Microsoft Store (MSIX) cũ đọc cấu hình trong thư mục ảo hóa của gói.
        for package in sorted((local / "Packages").glob("Claude_*")):
            msix = package / "LocalCache" / "Roaming" / "Claude"
            if msix.is_dir():
                return msix / "claude_desktop_config.json"
        roaming = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return roaming / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "Claude"
            / "claude_desktop_config.json"
        )
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def install_claude_desktop(entry: dict, config: Path | None = None) -> Path:
    """Ghép ``entry`` vào ``mcpServers.electrical-design``; sao lưu file cũ cạnh nó."""
    config = config or claude_desktop_config_path()
    data: dict = {}
    if config.exists():
        data = json.loads(config.read_text(encoding="utf-8") or "{}")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(config, config.with_name(f"{config.name}.bak-{stamp}"))
    data.setdefault("mcpServers", {})[SERVER_NAME] = entry
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return config


def build_claude_desktop(out: Path, skills: Path = SKILLS) -> Path:
    target = out / "claude-desktop"
    for name in skill_names(skills):
        write_skill_zip(skills, name, target / "skills" / f"{name}.zip")
    snippet = {"mcpServers": {SERVER_NAME: desktop_server_entry()}}
    (target / "claude_desktop_config.snippet.json").write_text(
        json.dumps(snippet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return target


def build_chatgpt(out: Path, app_id: str | None = None, plugin: Path = PLUGIN) -> Path:
    root = out / "chatgpt"
    target = root / "plugins" / SERVER_NAME
    shutil.copytree(
        plugin / "skills", target / "skills", ignore=shutil.ignore_patterns("__pycache__")
    )
    manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
    (target / "plugin.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if app_id:
        (target / ".app.json").write_text(
            json.dumps({"apps": {SERVER_NAME: {"id": app_id}}}, indent=2) + "\n", encoding="utf-8"
        )
        codex = {**manifest, "skills": "./skills/", "apps": "./.app.json"}
        codex.pop("$schema", None)
        (target / ".codex-plugin").mkdir(parents=True, exist_ok=True)
        (target / ".codex-plugin" / "plugin.json").write_text(
            json.dumps(codex, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    marketplace = {
        "name": "mvp-electrical",
        "interface": {"displayName": "MVP thiết kế điện"},
        "plugins": [
            {
                "name": SERVER_NAME,
                "source": {"source": "local", "path": f"./plugins/{SERVER_NAME}"},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Productivity",
            }
        ],
    }
    (root / ".agents" / "plugins").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "plugins" / "marketplace.json").write_text(
        json.dumps(marketplace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return root


def build(out: Path = DIST, *, app_id: str | None = None) -> dict[str, Path]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    return {
        "claude-code": PLUGIN,
        "claude-desktop": build_claude_desktop(out),
        "chatgpt": build_chatgpt(out, app_id),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DIST)
    parser.add_argument("--install-claude-desktop", action="store_true")
    parser.add_argument(
        "--chatgpt-app-id", help="ID plugin_asdk_app_... của server MCP đã thêm trong ChatGPT"
    )
    args = parser.parse_args(argv)
    built = build(args.out, app_id=args.chatgpt_app_id)
    for name, path in built.items():
        print(f"{name}: {path}")
    if args.install_claude_desktop:
        config = install_claude_desktop(desktop_server_entry())
        print(f"Đã ghi {SERVER_NAME} vào {config}. Khởi động lại Claude Desktop.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
