"""Error types and the single JSON error shape: {"error": {"code", "message", "details"}}."""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)


def redact(path: str) -> str:
    """Share-link tokens are bearer secrets: keep them out of logs."""
    return re.sub(r"^/api/shared/[^/]+", "/api/shared/***", path)


class AnalysisError(Exception):
    """A failure inside an analysis job that is safe to show to the user."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ApiError(Exception):
    """An HTTP error with a stable machine code."""

    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None,
                 headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details, self.headers = status, code, message, details, headers


def error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details}}


_STATUS_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
                 405: "method_not_allowed", 409: "conflict", 413: "payload_too_large", 429: "rate_limited"}


_LOC_NOISE = {"body", "query", "path", "detection", "forecast", "risk", "lifeline", "circle"}


def _field_name(loc: tuple[Any, ...]) -> str:
    # Drop transport prefixes and discriminated-union tags so clients see "params.pre", not "body.detection.params.pre".
    parts = [str(p) for p in loc if p not in _LOC_NOISE]
    return ".".join(parts) or "request"


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(error_body(exc.code, exc.message, exc.details), status_code=exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields: dict[str, str] = {}
        for err in exc.errors():
            msg = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
            fields.setdefault(_field_name(tuple(err.get("loc", ()))), msg)
        first = next(iter(fields.values()), "Invalid request.")
        return JSONResponse(error_body("validation_error", first, {"fields": fields}), status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_CODES.get(exc.status_code, "error")
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(error_body(code, message), status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, redact(request.url.path))
        return JSONResponse(error_body("internal", "Something went wrong on our side."), status_code=500)
