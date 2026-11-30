"""Kiểm tra tối thiểu để cổng unit test có nội dung thật ngay từ đầu."""

import pytest
from pydantic import ValidationError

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
    def sample_tool(space_id: str) -> dict:
        """Trả lại space_id; dùng để kiểm tra schema tool sinh từ chữ ký hàm."""
        return {"space_id": space_id}

    registry = ToolRegistry()
    registry.add(sample_tool)
    assert registry.execute("sample_tool", {"space_id": "abc"}) == {"space_id": "abc"}
    with pytest.raises(ValidationError):
        registry.execute("sample_tool", {"space_id": "abc", "extra": 1})


def test_registry_rejects_short_description():
    def bad_tool(x: int) -> int:
        """Ngắn."""
        return x

    with pytest.raises(ValueError, match="detailed description"):
        ToolRegistry().add(bad_tool)
