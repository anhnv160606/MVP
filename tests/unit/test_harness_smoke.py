"""Kiểm tra tối thiểu để cổng unit test có nội dung thật ngay từ đầu."""

import pytest

from config.settings import Settings
from tools.registry import ToolRegistry


def test_settings_load_without_env_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # không có .env trong thư mục này
    for name in ("SUPABASE_URL", "SUPABASE_KEY", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings()
    assert settings.supabase_configured is False
    assert settings.max_agent_rounds >= 1


def test_registry_rejects_unknown_arguments():
    # F004: execute() không raise nữa mà trả ToolResult với mã INVALID_TOOL_CALL (§8.5).
    def sample_tool(space_id: str) -> dict:
        """Trả lại space_id; dùng để kiểm tra schema tool sinh từ chữ ký hàm."""
        return {"space_id": space_id}

    registry = ToolRegistry()
    registry.add(sample_tool)
    ok = registry.execute("sample_tool", {"space_id": "abc"})
    assert ok["status"] == "ok" and ok["data"] == {"space_id": "abc"}
    rejected = registry.execute("sample_tool", {"space_id": "abc", "extra": 1})
    assert rejected["status"] == "error"
    assert rejected["issues"][0]["code"] == "INVALID_TOOL_CALL"


def test_registry_rejects_short_description():
    def bad_tool(x: int) -> int:
        """Ngắn."""
        return x

    with pytest.raises(ValueError, match="detailed description"):
        ToolRegistry().add(bad_tool)
