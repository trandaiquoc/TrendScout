"""Safe request correlation and PostgreSQL failure diagnostics."""

from __future__ import annotations

import json
import logging
import re
import secrets

from fastapi import Request
from fastapi.responses import JSONResponse, PlainTextResponse

_REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")
_SQLSTATE = re.compile(r"^[0-9A-Z]{5}$")
_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,79}$")
_ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_ROUTE = re.compile(r"^/[A-Za-z0-9_./{}:-]{0,256}$")


class RequestCorrelationMiddleware:
    """Attach a server-generated ID; incoming client IDs are never trusted."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        request_id = secrets.token_hex(16)
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_request_id(message):
            if message.get("type") == "http.response.start":
                headers = [
                    (name, value) for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_request_id)


def _safe_identifier(value, *, pattern=_IDENTIFIER, fallback="UNKNOWN"):
    return value if isinstance(value, str) and pattern.fullmatch(value) else fallback


def postgres_failure_fields(request: Request, error: Exception, *, error_code=None,
                            failure_phase=None, latency_ms=None) -> dict:
    """Project only validated diagnostic metadata, never exception text."""
    state = getattr(request, "state", None)
    request_id = getattr(state, "request_id", None)
    if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
        request_id = "UNKNOWN"

    route = getattr(request.scope.get("route"), "path", None)
    if not isinstance(route, str):
        route = request.url.path
    if not _ROUTE.fullmatch(route):
        route = "UNKNOWN"

    sqlstate = getattr(error, "sqlstate", None)
    sqlstate = sqlstate if isinstance(sqlstate, str) and _SQLSTATE.fullmatch(sqlstate) else "UNKNOWN"
    latency_ms = (getattr(error, "latency_ms", None)
                  if latency_ms is None else latency_ms)
    if type(latency_ms) is not int or not 0 <= latency_ms <= 86_400_000:
        latency_ms = "UNKNOWN"

    code = error_code if error_code is not None else getattr(error, "code", None)
    code = code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else "UNKNOWN"
    method = request.method if isinstance(request.method, str) else "UNKNOWN"
    if not re.fullmatch(r"[A-Z]{1,16}", method):
        method = "UNKNOWN"

    return {
        "request_id": request_id,
        "method": method,
        "route": route,
        "exception_class": _safe_identifier(type(error).__name__),
        "cause_class": _safe_identifier(getattr(error, "exception_type", None)),
        "failure_phase": _safe_identifier(
            getattr(error, "failure_phase", None) if failure_phase is None else failure_phase
        ),
        "sqlstate": sqlstate,
        "error_code": code,
        "latency_ms": latency_ms,
    }


def log_postgres_failure(logger: logging.Logger, request: Request, error: Exception, *,
                         error_code=None, failure_phase=None, latency_ms=None) -> dict:
    fields = postgres_failure_fields(
        request, error, error_code=error_code,
        failure_phase=failure_phase, latency_ms=latency_ms,
    )
    logger.error(
        "postgres_runtime_failure %s",
        json.dumps(fields, sort_keys=True, separators=(",", ":")),
        extra={"postgres_failure": fields},
    )
    return fields


def postgres_runtime_unavailable_response(request: Request, error: Exception) -> JSONResponse:
    fields = log_postgres_failure(
        logging.getLogger("app.main"), request, error,
        error_code="POSTGRES_RUNTIME_UNAVAILABLE",
    )
    return JSONResponse(
        status_code=503,
        content={"detail": {"code": "POSTGRES_RUNTIME_UNAVAILABLE"}},
        headers={"Cache-Control": "no-store", "X-Request-ID": fields["request_id"]},
    )


def postgres_internal_error_response(request: Request, error: Exception, *, error_code=None):
    fields = log_postgres_failure(
        logging.getLogger("app.main"), request, error, error_code=error_code,
    )
    return PlainTextResponse(
        "Internal Server Error", status_code=500,
        headers={"X-Request-ID": fields["request_id"]},
    )
