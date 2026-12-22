"""Cấu hình logging một lần cho API/CLI (docs/RELIABILITY.md §1).

- ``configure_logging(settings)``: stderr (dạng người đọc) + ``data/logs/app.jsonl`` (JSON Lines,
  xoay vòng 10 MB × 5). Gọi lại an toàn (không nhân đôi handler).
- ``log_context(**fields)``: gắn ``project_id``/``run_id``/``stage``/``tool`` qua ``contextvars``.
- ``RedactSecretsFilter``: thay ``sb_secret_*``, ``sk-*``, JWT ``eyJ...`` bằng ``***``.

Module khác chỉ dùng ``log = logging.getLogger(__name__)``.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Protocol

CONTEXT_FIELDS = ("project_id", "run_id", "stage", "tool", "status", "duration_ms", "error_code")
MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5
SECRET_PATTERN = re.compile(
    r"sb_secret_[A-Za-z0-9_\-]+"
    r"|sk-[A-Za-z0-9_\-]{6,}"
    r"|eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*"
)
_MARK = "_mvp_handler"
_CONTEXT: ContextVar[dict[str, Any]] = ContextVar("mvp_log_context", default={})  # noqa: B039


class _SettingsLike(Protocol):
    @property
    def log_level(self) -> str: ...


def redact(text: str) -> str:
    return SECRET_PATTERN.sub("***", text)


def current_context() -> dict[str, Any]:
    return dict(_CONTEXT.get())


@contextmanager
def log_context(**fields: Any) -> Iterator[dict[str, Any]]:
    """Gắn trường ngữ cảnh cho mọi log trong khối (kể cả thread qua ``asyncio.to_thread``)."""
    merged = {**_CONTEXT.get(), **{k: v for k, v in fields.items() if v is not None}}
    token = _CONTEXT.set(merged)
    try:
        yield merged
    finally:
        _CONTEXT.reset(token)


class ContextFilter(logging.Filter):
    """Chép trường ``log_context`` vào bản ghi (không ghi đè ``extra`` truyền tay)."""

    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in _CONTEXT.get().items():
            if not hasattr(record, key):
                setattr(record, key, value)
        return True


class RedactSecretsFilter(logging.Filter):
    """Xóa secret khỏi nội dung log trước khi formatter ghi ra."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        cleaned = redact(message)
        if cleaned != message or record.args:
            record.msg, record.args = cleaned, None
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in CONTEXT_FIELDS:
            value = getattr(record, key, None)
            if value is not None:
                data[key] = value
        if record.exc_info:
            data["exc"] = self.formatException(record.exc_info)
        return redact(json.dumps(data, ensure_ascii=False, default=str))


class HumanFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        extras = " ".join(
            f"{key}={getattr(record, key)}"
            for key in CONTEXT_FIELDS
            if getattr(record, key, None) is not None
        )
        return redact(f"{text} {extras}".rstrip())


def configure_logging(settings: _SettingsLike, *, log_dir: str | Path = "data/logs") -> Path:
    """Cấu hình root logger; trả đường dẫn file JSON Lines."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
    for handler in list(root.handlers):
        if getattr(handler, _MARK, False):
            root.removeHandler(handler)
            handler.close()
    path = Path(log_dir)
    path.mkdir(parents=True, exist_ok=True)
    file_path = path / "app.jsonl"
    stderr = logging.StreamHandler(sys.stderr)
    stderr.setFormatter(HumanFormatter())
    jsonl = RotatingFileHandler(
        file_path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
    )
    jsonl.setFormatter(JsonFormatter())
    for handler in (stderr, jsonl):
        handler.addFilter(ContextFilter())
        handler.addFilter(RedactSecretsFilter())
        setattr(handler, _MARK, True)
        root.addHandler(handler)
    return file_path
