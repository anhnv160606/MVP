#!/usr/bin/env bash
# Khởi tạo môi trường làm việc chuẩn cho dự án.
# Chạy: bash init.sh
# Thoát với mã khác 0 nếu môi trường không dùng được. Không bao giờ in giá trị secret.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
export PYTHONIOENCODING=utf-8

ok()   { printf '  [OK]   %s\n' "$1"; }
warn() { printf '  [WARN] %s\n' "$1"; }
fail() { printf '  [FAIL] %s\n' "$1"; exit 1; }

echo "== 1. Công cụ =="
command -v uv >/dev/null 2>&1 || fail "Không tìm thấy 'uv'. Cài theo https://docs.astral.sh/uv/ rồi chạy lại."
ok "uv $(uv --version | awk '{print $2}')"
command -v git >/dev/null 2>&1 || fail "Không tìm thấy 'git'."
ok "git có sẵn"

echo "== 2. Cài dependency (uv sync, gồm nhóm dev) =="
uv sync --group dev --quiet || fail "uv sync thất bại. Xem lỗi phía trên."
PYV="$(uv run python -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
[ "$PYV" = "3.12" ] || fail "Cần Python 3.12, đang dùng $PYV."
ok "Python $PYV, dependency đã đồng bộ"

echo "== 3. Cấu hình (.env) =="
if [ ! -f .env ]; then
  warn "Chưa có .env. Unit/integration test vẫn chạy được; tính năng cần Supabase/LLM thật sẽ không chạy."
  warn "Tạo bằng: cp .env.example .env rồi điền giá trị."
else
  # Chỉ kiểm tra có/không và định dạng key, không in giá trị.
  uv run python - <<'PY' || fail "Không đọc được .env bằng config.settings.Settings."
from config.settings import Settings

s = Settings()
def report(name, present):
    print(f"  [{'OK' if present else 'WARN'}]{'   ' if present else ' '}{name}: {'có' if present else 'thiếu'}")

report("SUPABASE_URL", s.supabase_url is not None)
report("SUPABASE_KEY (server key: sb_secret_ / service_role)", s.supabase_server_key_configured)
report("LLM_PROVIDER/LLM_MODEL", bool(s.llm_provider and s.llm_model))
PY
fi

if [ -f .env.test ]; then
  # Guard project test cloud (AGENTS.md §4.1): chỉ báo hợp lệ/không, không in giá trị.
  if uv run python -m tests.support.cloud_guard --check >/dev/null 2>&1; then
    ok ".env.test: project Supabase test hợp lệ (khác project chính)"
  else
    warn ".env.test không hợp lệ. Chạy: uv run python -m tests.support.cloud_guard --check"
  fi
else
  warn "Chưa có .env.test: test cloud (--run-cloud) sẽ lỗi. Mẫu: .env.test.example"
fi

echo "== 4. Thư mục làm việc cục bộ =="
mkdir -p data/projects data/logs
ok "data/projects, data/logs (cache, có thể xóa bất cứ lúc nào)"

echo "== 5. Smoke import =="
uv run python -c "import config.settings, tools.registry, agent.agent, llm.base" \
  || fail "Import lõi thất bại."
ok "config, tools.registry, agent.agent, llm.base import được"

echo "== 6. Bộ test =="
for level in unit integration e2e; do
  [ -d "tests/$level" ] || fail "Thiếu thư mục tests/$level."
done
COLLECT_RC=0
uv run pytest --collect-only -q tests >/dev/null 2>&1 || COLLECT_RC=$?
# Mã 5 = không có test nào; vẫn chấp nhận ở giai đoạn đầu.
if [ "$COLLECT_RC" -ne 0 ] && [ "$COLLECT_RC" -ne 5 ]; then
  fail "pytest không thu thập được test (mã $COLLECT_RC). Chạy: uv run pytest --collect-only tests"
fi
ok "pytest thu thập test thành công"

echo "== 7. Trạng thái git =="
BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
CHANGED="$(git status --porcelain | wc -l | tr -d ' ')"
ok "nhánh: $BRANCH"
if [ "$CHANGED" -ne 0 ]; then
  warn "$CHANGED file thay đổi chưa commit (xem git status). Kiểm tra clean-state-checklist.md."
else
  ok "working tree sạch"
fi

echo
echo "init.sh: môi trường sẵn sàng."
