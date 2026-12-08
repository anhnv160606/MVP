#!/usr/bin/env bash
# Kiểm tra ranh giới tầng theo AGENTS.md mục 3 và docs/architecture.md §2.
# Chạy: bash scripts/check-architecture.sh
# Cập nhật baseline (chỉ được làm cho baseline NHỎ ĐI, phải ghi lý do trong session-handoff.md):
#   bash scripts/check-architecture.sh --write-baseline

set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
exec uv run python scripts/check_architecture.py "$@"
