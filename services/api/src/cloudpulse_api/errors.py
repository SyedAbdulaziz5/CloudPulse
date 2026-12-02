"""Consistent JSON error responses.

Every error has the shape::

    {"error": {"code": "not_found", "message": "...", "request_id": "...", "details": ...}}
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from cloudpulse_api.logging_config import request_id_var
from cloudpulse_core.models import InvalidStatusTransitionError
from cloudpulse_core.providers import ProviderUnavailableError, ResourceNotFoundError
from cloudpulse_storage import (
    AlreadyExistsError,
    InvalidCursorError,
    NotFoundError,
    StorageUnavailableError,
    VersionConflictError,
)

logger = logging.getLogger("cloudpulse.errors")


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None = None
    details: Any = None


class ErrorResponse(BaseModel):
    error: ErrorBody


_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "rate_limited",
    503: "service_unavailable",
}


def error_response(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(
            code=code, message=message, request_id=request_id_var.get(), details=details
        )
    )
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "error")
        return error_response(exc.status_code, code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"location": list(e.get("loc", [])), "message": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return error_response(422, "validation_error", "Request validation failed", details)

    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return error_response(404, "not_found", str(exc))

    @app.exception_handler(AlreadyExistsError)
    async def _exists(_: Request, exc: AlreadyExistsError) -> JSONResponse:
        return error_response(409, "already_exists", str(exc))

    @app.exception_handler(VersionConflictError)
    async def _conflict(_: Request, exc: VersionConflictError) -> JSONResponse:
        return error_response(409, "version_conflict", str(exc))

    @app.exception_handler(InvalidStatusTransitionError)
    async def _transition(_: Request, exc: InvalidStatusTransitionError) -> JSONResponse:
        return error_response(409, "invalid_status_transition", str(exc))

    @app.exception_handler(InvalidCursorError)
    async def _cursor(_: Request, exc: InvalidCursorError) -> JSONResponse:
        return error_response(400, "invalid_cursor", str(exc))

    @app.exception_handler(ResourceNotFoundError)
    async def _resource(_: Request, exc: ResourceNotFoundError) -> JSONResponse:
        return error_response(404, "not_found", str(exc))

    @app.exception_handler(ProviderUnavailableError)
    async def _provider(_: Request, exc: ProviderUnavailableError) -> JSONResponse:
        return error_response(503, "provider_unavailable", str(exc))

    @app.exception_handler(StorageUnavailableError)
    async def _storage(_: Request, exc: StorageUnavailableError) -> JSONResponse:
        logger.error("storage unavailable", extra={"error": str(exc)})
        return error_response(503, "storage_unavailable", "Storage backend is unavailable")
