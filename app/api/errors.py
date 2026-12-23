"""RFC 9457 problem responses and sanitized error handlers (contract §5, §6)."""

from __future__ import annotations

import logging
import sqlite3
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.domain.errors import DomainError
from app.domain.models import DISCLAIMER, DISCLAIMER_VERSION

logger = logging.getLogger("app.api.errors")


def problem_body(
    status: int,
    code: str,
    title: str,
    detail: str,
    instance: str,
) -> dict[str, Any]:
    return {
        "type": "about:blank",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": instance,
        "code": code,
    }


def problem_response(
    status: int,
    code: str,
    title: str,
    detail: str,
    instance: str | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    response = JSONResponse(
        status_code=status,
        content=problem_body(status, code, title, detail, instance or ""),
        media_type="application/problem+json",
    )
    if headers:
        for key, value in headers.items():
            response.headers[key] = value
    return response


def _wants_json(request: Request) -> bool:
    path = request.url.path
    if path.startswith("/api/") or path.startswith("/static/"):
        return True
    accept = request.headers.get("accept", "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return True
    return False


def render_html_error(
    request: Request,
    status: int,
    code: str,
    title: str,
    detail: str,
) -> HTMLResponse | None:
    templates = getattr(request.app.state, "templates", None)
    if templates is None:
        return None
    settings = getattr(request.app.state, "settings", None)
    csrf_token = getattr(settings, "csrf_token", "") if settings is not None else ""
    problem = {
        "type": "about:blank",
        "title": title,
        "status": status,
        "detail": detail,
        "code": code,
    }
    try:
        template = templates.get_template("error.html")
        html = template.render(
            problem=problem,
            title=title,
            csrf_token=csrf_token,
            disclaimer=DISCLAIMER,
            disclaimer_version=DISCLAIMER_VERSION,
        )
    except Exception:
        return None
    return HTMLResponse(content=html, status_code=status)


def error_response(
    request: Request,
    status: int,
    code: str,
    title: str,
    detail: str,
    *,
    instance: str | None = None,
    headers: dict[str, str] | None = None,
) -> Any:
    if not _wants_json(request):
        html = render_html_error(request, status, code, title, detail)
        if html is not None:
            if headers:
                for key, value in headers.items():
                    html.headers[key] = value
            return html
    return problem_response(
        status,
        code,
        title,
        detail,
        instance or request.url.path,
        headers=headers,
    )


def log_problem(request: Request, status: int, code: str) -> None:
    if status >= 500:
        logger.error(
            "%s %s %s %s",
            request.method,
            request.url.path,
            status,
            code,
        )
    else:
        logger.warning(
            "%s %s %s %s",
            request.method,
            request.url.path,
            status,
            code,
        )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain_error(request: Request, exc: DomainError) -> Any:
        log_problem(request, exc.status, exc.code)
        return error_response(
            request,
            exc.status,
            exc.code,
            exc.title,
            exc.detail,
            instance=exc.instance or request.url.path,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(
        request: Request, exc: RequestValidationError
    ) -> Any:
        log_problem(request, 422, "validation_error")
        return error_response(
            request,
            422,
            "validation_error",
            "Validation Error",
            "invalid_request",
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(
        request: Request, exc: StarletteHTTPException
    ) -> Any:
        status = int(exc.status_code)
        mapping = {
            400: ("invalid_request", "Bad Request"),
            401: ("unauthorized", "Unauthorized"),
            403: ("forbidden", "Forbidden"),
            404: ("not_found", "Not Found"),
            405: ("method_not_allowed", "Method Not Allowed"),
            413: ("upload_too_large", "Payload Too Large"),
            415: ("unsupported_media_type", "Unsupported Media Type"),
            422: ("validation_error", "Validation Error"),
        }
        code, title = mapping.get(status, ("http_error", "HTTP Error"))
        detail = code
        log_problem(request, status, code)
        headers = getattr(exc, "headers", None)
        return error_response(
            request,
            status,
            code,
            title,
            detail,
            headers=dict(headers) if headers else None,
        )

    @app.exception_handler(sqlite3.Error)
    async def _db_error(request: Request, exc: sqlite3.Error) -> Any:
        log_problem(request, 503, "db_unavailable")
        return error_response(
            request,
            503,
            "db_unavailable",
            "Service Unavailable",
            "db_unavailable",
        )

    @app.exception_handler(Exception)
    async def _unhandled_error(request: Request, exc: Exception) -> Any:
        log_problem(request, 500, "internal_error")
        return error_response(
            request,
            500,
            "internal_error",
            "Internal Server Error",
            "An internal error occurred.",
        )


__all__ = [
    "error_response",
    "log_problem",
    "problem_body",
    "problem_response",
    "register_error_handlers",
]
