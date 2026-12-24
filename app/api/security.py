"""Host/origin/CSRF middleware and security headers (contract §5, §6)."""

from __future__ import annotations

import hmac
import json
import logging
from typing import Any

from starlette.requests import Request

from app.config import Settings
from app.domain.models import DISCLAIMER, DISCLAIMER_VERSION

logger = logging.getLogger("app.api.security")

CSP = (
    "default-src 'self'; script-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"content-security-policy", CSP.encode("ascii")),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
]
_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def _scope_headers(scope: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw_key, raw_val in scope.get("headers", []):
        try:
            key = raw_key.decode("latin-1").lower()
            val = raw_val.decode("latin-1")
        except Exception:
            continue
        out[key] = val
    return out


def _apply_security_headers(
    raw_headers: list[Any], *, no_store: bool = False
) -> list[tuple[bytes, bytes]]:
    filtered: list[tuple[bytes, bytes]] = []
    drop = {
        b"content-security-policy",
        b"x-content-type-options",
        b"referrer-policy",
    }
    if no_store:
        drop.add(b"cache-control")
    for raw_key, raw_val in raw_headers:
        key = bytes(raw_key).lower() if isinstance(raw_key, (bytes, bytearray)) else str(raw_key).lower().encode("latin-1")
        if key in drop or key.startswith(b"access-control-"):
            continue
        filtered.append((raw_key, raw_val))
    filtered.extend(SECURITY_HEADERS)
    if no_store:
        filtered.append((b"cache-control", b"no-store"))
    return filtered


def _csrf_matches(candidate: str | None, expected: str) -> bool:
    if not isinstance(candidate, str):
        return False
    try:
        return hmac.compare_digest(
            candidate.encode("utf-8"), str(expected).encode("utf-8")
        )
    except Exception:
        return False


async def _read_body(receive: Any) -> bytes:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message.get("type") != "http.request":
            break
        chunks.append(message.get("body", b"") or b"")
        if not message.get("more_body", False):
            break
    return b"".join(chunks)


def _replay_receive(body: bytes):
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {
                "type": "http.request",
                "body": body,
                "more_body": False,
            }
        return {"type": "http.disconnect"}

    return receive


class SecurityMiddleware:
    def __init__(self, app: Any, *, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    def _error_payload(
        self,
        scope: dict[str, Any],
        status: int,
        code: str,
        title: str,
        detail: str,
    ) -> tuple[bytes, str]:
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        headers = _scope_headers(scope)
        accept = headers.get("accept", "").lower()
        wants_json = (
            path.startswith("/api/")
            or path.startswith("/static/")
            or ("application/json" in accept and "text/html" not in accept)
        )
        body_obj = {
            "type": "about:blank",
            "title": title,
            "status": status,
            "detail": detail,
            "instance": path,
            "code": code,
        }
        if not wants_json:
            app_obj = scope.get("app")
            templates = getattr(getattr(app_obj, "state", None), "templates", None)
            if templates is not None:
                try:
                    html = templates.get_template("error.html").render(
                        problem=body_obj,
                        title=title,
                        csrf_token=self.settings.csrf_token,
                        disclaimer=DISCLAIMER,
                        disclaimer_version=DISCLAIMER_VERSION,
                    )
                    return html.encode("utf-8"), "text/html; charset=utf-8"
                except Exception:
                    pass
        return (
            json.dumps(body_obj, sort_keys=True, separators=(",", ":")).encode("utf-8"),
            "application/problem+json",
        )

    async def _send_error(
        self,
        scope: dict[str, Any],
        send: Any,
        status: int,
        code: str,
        title: str,
        detail: str,
    ) -> None:
        body, content_type = self._error_payload(
            scope, status, code, title, detail
        )
        if scope.get("method", "GET").upper() == "HEAD":
            body = b""
        headers = [
            (b"content-type", content_type.encode("latin-1")),
            (b"content-length", str(len(body)).encode("ascii")),
            *_apply_security_headers([], no_store=True),
        ]
        await send(
            {"type": "http.response.start", "status": status, "headers": headers}
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})

    def _log(self, scope: dict[str, Any], status: int, code: str) -> None:
        logger.warning(
            "%s %s %s %s",
            scope.get("method", ""),
            scope.get("path", ""),
            status,
            code,
        )

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        headers = _scope_headers(scope)
        host = headers.get("host", "").strip().lower()
        allowed = {h.strip().lower() for h in self.settings.allowed_hosts}
        if not host or host not in allowed:
            self._log(scope, 400, "invalid_host")
            await self._send_error(
                scope,
                send,
                400,
                "invalid_host",
                "Bad Request",
                "invalid_host",
            )
            return

        max_body_bytes = int(self.settings.max_upload_bytes) + (1024 * 1024)
        content_length = headers.get("content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length.strip())
            except (TypeError, ValueError):
                declared_length = -1
            if declared_length > max_body_bytes:
                self._log(scope, 413, "upload_too_large")
                await self._send_error(
                    scope,
                    send,
                    413,
                    "upload_too_large",
                    "Payload Too Large",
                    "upload_too_large",
                )
                return

        method = scope.get("method", "GET").upper()
        downstream_receive = receive

        if method in _MUTATING:
            origin = headers.get("origin", "").strip().lower()
            expected_origin = f"http://{host}".lower()
            if not origin or origin != expected_origin:
                self._log(scope, 403, "csrf_failed")
                await self._send_error(
                    scope,
                    send,
                    403,
                    "csrf_failed",
                    "Forbidden",
                    "csrf_failed",
                )
                return
            sec_fetch_site = headers.get("sec-fetch-site")
            if sec_fetch_site is not None and sec_fetch_site.strip().lower() != "same-origin":
                self._log(scope, 403, "csrf_failed")
                await self._send_error(
                    scope,
                    send,
                    403,
                    "csrf_failed",
                    "Forbidden",
                    "csrf_failed",
                )
                return

            header_token = headers.get("x-polydae-csrf")
            if header_token is not None:
                if not _csrf_matches(header_token, self.settings.csrf_token):
                    self._log(scope, 403, "csrf_failed")
                    await self._send_error(
                        scope,
                        send,
                        403,
                        "csrf_failed",
                        "Forbidden",
                        "csrf_failed",
                    )
                    return
            else:
                content_type = (
                    headers.get("content-type", "")
                    .split(";", 1)[0]
                    .strip()
                    .lower()
                )
                if content_type not in (
                    "application/x-www-form-urlencoded",
                    "multipart/form-data",
                ):
                    self._log(scope, 403, "csrf_failed")
                    await self._send_error(
                        scope,
                        send,
                        403,
                        "csrf_failed",
                        "Forbidden",
                        "csrf_failed",
                    )
                    return
                try:
                    body = await _read_body(receive)
                except Exception:
                    body = b""
                form_token = None
                try:
                    parse_request = Request(scope, _replay_receive(body))
                    form = await parse_request.form()
                    value = form.get("csrf_token")
                    if isinstance(value, str):
                        form_token = value
                except Exception:
                    form_token = None
                if not _csrf_matches(form_token, self.settings.csrf_token):
                    self._log(scope, 403, "csrf_failed")
                    await self._send_error(
                        scope,
                        send,
                        403,
                        "csrf_failed",
                        "Forbidden",
                        "csrf_failed",
                    )
                    return
                downstream_receive = _replay_receive(body)

        response_started = False

        async def send_wrapper(message: dict[str, Any]) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
                new_message = dict(message)
                path = str(scope.get("path", ""))
                new_message["headers"] = _apply_security_headers(
                    list(message.get("headers", [])),
                    no_store=not path.startswith("/static/"),
                )
                await send(new_message)
            else:
                await send(message)

        try:
            await self.app(scope, downstream_receive, send_wrapper)
        except Exception:
            if not response_started:
                self._log(scope, 500, "internal_error")
                await self._send_error(
                    scope,
                    send,
                    500,
                    "internal_error",
                    "Internal Server Error",
                    "An internal error occurred.",
                )
            else:
                raise


__all__ = ["CSP", "SECURITY_HEADERS", "SecurityMiddleware"]
