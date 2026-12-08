"""Guard cho test chạm Supabase cloud — CHỈ project test riêng (AGENTS.md §4.1).

``load_test_cloud_config()`` đọc ``.env.test``. Nó không bao giờ dùng ``SUPABASE_URL``/``SUPABASE_KEY``
của ``.env`` để kết nối; ``.env`` chỉ được đọc để so sánh ref và từ chối nếu trùng project chính.

Ngoại lệ có chủ đích (quyết định người dùng 2026-12-02): nếu ``.env.test`` đặt
``SUPABASE_TEST_ALLOW_APP_ENV=1`` thì ``SUPABASE_URL`` của ``.env`` được phép trỏ vào chính project
test (app dev chạy trên project test). Ref trùng ``supabase/.temp/project-ref`` (project chính đang
link) vẫn luôn bị từ chối.
Mọi thông báo lỗi không chứa giá trị secret.

Chạy trực tiếp:
  python -m tests.support.cloud_guard --check     # chỉ báo hợp lệ / không hợp lệ
  python -m tests.support.cloud_guard --db-url    # in DB URL ra stdout (cho scripts/test-db.sh)
"""

from __future__ import annotations

import base64
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = (
    "SUPABASE_TEST_PROJECT_REF",
    "SUPABASE_TEST_URL",
    "SUPABASE_TEST_KEY",
    "SUPABASE_TEST_DB_URL",
)
REF_PATTERN = re.compile(r"^[a-z0-9]{20}$")
URL_REF_PATTERN = re.compile(r"^https://([a-z0-9]+)\.supabase\.co/?$")
ALLOW_APP_ENV_FLAG = "SUPABASE_TEST_ALLOW_APP_ENV"


class CloudGuardError(RuntimeError):
    """Cấu hình test cloud không an toàn hoặc thiếu. Thông báo không chứa secret."""


@dataclass(frozen=True)
class TestCloudConfig:
    project_ref: str
    url: str
    key: str = field(repr=False)
    db_url: str = field(repr=False)


def _is_server_key(key: str) -> bool:
    if key.startswith("sb_secret_"):
        return True
    if key.count(".") == 2:
        try:
            payload = key.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        except (ValueError, UnicodeDecodeError):
            return False
        return isinstance(claims, dict) and claims.get("role") == "service_role"
    return False


def _linked_project_ref(root: Path) -> str | None:
    linked = root / "supabase" / ".temp" / "project-ref"
    if linked.is_file():
        value = linked.read_text(encoding="utf-8").strip()
        return value or None
    return None


def _app_env_ref(root: Path) -> str | None:
    env_file = root / ".env"
    if env_file.is_file():
        main_url = (dotenv_values(env_file).get("SUPABASE_URL") or "").strip()
        match = URL_REF_PATTERN.match(main_url)
        if match:
            return match.group(1)
    return None


def load_test_cloud_config(root: Path | None = None) -> TestCloudConfig:
    """Đọc và kiểm tra ``.env.test``; raise ``CloudGuardError`` nếu thiếu hoặc không an toàn."""
    root = root or ROOT
    env_test = root / ".env.test"
    if not env_test.is_file():
        raise CloudGuardError(
            "Thiếu .env.test (sao chép từ .env.test.example và điền project Supabase test)."
        )
    values = {k: (v or "").strip() for k, v in dotenv_values(env_test).items()}
    missing = [name for name in REQUIRED if not values.get(name)]
    if missing:
        raise CloudGuardError(f".env.test thiếu biến: {', '.join(missing)}")

    ref = values["SUPABASE_TEST_PROJECT_REF"]
    url = values["SUPABASE_TEST_URL"].rstrip("/")
    key = values["SUPABASE_TEST_KEY"]
    db_url = values["SUPABASE_TEST_DB_URL"]

    if not REF_PATTERN.match(ref):
        raise CloudGuardError("SUPABASE_TEST_PROJECT_REF không đúng định dạng ref Supabase.")
    if url != f"https://{ref}.supabase.co":
        raise CloudGuardError(
            "SUPABASE_TEST_URL phải là https://<SUPABASE_TEST_PROJECT_REF>.supabase.co"
        )
    if not db_url.startswith(("postgresql://", "postgres://")):
        raise CloudGuardError("SUPABASE_TEST_DB_URL phải là chuỗi kết nối postgresql://")
    if ref not in db_url:
        raise CloudGuardError("SUPABASE_TEST_DB_URL không chứa SUPABASE_TEST_PROJECT_REF.")
    if not _is_server_key(key):
        raise CloudGuardError(
            "SUPABASE_TEST_KEY phải là server key (sb_secret_* hoặc JWT role=service_role)."
        )
    if ref == _linked_project_ref(root):
        raise CloudGuardError(
            "Ref của project test trùng project chính (supabase/.temp/project-ref). Từ chối chạy."
        )
    allow_app_env = values.get(ALLOW_APP_ENV_FLAG, "") == "1"
    if ref == _app_env_ref(root) and not allow_app_env:
        raise CloudGuardError(
            "Ref của project test trùng project chính (SUPABASE_URL trong .env). Từ chối chạy. "
            f"Nếu .env cố ý trỏ vào project test, đặt {ALLOW_APP_ENV_FLAG}=1 trong .env.test."
        )
    return TestCloudConfig(project_ref=ref, url=url, key=key, db_url=db_url)


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in {"--check", "--db-url"}:
        print("usage: python -m tests.support.cloud_guard --check|--db-url", file=sys.stderr)
        return 2
    try:
        config = load_test_cloud_config()
    except CloudGuardError as error:
        print(f"cloud_guard: {error}", file=sys.stderr)
        return 1
    if argv[0] == "--db-url":
        sys.stdout.write(config.db_url)
    else:
        print(f"cloud_guard: .env.test hợp lệ (project test ref ...{config.project_ref[-4:]}).")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main(sys.argv[1:]))
