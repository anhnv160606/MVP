"""Dọn project `pytest-*` sót lại trên Supabase PROJECT TEST (AGENTS.md §4.1).

  uv run python scripts/cleanup_test_cloud.py           # xóa project pytest-* và dữ liệu con
  uv run python scripts/cleanup_test_cloud.py --check   # thoát 1 nếu còn sót (không xóa)

Luôn đi qua guard tests/support/cloud_guard.py; không bao giờ đọc SUPABASE_URL/KEY của .env.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from supabase import create_client  # noqa: E402
from tests.support.cloud_cleanup import cleanup_all, leftover_projects  # noqa: E402
from tests.support.cloud_guard import CloudGuardError, load_test_cloud_config  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="chỉ kiểm tra, không xóa")
    args = parser.parse_args(argv)
    try:
        config = load_test_cloud_config()
    except CloudGuardError as error:
        print(f"cleanup_test_cloud: {error}", file=sys.stderr)
        return 1
    client = create_client(config.url, config.key)
    if args.check:
        leftovers = leftover_projects(client)
        if leftovers:
            print(f"cleanup_test_cloud: còn {len(leftovers)} project pytest-* sót lại.")
            return 1
        print("cleanup_test_cloud: không còn project pytest-* sót lại.")
        return 0
    removed = cleanup_all(config, client)
    print(f"cleanup_test_cloud: đã xóa {removed} project pytest-*.")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
