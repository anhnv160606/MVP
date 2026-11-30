"""Cấu hình pytest dùng chung.

Quy ước (AGENTS.md mục 4):
- tests/unit: không mạng, không Supabase, không LLM thật; chạy dưới vài giây.
- tests/integration: IFC mẫu trong tests/fixtures/, store giả hoặc Supabase local, LLM giả lập.
- tests/e2e: chạy pipeline qua API trên IFC mẫu với LLM giả lập theo kịch bản.
- marker `live`: chạm Supabase/LLM thật; chỉ chạy khi người dùng cho phép (`-m live`).
"""

import pytest


def pytest_collection_modifyitems(config, items):
    if config.getoption("-m"):
        return
    skip_live = pytest.mark.skip(reason="test live chỉ chạy với -m live khi được cho phép")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
