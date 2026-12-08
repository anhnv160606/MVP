"""T0 — guard từ chối cấu hình test cloud không an toàn (AGENTS.md §4.1). Không mạng."""

import base64
import json

import pytest

from tests.support.cloud_guard import CloudGuardError, load_test_cloud_config

TEST_REF = "abcdefghijklmnopqrst"
MAIN_REF = "zyxwvutsrqponmlkjihg"
SECRET = "sb_secret_TOPSECRETVALUE123"


def write_env_test(root, **overrides):
    values = {
        "SUPABASE_TEST_PROJECT_REF": TEST_REF,
        "SUPABASE_TEST_URL": f"https://{TEST_REF}.supabase.co",
        "SUPABASE_TEST_KEY": SECRET,
        "SUPABASE_TEST_DB_URL": (
            f"postgresql://postgres.{TEST_REF}:dbpass@aws-0-x.pooler.supabase.com:5432/postgres"
        ),
    }
    values.update(overrides)
    text = "\n".join(f"{k}={v}" for k, v in values.items() if v is not None)
    (root / ".env.test").write_text(text, encoding="utf-8")


def jwt(role):
    payload = base64.urlsafe_b64encode(json.dumps({"role": role}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJIUzI1NiJ9.{payload}.sig"


def test_accepts_valid_config(tmp_path):
    write_env_test(tmp_path)
    config = load_test_cloud_config(tmp_path)
    assert config.project_ref == TEST_REF
    assert SECRET not in repr(config)


def test_accepts_service_role_jwt(tmp_path):
    write_env_test(tmp_path, SUPABASE_TEST_KEY=jwt("service_role"))
    assert load_test_cloud_config(tmp_path).project_ref == TEST_REF


def test_missing_env_test_fails(tmp_path):
    with pytest.raises(CloudGuardError, match="Thiếu .env.test"):
        load_test_cloud_config(tmp_path)


def test_missing_variable_fails(tmp_path):
    write_env_test(tmp_path, SUPABASE_TEST_DB_URL=None)
    with pytest.raises(CloudGuardError, match="SUPABASE_TEST_DB_URL"):
        load_test_cloud_config(tmp_path)


def test_rejects_ref_equal_to_main_env(tmp_path):
    write_env_test(tmp_path)
    (tmp_path / ".env").write_text(
        f"SUPABASE_URL=https://{TEST_REF}.supabase.co\nSUPABASE_KEY={SECRET}\n", encoding="utf-8"
    )
    with pytest.raises(CloudGuardError, match="trùng project chính") as info:
        load_test_cloud_config(tmp_path)
    assert SECRET not in str(info.value)


def test_allows_app_env_on_test_project_with_opt_in(tmp_path):
    write_env_test(tmp_path, SUPABASE_TEST_ALLOW_APP_ENV="1")
    (tmp_path / ".env").write_text(
        f"SUPABASE_URL=https://{TEST_REF}.supabase.co\nSUPABASE_KEY={SECRET}\n", encoding="utf-8"
    )
    assert load_test_cloud_config(tmp_path).project_ref == TEST_REF


@pytest.mark.parametrize("flag", ["0", "true", "yes", ""])
def test_opt_in_requires_exact_value(tmp_path, flag):
    write_env_test(tmp_path, SUPABASE_TEST_ALLOW_APP_ENV=flag)
    (tmp_path / ".env").write_text(f"SUPABASE_URL=https://{TEST_REF}.supabase.co\n")
    with pytest.raises(CloudGuardError, match="trùng project chính"):
        load_test_cloud_config(tmp_path)


def test_opt_in_never_allows_linked_project(tmp_path):
    write_env_test(tmp_path, SUPABASE_TEST_ALLOW_APP_ENV="1")
    (tmp_path / ".env").write_text(f"SUPABASE_URL=https://{TEST_REF}.supabase.co\n")
    temp = tmp_path / "supabase" / ".temp"
    temp.mkdir(parents=True)
    (temp / "project-ref").write_text(TEST_REF)
    with pytest.raises(CloudGuardError, match="project-ref"):
        load_test_cloud_config(tmp_path)


def test_rejects_ref_equal_to_linked_project(tmp_path):
    write_env_test(tmp_path)
    (tmp_path / ".env").write_text(f"SUPABASE_URL=https://{MAIN_REF}.supabase.co\n")
    temp = tmp_path / "supabase" / ".temp"
    temp.mkdir(parents=True)
    (temp / "project-ref").write_text(TEST_REF)
    with pytest.raises(CloudGuardError, match="trùng project chính"):
        load_test_cloud_config(tmp_path)


def test_rejects_db_url_without_ref(tmp_path):
    write_env_test(
        tmp_path, SUPABASE_TEST_DB_URL=f"postgresql://postgres.{MAIN_REF}:p@host:5432/postgres"
    )
    with pytest.raises(CloudGuardError, match="không chứa") as info:
        load_test_cloud_config(tmp_path)
    assert "postgres." not in str(info.value)


def test_rejects_url_not_matching_ref(tmp_path):
    write_env_test(tmp_path, SUPABASE_TEST_URL=f"https://{MAIN_REF}.supabase.co")
    with pytest.raises(CloudGuardError, match="SUPABASE_TEST_URL"):
        load_test_cloud_config(tmp_path)


@pytest.mark.parametrize("key", ["sb_publishable_abc123", jwt("anon"), "random"])
def test_rejects_publishable_key(tmp_path, key):
    write_env_test(tmp_path, SUPABASE_TEST_KEY=key)
    with pytest.raises(CloudGuardError, match="server key") as info:
        load_test_cloud_config(tmp_path)
    assert key not in str(info.value)
