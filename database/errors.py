"""Lỗi nghiệp vụ của tầng store, mang mã chuẩn §8.5 (docs/architecture.md)."""

from __future__ import annotations

from typing import Any

from contracts.common import ErrorCode


class StoreConflict(ValueError):
    """RPC/ghi có điều kiện bị từ chối. ``code`` là mã §8.5; ``details`` không chứa secret."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


class VersionConflict(StoreConflict):
    """Version/revision mong đợi không khớp (``VERSION_CONFLICT``)."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(ErrorCode.VERSION_CONFLICT, message, details)


def raise_for_conflict(result: Any, action: str) -> dict[str, Any]:
    """Chuyển ``{conflict: {code, ...}}`` của RPC thành exception; trả lại kết quả nếu ổn."""
    if not isinstance(result, dict):
        raise StoreConflict(ErrorCode.TOOL_FAILED, f"{action}: RPC trả kết quả không hợp lệ")
    conflict = result.get("conflict")
    if conflict is None:
        return result
    details = {key: value for key, value in conflict.items() if key != "code"}
    code = conflict.get("code", ErrorCode.TOOL_FAILED)
    message = f"{action}: {code}" + (f" ({details.get('reason')})" if "reason" in details else "")
    if code == ErrorCode.VERSION_CONFLICT:
        raise VersionConflict(message, details)
    raise StoreConflict(code, message, details)
