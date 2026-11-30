#!/usr/bin/env bash
# Cổng kiểm tra nhanh trước khi commit: lint, format, type check, unit test.
# Chạy: bash scripts/check.sh
# Integration/e2e chạy riêng (xem AGENTS.md mục 4).

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONIOENCODING=utf-8

FAILED=()
run() {
  local name="$1"; shift
  echo "== $name =="
  if "$@"; then
    echo "  -> OK"
  else
    echo "  -> FAIL"
    FAILED+=("$name")
  fi
}

run "ruff check" uv run ruff check .
run "ruff format --check" uv run ruff format --check .

# Type check chỉ áp cho các package theo kiến trúc đích (docs/architecture.md §2.4).
# Code cũ chưa chuyển đổi không nằm trong danh sách; khi một package mới được tạo,
# nó tự động được kiểm tra.
TYPED_PACKAGES=()
for pkg in contracts engines sld exports; do
  [ -d "$pkg" ] && TYPED_PACKAGES+=("$pkg")
done
if [ "${#TYPED_PACKAGES[@]}" -gt 0 ]; then
  run "mypy (${TYPED_PACKAGES[*]})" uv run mypy "${TYPED_PACKAGES[@]}"
else
  echo "== mypy =="
  echo "  -> SKIP (chưa có package contracts/engines/sld/exports)"
fi

run "feature_list.json" uv run python scripts/validate_feature_list.py

echo "== pytest tests/unit =="
uv run pytest -q tests/unit
RC=$?
if [ "$RC" -eq 0 ]; then
  echo "  -> OK"
elif [ "$RC" -eq 5 ]; then
  echo "  -> FAIL (không có unit test nào được thu thập)"
  FAILED+=("pytest tests/unit")
else
  echo "  -> FAIL"
  FAILED+=("pytest tests/unit")
fi

echo
if [ "${#FAILED[@]}" -ne 0 ]; then
  echo "check.sh: THẤT BẠI: ${FAILED[*]}"
  exit 1
fi
echo "check.sh: tất cả đạt."
