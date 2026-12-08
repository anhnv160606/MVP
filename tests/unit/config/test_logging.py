"""F004 — logging tối thiểu: JSON Lines, ngữ cảnh contextvars, che secret (RELIABILITY §1)."""

import json
import logging

import pytest

from config.logging import (
    BACKUP_COUNT,
    MAX_BYTES,
    RedactSecretsFilter,
    configure_logging,
    current_context,
    log_context,
    redact,
)


class _Settings:
    log_level = "info"


@pytest.fixture
def configured(tmp_path):
    root = logging.getLogger()
    before_level, before_handlers = root.level, list(root.handlers)
    path = configure_logging(_Settings(), log_dir=tmp_path)
    yield path
    for handler in list(root.handlers):
        if handler not in before_handlers:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(before_level)


@pytest.mark.parametrize(
    "secret",
    [
        "sb_secret_AbC123_xyz",
        "sk-or-v1-abcdef123456",
        "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.c2lnbmF0dXJl",
    ],
)
def test_redact_secrets_filter(secret):
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "key=%s ok", (secret,), None)
    RedactSecretsFilter().filter(record)
    assert record.getMessage() == "key=*** ok"
    assert secret not in redact(f"prefix {secret} suffix")


def test_jsonl_has_context_and_no_secret(configured):
    log = logging.getLogger("tests.logging")
    with log_context(project_id="p-1", run_id="r-9", stage="devices"):
        with log_context(tool="placement_save_draft"):
            log.error("saved with key %s", "sb_secret_LEAK123", extra={"error_code": "TOOL_FAILED"})
    for handler in logging.getLogger().handlers:
        handler.flush()
    lines = configured.read_text(encoding="utf-8").strip().splitlines()
    record = json.loads(lines[-1])
    assert record["msg"] == "saved with key ***"
    assert record["project_id"] == "p-1" and record["run_id"] == "r-9"
    assert record["stage"] == "devices" and record["tool"] == "placement_save_draft"
    assert record["error_code"] == "TOOL_FAILED" and record["level"] == "ERROR"
    assert record["ts"].endswith("+00:00")
    assert "sb_secret_LEAK123" not in configured.read_text(encoding="utf-8")


def test_log_context_is_restored():
    with log_context(run_id="a"):
        with log_context(run_id="b", stage=None):
            assert current_context() == {"run_id": "b"}
        assert current_context() == {"run_id": "a"}
    assert current_context() == {}


def test_configure_logging_is_idempotent(configured, tmp_path):
    root = logging.getLogger()
    marked = [h for h in root.handlers if getattr(h, "_mvp_handler", False)]
    configure_logging(_Settings(), log_dir=tmp_path)
    again = [h for h in root.handlers if getattr(h, "_mvp_handler", False)]
    assert len(marked) == len(again) == 2
    rotating = next(h for h in again if isinstance(h, logging.handlers.RotatingFileHandler))
    assert (rotating.maxBytes, rotating.backupCount) == (MAX_BYTES, BACKUP_COUNT)
