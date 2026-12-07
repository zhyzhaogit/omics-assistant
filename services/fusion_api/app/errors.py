"""Unified structured JSON error envelope for Fusion API v1."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}


def error_code_for_status(status_code: int) -> str:
    return _STATUS_CODES.get(status_code, "internal_error" if status_code >= 500 else "api_error")


def format_error_payload(
    status_code: int,
    detail: Any,
    *,
    code: str | None = None,
    details: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    resolved_code = code or error_code_for_status(status_code)
    if isinstance(detail, str):
        message = detail.strip() or resolved_code
    elif isinstance(detail, dict) and isinstance(detail.get("message"), str):
        message = detail["message"]
    else:
        message = str(detail) if detail is not None else resolved_code
    return {
        "error": {
            "code": resolved_code,
            "message": message,
            "details": details if details is not None else [],
        },
        "detail": message,
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=format_error_payload(exc.status_code, exc.detail),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        formatted_details: list[dict[str, Any]] = []
        parts: list[str] = []
        for item in exc.errors():
            loc = item.get("loc") or ()
            field = str(loc[-1]) if loc else ""
            msg = str(item.get("msg") or "Invalid value")
            err_type = str(item.get("type") or "value_error")
            formatted_details.append({"field": field, "message": msg, "type": err_type})
            parts.append(f"{field}: {msg}" if field else msg)
        summary = "; ".join(parts) if parts else "Request validation failed"
        return JSONResponse(
            status_code=422,
            content=format_error_payload(422, summary, code="validation_error", details=formatted_details),
        )
