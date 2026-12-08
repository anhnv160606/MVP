#!/usr/bin/env bash
# Áp/đặt lại migration lên Supabase PROJECT TEST RIÊNG (AGENTS.md §4.1). Không bao giờ chạm project chính.
#
#   bash scripts/test-db.sh dry-run   # xem migration sẽ áp (không ghi)
#   bash scripts/test-db.sh push      # áp migration còn thiếu
#   bash scripts/test-db.sh reset     # xóa schema người dùng và áp lại toàn bộ migration (không seed)
#
# DB URL lấy qua guard Python (tests/support/cloud_guard.py) từ .env.test và KHÔNG được in ra.
# Script luôn truyền --remote=<url>; không bao giờ dùng --remote trần (= project chính đang link)
# và không bao giờ gọi `supabase link`.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONIOENCODING=utf-8
SUPABASE_CLI="supabase@3.4.0"

if [ "$#" -ne 1 ]; then
  echo "usage: bash scripts/test-db.sh reset|push|dry-run" >&2
  exit 2
fi
case "$1" in
  reset)   ARGS=(db reset --no-seed) ;;
  push)    ARGS=(db push) ;;
  dry-run) ARGS=(db push --dry-run) ;;
  *) echo "test-db.sh: lệnh không hợp lệ '$1' (chỉ reset|push|dry-run)" >&2; exit 2 ;;
esac

# Ổ C: có thể đầy: đặt cache npm và thư mục tạm trong repo (đã gitignore).
mkdir -p "$ROOT/.npm-cache" "$ROOT/.tmp"
export npm_config_cache="$ROOT/.npm-cache" TEMP="$ROOT/.tmp" TMP="$ROOT/.tmp"

uv run python -m tests.support.cloud_guard --check
SUPABASE_TEST_DB_URL="$(uv run python -m tests.support.cloud_guard --db-url)"
[ -n "$SUPABASE_TEST_DB_URL" ] || { echo "test-db.sh: không lấy được DB URL" >&2; exit 1; }

echo "== supabase ${ARGS[*]} --remote=<project test> =="
npx --yes "$SUPABASE_CLI" "${ARGS[@]}" --remote="$SUPABASE_TEST_DB_URL" --yes
