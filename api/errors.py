"""Ánh xạ lỗi → HTTP theo docs/architecture.md §16.1.

``400`` input sai, ``404`` không có, ``409`` ``VERSION_CONFLICT``/``STALE_SOURCE``/transition không
hợp lệ, ``422`` validation, ``500`` lỗi hệ thống. Thân lỗi luôn là
``{"error": {"code", "message", "issues"}}``; không đưa secret hay stack trace ra ngoài.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from httpx import HTTPError
from postgrest.exceptions import APIError
from starlette.exceptions import HTTPException as StarletteHTTPException
from storage3.exceptions import StorageException

from database.errors import StoreConflict

log = logging.getLogger(__name__)

INVALID_INPUT = "INVALID_INPUT"
NOT_FOUND = "NOT_FOUND"
VALIDATION_FAILED = "VALIDATION_FAILED"
INTERNAL_ERROR = "INTERNAL_ERROR"
DATABASE_ERROR = "SUPABASE_DATABASE_ERROR"
STORAGE_ERROR = "SUPABASE_STORAGE_UNAVAILABLE"
NETWORK_ERROR = "BACKEND_NETWORK_ERROR"
STORAGE_TOO_LARGE = "STORAGE_OBJECT_TOO_LARGE"

# Mã HTTPException không có mã nghiệp vụ riêng → mã chung theo status.
_HTTP_CODES = {
    400: INVALID_INPUT,
    401: "UNAUTHORIZED",
    404: NOT_FOUND,
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    422: VALIDATION_FAILED,
    503: "SERVICE_UNAVAILABLE",
}


def error_body(code: str, message: str, issues: list[Any] | None = None, **extra: Any) -> dict:
    return {"error": {"code": code, "message": message, "issues": issues or [], **extra}}


def error_response(
    status: int, code: str, message: str, issues: list[Any] | None = None, **extra: Any
) -> JSONResponse:
    return JSONResponse(error_body(code, message, issues, **extra), status_code=status)


def _jsonable_issues(errors: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "code": INVALID_INPUT,
            "severity": "error",
            "message": str(item.get("msg", "")),
            "path": ".".join(str(part) for part in item.get("loc", ())),
        }
        for item in errors
        if isinstance(item, dict)
    ]


def install_error_handlers(app: FastAPI) -> None:
    """Đăng ký handler cho mọi lỗi; lỗi hạ tầng (Supabase, mạng) → 500 với mã riêng."""

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, error: RequestValidationError):
        return error_response(
            400, INVALID_INPUT, "Dữ liệu gửi lên không hợp lệ", _jsonable_issues(error.errors())
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException):
        detail = error.detail
        if isinstance(detail, dict) and "code" in detail:
            return error_response(
                error.status_code, str(detail["code"]), str(detail.get("message", ""))
            )
        code = _HTTP_CODES.get(error.status_code, f"HTTP_{error.status_code}")
        return error_response(error.status_code, code, str(detail))

    @app.exception_handler(KeyError)
    async def not_found(request: Request, error: KeyError):
        return error_response(404, NOT_FOUND, "Không tìm thấy project hoặc tài nguyên")

    @app.exception_handler(LookupError)
    async def lookup_error(request: Request, error: LookupError):
        return error_response(404, NOT_FOUND, str(error) or "Không tìm thấy tài nguyên")

    @app.exception_handler(StoreConflict)
    async def store_conflict(request: Request, error: StoreConflict):
        return error_response(409, str(error.code), str(error), details=error.details)

    @app.exception_handler(ValueError)
    async def validation_failed(request: Request, error: ValueError):
        code = getattr(error, "code", None)
        return error_response(
            422, str(code) if isinstance(code, str) and code else VALIDATION_FAILED, str(error)
        )

    @app.exception_handler(APIError)
    async def database_error(request: Request, error: APIError):
        log.error("Supabase database request failed: code=%s", error.code)
        return error_response(
            500,
            DATABASE_ERROR,
            "Lỗi cơ sở dữ liệu; kiểm tra migration và log backend",
            database_code=error.code,
        )

    @app.exception_handler(StorageException)
    async def storage_error(request: Request, error: StorageException):
        status = str(getattr(error, "status", ""))
        log.error("Supabase storage request failed: %s status=%s", type(error).__name__, status)
        if status == "413":
            return error_response(
                413,
                STORAGE_TOO_LARGE,
                "File vượt giới hạn kích thước object của Supabase Storage (tính sau khi nén)",
            )
        return error_response(500, STORAGE_ERROR, "Không truy cập được Supabase Storage")

    @app.exception_handler(HTTPError)
    async def network_error(request: Request, error: HTTPError):
        log.error("Backend network dependency failed: %s", type(error).__name__)
        return error_response(500, NETWORK_ERROR, "Không kết nối được dịch vụ backend")

    @app.exception_handler(Exception)
    async def system_error(request: Request, error: Exception):
        log.error("Unhandled API error: %s", type(error).__name__, exc_info=error)
        return error_response(500, INTERNAL_ERROR, "Lỗi hệ thống; xem log backend")
