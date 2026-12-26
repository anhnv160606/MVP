"""Ghi vết lượt chạy, đã che bí mật (docs/agent-flow.md §6.6)."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from config.logging import redact

log = logging.getLogger(__name__)

MAX_TRACE_CHARS = 20_000


class TraceSink(Protocol):
    def step(self, kind: str, content: dict[str, Any]) -> None: ...


class Scrubber:
    """Che khóa đã biết (vLLM tự host có thể dùng khóa dạng bất kỳ) và mọi chuỗi giống khóa; ảnh chỉ còn
    hash và kích thước."""

    def __init__(self, secrets: Sequence[str] = ()):
        self._secrets = tuple(s for s in secrets if len(s) >= 6)

    def text(self, value: str) -> str:
        if value.startswith("data:image/"):
            digest = hashlib.sha256(value.encode()).hexdigest()[:16]
            return f"[ảnh sha256:{digest}, {len(value)} ký tự]"
        for secret in self._secrets:
            value = value.replace(secret, "***")
        return redact(value)

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            text = self.text(value)
            extra = len(text) - MAX_TRACE_CHARS
            return text if extra <= 0 else text[:MAX_TRACE_CHARS] + f"…[cắt {extra} ký tự]"
        if isinstance(value, Mapping):
            return {str(k): self.value(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [self.value(v) for v in value]
        if value is None or isinstance(value, bool | int | float):
            return value
        if hasattr(value, "model_dump"):
            return self.value(value.model_dump(mode="json"))
        return self.text(str(value))


class Trace:
    """Vết không được làm hỏng lượt chạy: ghi lỗi thì chỉ cảnh báo."""

    def __init__(self, sink: TraceSink | None, scrubber: Scrubber):
        self.sink, self.scrubber = sink, scrubber

    def step(self, kind: str, **content: Any) -> None:
        if self.sink is None:
            return
        try:
            self.sink.step(kind, self.scrubber.value(content))
        except Exception as error:  # noqa: BLE001
            log.warning("agent trace failed", extra={"error_type": type(error).__name__})
