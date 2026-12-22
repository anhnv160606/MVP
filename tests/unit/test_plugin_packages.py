"""M08 — gói Claude Code, Claude Desktop, ChatGPT sinh từ ``plugin/skills/`` giữ nguyên nội dung skill."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from scripts import build_plugins as bp

ROOT = Path(__file__).resolve().parents[2]


def source_skills() -> dict[str, bytes]:
    return {
        f"{name}/{p.relative_to(bp.SKILLS / name).as_posix()}": p.read_bytes()
        for name in bp.skill_names()
        for p in bp.skill_files(bp.SKILLS, name)
    }


def test_claude_code_plugin_and_marketplace_point_at_plugin_dir():
    manifest = json.loads((ROOT / "plugin/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "electrical-design"
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    assert market["plugins"][0]["source"] == "./plugin"
    servers = json.loads((ROOT / "plugin/.mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    assert "127.0.0.1:8001/mcp" in servers["electrical-design"]["url"]


def test_packages_carry_identical_skills(tmp_path):
    built = bp.build(tmp_path / "out")
    expected = source_skills()
    assert expected

    zipped: dict[str, bytes] = {}
    for archive in sorted((built["claude-desktop"] / "skills").glob("*.zip")):
        with zipfile.ZipFile(archive) as z:
            zipped |= {n: z.read(n) for n in z.namelist()}
    assert zipped == expected

    chatgpt = built["chatgpt"] / "plugins" / "electrical-design" / "skills"
    copied = {
        p.relative_to(chatgpt).as_posix(): p.read_bytes() for p in chatgpt.rglob("*") if p.is_file()
    }
    assert copied == expected

    market = json.loads((built["chatgpt"] / ".agents/plugins/marketplace.json").read_text("utf-8"))
    entry = market["plugins"][0]
    assert entry["source"]["path"] == "./plugins/electrical-design"
    assert {"policy", "category"} <= set(entry)


def test_skill_zips_are_reproducible(tmp_path):
    a = bp.write_skill_zip(bp.SKILLS, "electrical-design", tmp_path / "a.zip")
    b = bp.write_skill_zip(bp.SKILLS, "electrical-design", tmp_path / "b.zip")
    assert a.read_bytes() == b.read_bytes()


def test_install_claude_desktop_merges_and_backs_up(tmp_path):
    config = tmp_path / "claude_desktop_config.json"
    config.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "keep": 1}), "utf-8")
    bp.install_claude_desktop(bp.desktop_server_entry(uv="uv"), config)
    data = json.loads(config.read_text("utf-8"))
    assert data["keep"] == 1 and "other" in data["mcpServers"]
    assert data["mcpServers"]["electrical-design"]["args"][-2:] == ["electrical-mcp", "stdio"]
    assert list(tmp_path.glob("claude_desktop_config.json.bak-*"))
