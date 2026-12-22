"""Kiểm tra (chỉ đọc) playbook trên Supabase của ``.env`` có đủ bảng và tham số cho cả luồng
(bảng hỏi → devices → panels → routing → sizing) trước khi thử bằng host AI thật.

Danh sách cần có lấy từ playbook giả mà test e2e dùng để chạy hết luồng (``tests/support/*_playbook.py``):
mỗi bảng ở đó phải có ít nhất một dòng, mỗi ``ma_tham_so`` ở đó phải có trong ``tham_so_thiet_ke``.
Chỉ kiểm có mặt, không kiểm giá trị. Engine vẫn có thể báo ``PLAYBOOK_MISSING_DATA`` cho dữ liệu riêng
của nhà (ví dụ một loại phòng chưa có quy tắc), nhưng bảng trống sẽ lộ ra ở đây.

Chạy: ``uv run python scripts/check_playbook_ready.py``. Không ghi gì lên Supabase.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config.settings import Settings  # noqa: E402


def expected() -> tuple[dict[str, int], set[str]]:
    """Bảng (số dòng ở playbook giả) và mã tham số mà luồng đầy đủ của test dùng."""
    import copy

    from tests.fakes.fake_supabase import FakeSupabase
    from tests.support.panel_playbook import add_full_panel_playbook
    from tests.support.playbook_fixture import one_run_tables
    from tests.support.routing_playbook import add_routing_playbook
    from tests.support.sizing_playbook import add_sizing_playbook

    client = FakeSupabase()
    for name, rows in one_run_tables().items():
        client.tables[name] = copy.deepcopy(rows)
    add_full_panel_playbook(client)
    add_routing_playbook(client)
    add_sizing_playbook(client)
    tables = {name: len(rows) for name, rows in client.tables.items() if rows}
    params = {str(r["ma_tham_so"]) for r in client.tables.get("tham_so_thiet_ke", [])}
    return tables, params


def main() -> int:
    settings = Settings()
    if not settings.supabase_configured:
        print("Chưa cấu hình SUPABASE_URL/SUPABASE_KEY trong .env.")
        return 2
    from supabase import create_client

    client = create_client(str(settings.supabase_url), settings.supabase_key.get_secret_value())
    tables, params = expected()
    print(f"Supabase: {settings.supabase_url.host}")
    missing_tables: list[str] = []
    for name in sorted(tables):
        try:
            rows = client.table(name).select("*", count="exact").limit(1).execute()
            count = rows.count or 0
        except Exception as exc:  # bảng chưa có (migration chưa áp) hoặc không đọc được
            print(f"  LỖI  {name}: {type(exc).__name__}")
            missing_tables.append(name)
            continue
        mark = "OK  " if count else "TRỐNG"
        print(f"  {mark} {name}: {count} dòng")
        if not count:
            missing_tables.append(name)
    have = {
        str(r["ma_tham_so"])
        for r in client.table("tham_so_thiet_ke").select("ma_tham_so").execute().data or []
    }
    missing_params = sorted(params - have)
    print(f"Tham số: có {len(params) - len(missing_params)}/{len(params)}")
    for code in missing_params:
        print(f"  THIẾU {code}")
    if missing_tables or missing_params:
        print(
            "Chưa đủ: bổ sung playbook trước khi thử cả luồng (stage dừng ở PLAYBOOK_MISSING_DATA)."
        )
        return 1
    print("Đủ bảng và tham số cho cả luồng.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
